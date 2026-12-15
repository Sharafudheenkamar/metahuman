from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Protocol

class WorkerState(str, Enum):
    DISCONNECTED = "disconnected"
    CONNECTING = "connecting"
    LOADING_MODEL = "loading_model"
    READY = "ready"
    PROCESSING = "processing"
    ERROR = "error"

class JobState(str, Enum):
    QUEUED = "queued"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"

@dataclass(frozen=True)
class WorkerStatus:
    state: WorkerState
    detail: str = ""
    model: str = ""
    checked_at: str = ""

@dataclass(frozen=True)
class AnimationJob:
    job_id: str
    session_id: str
    state: JobState
    result_url: str = ""
    error: str = ""
    inference_ms: float | None = None

class AnimationBackend(Protocol):
    """Replaceable boundary between Django and a persistent GPU worker."""
    def health(self) -> WorkerStatus: ...
    def submit(self, *, session_id: str, mode: str, media_path: Path, audio_path: Path) -> AnimationJob: ...
    def get_job(self, job_id: str) -> AnimationJob: ...
    def cancel(self, job_id: str) -> bool: ...
    def download_result(self, job: AnimationJob, destination: Path) -> Path: ...

class WorkerError(RuntimeError):
    pass
