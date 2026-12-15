from pathlib import Path
import json, shutil, subprocess, tempfile
from django import forms
from .models import Interviewer

MAX_IMAGE = 10 * 1024 * 1024
MAX_VIDEO = 250 * 1024 * 1024
MAX_AUDIO = 50 * 1024 * 1024

def probe_upload(upload, require_video=False, require_audio=False):
    """Decode uploaded media metadata with ffprobe, removing the temporary copy immediately."""
    executable = shutil.which("ffprobe")
    if not executable:
        raise forms.ValidationError("ffprobe is required to validate audio and video uploads.")
    upload.seek(0)
    with tempfile.NamedTemporaryFile(suffix=Path(upload.name).suffix) as temp:
        for chunk in upload.chunks():
            temp.write(chunk)
        temp.flush()
        try:
            result = subprocess.run(
                [executable, "-v", "error", "-show_entries", "format=duration:stream=codec_type",
                 "-of", "json", temp.name], capture_output=True, text=True, timeout=20, check=True)
            info = json.loads(result.stdout)
        except (subprocess.SubprocessError, json.JSONDecodeError):
            raise forms.ValidationError("Media could not be decoded by ffprobe.")
    streams = {stream.get("codec_type") for stream in info.get("streams", [])}
    try:
        duration = float(info.get("format", {}).get("duration", 0))
    except (TypeError, ValueError):
        duration = 0
    if duration <= 0:
        raise forms.ValidationError("Media has no valid duration.")
    if require_video and "video" not in streams:
        raise forms.ValidationError("The MP4 file does not contain a video stream.")
    if require_audio and "audio" not in streams:
        raise forms.ValidationError("The audio file does not contain an audio stream.")
    upload.seek(0)

class InterviewerForm(forms.ModelForm):
    class Meta:
        model = Interviewer
        fields = ["name", "description", "image", "video", "original_audio", "voice_sample", "animation_mode", "voice_mode", "voice_permission_confirmed"]

    def _upload(self, field, suffixes, max_bytes, magic=None):
        f = self.cleaned_data.get(field)
        if not f:
            return f
        if f.size > max_bytes:
            raise forms.ValidationError(f"File is too large (maximum {max_bytes // (1024*1024)} MB).")
        ext = Path(f.name).suffix.lower()
        if ext not in suffixes:
            raise forms.ValidationError(f"Unsupported file extension: {ext or '(none)'}.")
        head = f.read(16)
        f.seek(0)
        if magic and not magic(head):
            raise forms.ValidationError("File contents do not match the selected media type.")
        return f

    def clean_image(self):
        f = self._upload("image", {".jpg", ".jpeg", ".png", ".webp"}, MAX_IMAGE)
        if f:
            from PIL import Image, UnidentifiedImageError
            try:
                im = Image.open(f)
                im.verify()
                f.seek(0)
                im = Image.open(f)
                if im.width < 128 or im.height < 128:
                    raise forms.ValidationError("Image must be at least 128 × 128 pixels.")
                if im.format not in {"JPEG", "PNG", "WEBP"}:
                    raise forms.ValidationError("Image contents must be JPEG, PNG, or WEBP.")
            except (UnidentifiedImageError, OSError):
                raise forms.ValidationError("This image cannot be decoded.")
            finally:
                f.seek(0)
        return f

    def clean_video(self):
        f = self._upload("video", {".mp4"}, MAX_VIDEO, lambda b: len(b) >= 12 and b[4:8] == b"ftyp")
        if f: probe_upload(f, require_video=True)
        return f

    def clean_original_audio(self):
        return self._audio("original_audio")

    def clean_voice_sample(self):
        return self._audio("voice_sample")

    def _audio(self, field):
        f = self._upload(field, {".wav", ".mp3", ".m4a"}, MAX_AUDIO,
            lambda b: b.startswith(b"RIFF") or b.startswith(b"ID3") or b[:2] in (bytes([255, 251]), bytes([255, 243]), bytes([255, 242])) or b[4:8] == b"ftyp")
        if f: probe_upload(f, require_audio=True)
        return f

    def clean(self):
        data = super().clean()
        mode = data.get("animation_mode")
        if mode == "image" and not (data.get("image") or getattr(self.instance, "image", None)):
            self.add_error("image", "Image animation mode requires an interviewer image.")
        if mode in {"video", "prerecorded"} and not (data.get("video") or getattr(self.instance, "video", None)):
            self.add_error("video", "This animation mode requires an interviewer video.")
        if data.get("voice_mode") == "clone" and not (data.get("voice_sample") or getattr(self.instance, "voice_sample", None)):
            self.add_error("voice_sample", "Authorized voice mode requires an uploaded voice sample.")
        has_voice_media = any(data.get(field) or getattr(self.instance, field, None)
                              for field in ("voice_sample", "original_audio"))
        if (has_voice_media or data.get("voice_mode") in {"original", "clone"}) and not data.get("voice_permission_confirmed"):
            self.add_error("voice_permission_confirmed", "Confirm the speaker has given informed permission before using voice media.")
        return data
