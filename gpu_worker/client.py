import os
import time
from pathlib import Path
from urllib.parse import urljoin, urlsplit
import requests
from .protocol import AnimationJob, JobState, WorkerState, WorkerStatus, WorkerError

class GpuWorkerClient:
    """HTTP client for a future persistent worker; Kaggle notebooks are artifact-only."""
    def __init__(self, base_url=None, token=None, *, connect_timeout=3, request_timeout=30, health_timeout=3):
        self.base_url = (base_url if base_url is not None else os.getenv("GPU_WORKER_URL", "")).rstrip("/")
        self.token = token if token is not None else os.getenv("GPU_WORKER_TOKEN", "")
        if self.base_url:
            parsed = urlsplit(self.base_url)
            if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
                raise ValueError("GPU_WORKER_URL must be an http(s) base URL without embedded credentials, query, or fragment.")
            if self.token and parsed.scheme != "https" and parsed.hostname not in {"localhost", "127.0.0.1", "::1"}:
                raise ValueError("Use HTTPS when sending GPU_WORKER_TOKEN to a non-local worker.")
        self.connect_timeout = connect_timeout
        self.request_timeout = request_timeout
        self.health_timeout = health_timeout
        self.session = requests.Session()
        if self.token:
            self.session.headers["Authorization"] = f"Bearer {self.token}"

    def _url(self, path):
        return urljoin(self.base_url + "/", path.lstrip("/"))

    def _json(self, response):
        try:
            response.raise_for_status()
            return response.json()
        except requests.RequestException as exc:
            raise WorkerError(f"GPU worker request failed: {exc}") from exc
        except ValueError as exc:
            raise WorkerError("GPU worker returned invalid JSON.") from exc

    @staticmethod
    def _state(value):
        try:
            return WorkerState(value)
        except ValueError:
            return WorkerState.ERROR

    def health(self) -> WorkerStatus:
        if not self.base_url:
            return WorkerStatus(WorkerState.DISCONNECTED, "GPU_WORKER_URL is not configured.")
        try:
            response = self.session.get(self._url("v1/health/"), timeout=(self.connect_timeout, self.health_timeout))
            data = self._json(response)
            return WorkerStatus(self._state(data.get("status", "error")), data.get("detail", ""), data.get("model", ""), data.get("checked_at", ""))
        except requests.RequestException as exc:
            return WorkerStatus(WorkerState.DISCONNECTED, f"GPU worker is unreachable: {exc}")
        except WorkerError as exc:
            return WorkerStatus(WorkerState.ERROR, str(exc))

    def submit(self, *, session_id, mode, media_path, audio_path) -> AnimationJob:
        if not self.base_url:
            raise WorkerError("Set GPU_WORKER_URL to use a persistent GPU worker.")
        if mode not in {"image", "video"}:
            raise WorkerError("Animation mode must be image or video; prerecorded playback is not a worker job.")
        session_id = str(session_id)
        try:
            with Path(media_path).open("rb") as media, Path(audio_path).open("rb") as audio:
                response = self.session.post(
                    self._url("v1/jobs/"),
                    data={"session_id": session_id, "mode": mode},
                    files={"interviewer_media": (Path(media_path).name, media), "audio": (Path(audio_path).name, audio)},
                    timeout=(self.connect_timeout, self.request_timeout),
                )
            data = self._json(response)
        except requests.RequestException as exc:
            raise WorkerError(f"Could not submit GPU job: {exc}") from exc
        return self._job(data, session_id=session_id)

    def get_job(self, job_id) -> AnimationJob:
        if not self.base_url:
            raise WorkerError("Set GPU_WORKER_URL to use a persistent GPU worker.")
        try:
            response = self.session.get(self._url(f"v1/jobs/{job_id}/"), timeout=(self.connect_timeout, self.request_timeout))
            return self._job(self._json(response))
        except requests.RequestException as exc:
            raise WorkerError(f"Could not read GPU job status: {exc}") from exc

    def cancel(self, job_id) -> bool:
        if not self.base_url:
            return False
        try:
            response = self.session.delete(self._url(f"v1/jobs/{job_id}/"), timeout=(self.connect_timeout, self.request_timeout))
            response.raise_for_status()
            return response.status_code in {200, 202, 204}
        except requests.RequestException as exc:
            raise WorkerError(f"Could not cancel GPU job: {exc}") from exc

    def download_result(self, job: AnimationJob, destination) -> Path:
        if job.state != JobState.COMPLETED or not job.result_url:
            raise WorkerError("GPU job has no completed result to download.")
        target = Path(destination)
        target.parent.mkdir(parents=True, exist_ok=True)
        url = job.result_url if job.result_url.startswith("https://") or job.result_url.startswith("http://") else self._url(job.result_url)
        temporary = target.with_suffix(target.suffix + ".part")
        try:
            with self.session.get(url, stream=True, timeout=(self.connect_timeout, 600)) as response:
                response.raise_for_status()
                with temporary.open("wb") as output:
                    for chunk in response.iter_content(1024 * 1024):
                        if chunk:
                            output.write(chunk)
            temporary.replace(target)
            return target
        except requests.RequestException as exc:
            temporary.unlink(missing_ok=True)
            raise WorkerError(f"Could not download GPU result: {exc}") from exc

    @staticmethod
    def _job(data, session_id=""):
        try:
            state = JobState(data.get("status", "failed"))
        except ValueError:
            state = JobState.FAILED
        return AnimationJob(
            job_id=str(data.get("job_id", "")), session_id=str(data.get("session_id", session_id)), state=state,
            result_url=str(data.get("result_url", "")), error=str(data.get("error", "")),
            inference_ms=float(data["inference_ms"]) if data.get("inference_ms") is not None else None,
        )


def get_gpu_worker():
    return GpuWorkerClient()
