import threading
from pathlib import Path
from django.conf import settings

class TurnRegistry:
    """In-process cancellation tokens, keyed by interview and client turn UUID."""
    def __init__(self):
        self._lock = threading.Lock()
        self._active = {}

    def begin(self, interview_id, turn_id):
        with self._lock:
            previous = self._active.get(interview_id)
            if previous:
                previous[1].set()
            event = threading.Event()
            self._active[interview_id] = (turn_id, event)
            return event

    def cancel(self, interview_id, turn_id=None):
        with self._lock:
            active = self._active.get(interview_id)
            if active and (turn_id is None or active[0] == turn_id):
                active[1].set()
                return True
        return False

    def finish(self, interview_id, turn_id):
        with self._lock:
            active = self._active.get(interview_id)
            if active and active[0] == turn_id:
                self._active.pop(interview_id, None)

turns = TurnRegistry()

def audio_dir(interview_id, turn_id):
    return Path(settings.MEDIA_ROOT) / "generated_audio" / str(interview_id) / str(turn_id)
