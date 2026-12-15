# AI Human Interviewer

The project includes interviewer media management, Ollama/Piper turn streaming, a GPU worker adapter, and WebRTC signaling/media tracks. Speech recognition and live facial animation are not connected yet.

## 1. Start the app

From this directory:

```bash
source venv/bin/activate
python manage.py makemigrations interviewers interviews
python manage.py migrate
python manage.py createsuperuser
daphne config.asgi:application --bind 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000/ and sign in with the administrator account. Uploads are kept under `media/` and SQLite data in `db.sqlite3`.

## 2. Add an interviewer

Use **Interviewers → Add interviewer**. Provide a name and select the mode matching the uploaded asset:

- **Custom image animation** requires a JPG/JPEG, PNG, or WEBP portrait (minimum 128×128).
- **Video-driven lip sync** requires an MP4 video.
- **Prerecorded video** requires an MP4 video and represents playback of that source video.

The two video modes are labeled separately; the image and video-driven modes still need a connected animation worker for live facial animation. Original recorded audio and authorized voice samples are optional uploads. Select Piper, original audio, or authorized voice sample mode as appropriate. Voice cloning is not implemented yet. The form records your confirmation that the speaker gave informed permission before you can save voice media or select an original/clone voice mode.

Limits: image 10 MB, video 250 MB, audio 50 MB. Extension, file signature, size, and media integrity are checked; images are decoded with Pillow, while audio/video are decoded by `ffprobe` and checked for a positive duration and the expected stream. Face presence detection is not included yet.

## 3. Create interview records

Choose **New interview**, select an interviewer, interview type, difficulty, and duration (5–15 minutes). The session detail page records planned/active/completed status and maintains the interview transcript. The dashboard shows GPU worker status from the configured worker client; it reports `Disconnected` until `GPU_WORKER_URL` points at a compatible persistent worker.

## Notes

- This local development setup uses Django's development server and SQLite. Do not expose it to the internet as-is.
- Set `DJANGO_SECRET_KEY` and `DJANGO_DEBUG=0` before any non-local deployment.
- Django authentication, admin, CSRF protection, and login-required application views are enabled.
- Use Daphne to serve the ASGI application and WebSocket signaling. Microphone access requires localhost or HTTPS.
- This demo uses an in-memory Channels layer and a process-local WebRTC session registry. A multi-process deployment needs shared coordination and a production channel layer.


## Stage 3: Ollama and Piper turns

The interview page now streams model text from Ollama and generates a separate Piper WAV file as each sentence completes. Sentence audio is queued onto the interviewer WebRTC audio track. Stop response cancels generation and clears queued audio. Conversation messages are saved to the interview transcript after a complete response. Stage 5 sends the candidate microphone as an incoming WebRTC audio track; transcription remains Stage 6.

Run Ollama separately and verify the configured model before starting a turn:

```bash
ollama serve
# In a second terminal (only if the model is not already present):
ollama pull llama3.2:1b
curl http://localhost:11434/api/tags
```

Optional environment settings (set before starting Daphne):

```bash
export OLLAMA_URL=http://localhost:11434/api/generate
export OLLAMA_MODEL=llama3.2:1b
export PIPER_VOICE="$PWD/voices/en_US-ryan-medium.onnx"
```

Only interviews configured for Piper voice mode are supported by the Stage 3 turn endpoint. Original recorded audio and authorized voice cloning remain distinct modes and are not silently substituted with Piper. Sentence audio is placed in `media/generated_audio/`; remove old generated audio periodically if disk space is limited. Cancellation tokens are held in the Django process memory, which is suitable for this local single-process demonstration; a multi-worker deployment needs a shared cancellation store.


## Stage 4: GPU worker experiment

Model comparison, the Kaggle notebook, and the worker adapter are documented in [kaggle/README.md](kaggle/README.md). Import [kaggle/gpu_worker_setup.ipynb](kaggle/gpu_worker_setup.ipynb) into a private Kaggle notebook, select an available GPU, enable Internet for installation/downloads, attach your own assets as a private dataset, edit the input paths, and run all cells. The notebook emits measured results only when you run it; no Kaggle benchmark has been claimed from this laptop.

For a future persistent worker, configure `GPU_WORKER_URL` and `GPU_WORKER_TOKEN` in Django's environment. Use HTTPS for non-local workers. The client expects health, submit, status, cancellation, and result-download routes described in `kaggle/README.md`. Kaggle itself is used only as a temporary artifact-producing experiment environment.


## Stage 5: WebRTC signaling and media

Daphne serves authenticated Django Channels signaling at `/ws/interviews/<id>/signal/`. The browser and server exchange an offer/answer and bundled ICE candidates over the session-authenticated WebSocket. Interview media and the candidate microphone travel as actual WebRTC tracks. The candidate microphone track is received and drained; speech recognition is not implemented here.

For prerecorded mode, the source video and its original audio are sent over WebRTC. For image and video-driven modes, the stream carries Piper audio and a video track using the interviewer's static preview. The GPU worker is not connected to the live session, so this mode does not animate the face. The `VideoQueueTrack` has a handoff for worker-produced MP4 frames when that service is integrated.

On the interview page, select **Connect WebRTC** and allow microphone access. Local microphone capture works on `localhost` or an HTTPS origin. Typed candidate answers remain available for supported Piper interviews. This is a local single-process demonstration: the channel layer and live session registry are in memory.

## Stage 6: Candidate microphone and turn-taking

The browser captures the candidate microphone as a WebRTC track and, when the browser provides the Web Speech API, transcribes speech locally through that browser API. Final transcript text is placed into the candidate answer field and submitted after a short pause. If candidate speech is detected while interviewer audio generation is active, the browser cancels the current response and clears queued audio.

Supported browsers expose live transcription through `SpeechRecognition` or `webkitSpeechRecognition`. If unavailable, the typed candidate answer remains the fallback. Recognition support and accuracy vary by browser and region.

## Stage 7: Custom voice boundary

Authorized original/voice-sample uploads are validated and can be previewed by authenticated users. Interview modes do not silently substitute Piper or another voice. A real clone model must provide an approved synthesis adapter before a cloned voice can be added to the WebRTC pipeline. Without that model, clone mode is a preview-only boundary and must not be reported as live cloning.

## Stage 8: Demonstration limitations

Before a 5-minute or 15-minute run, test reconnection, WebRTC ICE state, microphone mute/unmute, typed fallback, turn cancellation, Ollama availability, Piper availability, and GPU worker loss. Persisted durations, latency, failures, and browser behavior must be measured during the run; this repository does not claim benchmark results until those measurements exist.

For an ngrok demonstration, start Daphne on port 8010 or on the port specified by the tunnel and set Django/CSRF settings if the public hostname differs:

```bash
set DJANGO_ALLOWED_HOSTS=127.0.0.1,localhost,.ngrok-free.app
set DJANGO_CSRF_TRUSTED_ORIGINS=https://*.ngrok-free.app
daphne config.asgi:application --bind 127.0.0.1 --port 8010
```
