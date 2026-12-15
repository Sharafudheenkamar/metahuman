import os
import subprocess
import sys
import time
from pathlib import Path
from django.conf import settings

class PiperError(RuntimeError):
    pass

def generate_sentence(text: str, output_path: Path, cancelled, timeout=45) -> Path:
    """Generate one WAV sentence, checking the session cancellation flag while Piper runs."""
    voice = Path(os.environ.get("PIPER_VOICE", settings.BASE_DIR / "voices/en_US-ryan-medium.onnx")).expanduser().resolve()
    if not voice.is_file():
        raise PiperError(f"Piper voice file was not found: {voice}")
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    command = [sys.executable, "-m", "piper", "--model", str(voice), "--output_file", str(output_path)]
    try:
        process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    except OSError as exc:
        raise PiperError(f"Could not start Piper: {exc}") from exc
    started = time.monotonic()
    try:
        try:
            process.communicate(input=text.encode("utf-8"), timeout=0.25)
        except subprocess.TimeoutExpired:
            while process.poll() is None:
                if cancelled.is_set():
                    process.kill()
                    process.communicate()
                    output_path.unlink(missing_ok=True)
                    raise PiperError("Speech generation was cancelled.")
                if time.monotonic() - started > timeout:
                    process.kill()
                    _, stderr = process.communicate()
                    raise PiperError(f"Piper exceeded the {timeout}-second sentence timeout: {stderr.decode(errors='replace')[-500:]}")
                try:
                    process.communicate(timeout=0.25)
                except subprocess.TimeoutExpired:
                    continue
        if cancelled.is_set():
            output_path.unlink(missing_ok=True)
            raise PiperError("Speech generation was cancelled.")
        if process.returncode != 0 or not output_path.is_file() or output_path.stat().st_size < 44:
            raise PiperError("Piper failed to generate a valid WAV file.")
        return output_path
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate()
