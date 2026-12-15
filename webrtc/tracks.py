import asyncio
import queue
import subprocess
import threading

import numpy as np
from fractions import Fraction
from pathlib import Path

import av
from av import VideoFrame
from aiortc import MediaStreamTrack
from aiortc.mediastreams import MediaStreamError, VideoStreamTrack
from PIL import Image

AUDIO_RATE = 48000
AUDIO_SAMPLES = 960  # 20 ms at 48 kHz
AUDIO_FRAME_BYTES = AUDIO_SAMPLES * 2  # signed 16-bit mono

class AudioQueueTrack(MediaStreamTrack):
    """WebRTC audio track fed with generated WAV sentences from the Django turn service."""
    kind = "audio"

    def __init__(self):
        super().__init__()
        self._frames = queue.Queue()
        self._pts = 0
        self._clear_lock = threading.Lock()

    def enqueue_wav(self, path):
        command = ["ffmpeg", "-v", "error", "-i", str(path), "-f", "s16le", "-ac", "1", "-ar", str(AUDIO_RATE), "pipe:1"]
        try:
            result = subprocess.run(command, capture_output=True, timeout=45, check=True)
        except (OSError, subprocess.SubprocessError) as exc:
            raise RuntimeError(f"Could not convert generated speech for WebRTC: {exc}") from exc
        pcm = result.stdout
        if not pcm:
            raise RuntimeError("Generated WAV contained no audio samples.")
        with self._clear_lock:
            for offset in range(0, len(pcm), AUDIO_FRAME_BYTES):
                frame = pcm[offset:offset + AUDIO_FRAME_BYTES].ljust(AUDIO_FRAME_BYTES, b"\0")
                self._frames.put(frame)

    def clear(self):
        with self._clear_lock:
            while True:
                try:
                    self._frames.get_nowait()
                except queue.Empty:
                    break

    async def recv(self):
        if self.readyState != "live":
            raise MediaStreamError
        await asyncio.sleep(AUDIO_SAMPLES / AUDIO_RATE)
        if self.readyState != "live":
            raise MediaStreamError
        try:
            payload = self._frames.get_nowait()
        except queue.Empty:
            payload = bytes(AUDIO_FRAME_BYTES)  # send silence so the negotiated track stays live
        frame = av.AudioFrame(format="s16", layout="mono", samples=AUDIO_SAMPLES)
        frame.planes[0].update(payload)
        frame.sample_rate = AUDIO_RATE
        frame.pts = self._pts
        frame.time_base = Fraction(1, AUDIO_RATE)
        self._pts += AUDIO_SAMPLES
        return frame

class VideoQueueTrack(VideoStreamTrack):
    """25 FPS WebRTC video track with an explicit static preview fallback and MP4 frame queue."""
    kind = "video"
    FPS = 25

    def __init__(self, fallback_rgb):
        super().__init__()
        self._fallback = fallback_rgb
        self._frames = queue.Queue(maxsize=500)
        self._pts = 0

    def enqueue_mp4(self, path):
        """Queue video frames from an animation worker result; its audio is sent on the audio track."""
        path = Path(path)
        with av.open(str(path)) as container:
            stream = next((stream for stream in container.streams if stream.type == "video"), None)
            if stream is None:
                raise RuntimeError("Animation worker result has no video stream.")
            for decoded in container.decode(stream):
                image = Image.fromarray(decoded.to_ndarray(format="rgb24"))
                image.thumbnail((640, 480), Image.Resampling.LANCZOS)
                try:
                    self._frames.put(image.copy(), timeout=20)
                except queue.Full as exc:
                    raise RuntimeError("WebRTC video queue stayed full for 20 seconds.") from exc

    async def recv(self):
        if self.readyState != "live":
            raise MediaStreamError
        await asyncio.sleep(1 / self.FPS)
        if self.readyState != "live":
            raise MediaStreamError
        try:
            image = self._frames.get_nowait()
        except queue.Empty:
            image = self._fallback
        frame = VideoFrame.from_ndarray(np.asarray(image), format="rgb24")
        frame.pts = self._pts
        frame.time_base = Fraction(1, self.FPS)
        self._pts += 1
        return frame

def load_preview_frame(media_path, mode):
    path = Path(media_path)
    if mode == "image":
        image = Image.open(path).convert("RGB")
    else:
        with av.open(str(path)) as container:
            stream = next((stream for stream in container.streams if stream.type == "video"), None)
            if stream is None:
                raise RuntimeError("Interviewer video contains no video stream.")
            frame = next(container.decode(stream), None)
            if frame is None:
                raise RuntimeError("Interviewer video contains no decodable frame.")
            image = Image.fromarray(frame.to_ndarray(format="rgb24"))
    image.thumbnail((640, 480), Image.Resampling.LANCZOS)
    return image
