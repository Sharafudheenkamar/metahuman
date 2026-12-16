import asyncio
import uuid

from aiortc import RTCPeerConnection, RTCConfiguration, RTCIceServer, RTCSessionDescription
from aiortc.contrib.media import MediaPlayer
from aiortc.sdp import candidate_from_sdp
from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer
from django.core.exceptions import ObjectDoesNotExist

from interviews.models import Interview
from .session_manager import WebRTCSession, register, unregister
from .tracks import AudioQueueTrack, VideoQueueTrack, load_preview_frame


def _ice_candidates(sdp):
    """Strip candidates from an SDP blob and return them as explicit signaling messages."""
    result = []
    output = []
    media_index = -1
    media_id = None
    for line in sdp.splitlines():
        if line.startswith("m="):
            media_index += 1
            media_id = None
        elif line.startswith("a=mid:"):
            media_id = line[6:]
        elif line.startswith("a=candidate:"):
            result.append({"candidate": line[2:], "sdpMid": media_id, "sdpMLineIndex": media_index})
        elif line == "a=end-of-candidates":
            continue
        output.append(line)
    return "\r\n".join(output) + "\r\n", result


def _aiortc_candidate(data):
    candidate_text = data.get("candidate", "")
    if not candidate_text:
        return None
    if candidate_text.startswith("candidate:"):
        candidate_text = candidate_text.split(":", 1)[1]
    candidate = candidate_from_sdp(candidate_text)
    candidate.sdpMid = data.get("sdpMid")
    candidate.sdpMLineIndex = data.get("sdpMLineIndex")
    return candidate


@database_sync_to_async
def _interview_config(interview_id):
    item = Interview.objects.select_related("interviewer").get(pk=interview_id)
    if item.status not in {"planned", "active"}:
        raise ValueError("This interview is not active.")
    interviewer = item.interviewer
    config = {
        "animation_mode": item.animation_mode,
        "voice_mode": item.voice_mode,
        "image_path": interviewer.image.path if interviewer.image else "",
        "video_path": interviewer.video.path if interviewer.video else "",
        "audio_path": interviewer.original_audio.path if interviewer.original_audio else "",
    }
    return config


class InterviewSignalingConsumer(AsyncJsonWebsocketConsumer):
    async def connect(self):
        self.interview_id = self.scope["url_route"]["kwargs"]["interview_id"]
        self.session = None
        self.peer = None
        self.candidate_track = None
        self.pending_ice_candidates = []
        self.remote_description_set = False
        self.media_player = None
        self.extra_player = None
        self.candidate_tasks = set()
        user = self.scope.get("user")
        if not user or not user.is_authenticated:
            await self.close(code=4401)
            return
        try:
            self.media_config = await _interview_config(self.interview_id)
        except (ObjectDoesNotExist, ValueError):
            await self.close(code=4404)
            return
        await self.accept()
        await self.send_json({"type": "status", "status": "connecting", "detail": "WebSocket signaling connected."})

    async def receive_json(self, content, **kwargs):
        message_type = content.get("type")
        if message_type == "offer":
            await self._handle_offer(content)
        elif message_type == "ice-candidate":
            await self._handle_candidate(content.get("candidate"))
        elif message_type == "close":
            await self._close_peer()
            await self.send_json({"type": "status", "status": "disconnected", "detail": "WebRTC session closed."})
        else:
            await self.send_json({"type": "error", "message": "Unsupported signaling message."})

    async def _handle_offer(self, content):
        if self.peer is not None:
            await self.send_json({"type": "error", "message": "A peer connection is already active on this socket."})
            return
        sdp = content.get("sdp", "")
        if content.get("sdpType") != "offer" or not isinstance(sdp, str) or len(sdp) > 250_000:
            await self.send_json({"type": "error", "message": "Invalid WebRTC offer."})
            return
        mode = self.media_config["animation_mode"]
        voice_mode = self.media_config["voice_mode"]
        peer = RTCPeerConnection(configuration=RTCConfiguration(iceServers=[
            RTCIceServer(urls=["stun:stun.l.google.com:19302"]),
        ]))
        self.peer = peer
        audio_track = None
        video_track = None
        try:
            if mode == "prerecorded":
                video_path = self.media_config["video_path"]
                if not video_path:
                    raise ValueError("Prerecorded mode needs a source video.")
                if voice_mode != "original":
                    raise ValueError("Prerecorded mode must use original recorded audio.")
                self.media_player = MediaPlayer(video_path, loop=True)
                video_track = self.media_player.video
                audio_track = self.media_player.audio
                if audio_track is None and self.media_config["audio_path"]:
                    self.extra_player = MediaPlayer(self.media_config["audio_path"], loop=True)
                    audio_track = self.extra_player.audio
                if video_track is None or audio_track is None:
                    raise ValueError("Prerecorded mode needs a video and an original audio track.")
                peer.addTrack(audio_track)
                peer.addTrack(video_track)
                video_mode = "prerecorded"
                detail = "Original video and audio are being sent as prerecorded WebRTC tracks."
            else:
                if mode not in {"image", "video"}:
                    raise ValueError("Unknown animation mode.")
                if voice_mode != "piper":
                    raise ValueError("Image/video animation currently supports Piper voice mode only.")
                media_path = self.media_config["image_path"] if mode == "image" else self.media_config["video_path"]
                if not media_path:
                    raise ValueError("The selected interviewer media is missing.")
                fallback = await asyncio.to_thread(load_preview_frame, media_path, mode)
                audio_track = AudioQueueTrack()
                video_track = VideoQueueTrack(fallback)
                peer.addTrack(audio_track)
                peer.addTrack(video_track)
                video_mode = "static_preview"
                detail = "WebRTC tracks are live. GPU animation is disconnected; video is a static preview until an animation worker is available."

            @peer.on("track")
            async def on_track(track):
                if track.kind == "audio":
                    self.candidate_track = track
                    if self.session is not None:
                        self.session.candidate_track = track
                    task = asyncio.create_task(self._drain_candidate_audio(track))
                    self.candidate_tasks.add(task)
                    task.add_done_callback(self.candidate_tasks.discard)

            @peer.on("connectionstatechange")
            async def on_connection_state_change():
                state = peer.connectionState
                try:
                    await self.send_json({"type": "status", "status": state, "detail": detail})
                except Exception:
                    pass
                if state in {"failed", "closed"}:
                    await self._cleanup_peer()

            await peer.setRemoteDescription(RTCSessionDescription(sdp=sdp, type="offer"))
            self.remote_description_set = True
            for candidate_data in self.pending_ice_candidates:
                await peer.addIceCandidate(_aiortc_candidate(candidate_data))
            self.pending_ice_candidates.clear()
            remote_candidates = content.get("candidates", [])
            if len(remote_candidates) > 100:
                raise ValueError("Too many ICE candidates.")
            for candidate_data in remote_candidates:
                await peer.addIceCandidate(_aiortc_candidate(candidate_data))
            await peer.addIceCandidate(None)

            answer = await peer.createAnswer()
            await peer.setLocalDescription(answer)
            for _ in range(50):
                if peer.iceGatheringState == "complete":
                    break
                await asyncio.sleep(0.1)
            answer_sdp, candidates = _ice_candidates(peer.localDescription.sdp)
            self.session = WebRTCSession(
                interview_id=self.interview_id,
                session_id=str(uuid.uuid4()),
                peer_connection=peer,
                audio_track=audio_track if mode != "prerecorded" else None,
                video_track=video_track if mode != "prerecorded" else None,
                candidate_track=self.candidate_track,
                media_player=self.media_player,
            )
            register(self.session)
            await self.send_json({
                "type": "answer", "sdpType": "answer", "sdp": answer_sdp,
                "candidates": candidates, "videoMode": video_mode,
            })
            await self.send_json({"type": "status", "status": "connecting", "detail": detail})
        except Exception as exc:
            await self.send_json({"type": "error", "message": str(exc)[:500]})
            await self._close_peer()

    async def _handle_candidate(self, data):
        if self.peer is None or not data:
            return
        if not self.remote_description_set:
            self.pending_ice_candidates.append(data)
            return
        try:
            await self.peer.addIceCandidate(_aiortc_candidate(data))
        except Exception as exc:
            await self.send_json({"type": "error", "message": f"Invalid ICE candidate: {exc}"})

    async def _drain_candidate_audio(self, track):
        try:
            while True:
                frame = await track.recv()
                # Stage 5 receives and drains microphone frames. Speech recognition is Stage 6.
                self.candidate_audio_frames = getattr(self, "candidate_audio_frames", 0) + frame.samples
        except Exception:
            return

    async def _cleanup_peer(self):
        if self.session is not None:
            unregister(self.interview_id, self.session.session_id)
            self.session = None
        if self.peer is not None and self.peer.connectionState != "closed":
            await self.peer.close()
        self.peer = None
        for task in list(self.candidate_tasks):
            task.cancel()
        self.candidate_tasks.clear()
        for player in (self.media_player, self.extra_player):
            if player:
                for track in (player.audio, player.video):
                    if track:
                        track.stop()
        self.media_player = None
        self.extra_player = None

    async def _close_peer(self):
        await self._cleanup_peer()

    async def disconnect(self, close_code):
        await self._cleanup_peer()
