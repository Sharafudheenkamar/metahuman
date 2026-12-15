import threading
from dataclasses import dataclass
from typing import Any

@dataclass
class WebRTCSession:
    interview_id: int
    session_id: str
    peer_connection: Any
    audio_track: Any = None
    video_track: Any = None
    candidate_track: Any = None
    media_player: Any = None

    def enqueue_audio(self, path):
        if self.audio_track is None:
            return False
        self.audio_track.enqueue_wav(path)
        return True

_sessions = {}
_lock = threading.RLock()

def register(session):
    with _lock:
        existing = _sessions.get(session.interview_id)
        if existing is not None and existing.session_id != session.session_id:
            raise RuntimeError("This interview already has a WebRTC connection.")
        _sessions[session.interview_id] = session

def get_session(interview_id):
    with _lock:
        return _sessions.get(interview_id)

def unregister(interview_id, session_id):
    with _lock:
        current = _sessions.get(interview_id)
        if current is not None and current.session_id == session_id:
            _sessions.pop(interview_id, None)

def clear_sessions():
    with _lock:
        _sessions.clear()
