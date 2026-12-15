# MuseTalk 1.5 Kaggle experiment

This notebook is a controlled offline experiment runner. It loads pretrained weights once, runs one or two short jobs, and saves MP4 plus benchmark JSON under `/kaggle/working`. It does **not** open a public endpoint, tunnel, or persistent service.

## Model choice and comparison

| Option | Custom image | Custom video | Live/streaming shape | Hardware and setup | Decision |
|---|---|---|---|---|---|
| **MuseTalk 1.5** | Yes. Its inference path accepts an image as `video_path`; the notebook tests a single uploaded portrait and audio. | Yes. It accepts a video path and a separate speech audio path, then writes a lip-synced MP4. | Upstream has a real-time inference path, but the general inference script processes audio/video assets and writes output files. The Django integration will use a replaceable worker adapter; no real-time performance is assumed. | Upstream recommends Python 3.10 and CUDA 11.7, with PyTorch 2.0.1/cu118 and MMLab dependencies. The notebook creates an isolated Python 3.10 environment because current Kaggle images use Python 3.12. Upstream reports 30+ FPS on V100 for its real-time path; its Gradio note reports about five minutes for an 8-second clip on an RTX 3050 Ti 4 GB in fp16. Neither is a Kaggle benchmark. | **Selected for Stage 4**: pretrained, image and video input, and no per-interviewer model training. |
| **LiveTalking** | Supports custom avatars through its model integrations and avatar preparation flow. | Supports video/avatar input; its documented avatar preparation uses a silent source clip for MuseTalk and Wav2Lip. | A complete streaming framework with WebRTC, MuseTalk/Wav2Lip, session handling, and TTS integration. | More packages and another server to integrate. Its current docs report real-time thresholds and GPU-specific FPS; they recommend stronger GPUs for MuseTalk than this laptop has. Underlying model/checkpoint terms remain separate from the framework license. | Keep as a WebRTC reference for a later stage; don’t couple Django to it yet. |

MuseTalk edits a 256×256 face region in each output frame. It is a talking-face/lip-sync model, not a full-body animation or camera-control model. It can preprocess/cache an avatar’s landmarks, but each new image/video still needs its own face preprocessing. The official repository reports identity detail loss and frame jitter among known limitations. It says the code is MIT and weights are available for any purpose, while third-party components and datasets keep their own terms; check the repository `NOTICE` and the exact checkpoints before redistribution or commercial use.

### Kaggle compatibility note

Kaggle’s current default Python image is Python 3.12. MuseTalk’s upstream environment recommends Python 3.10 and pins packages such as NumPy 1.23.5 and TensorFlow 2.12. The notebook therefore uses `uv` to install Python 3.10 into `/kaggle/working` and runs MuseTalk from that isolated environment rather than downgrading the Kaggle notebook kernel. GPU/Internet availability and quotas are controlled by Kaggle and can vary. The official Kaggle docs currently describe bounded sessions (up to 12 hours) and temporary notebook storage, so this is experiment compute, not a live Django inference host.

## Kaggle setup

1. Create a **private** Kaggle notebook, choose an available GPU accelerator, enable Internet for installation and model downloads, and add your own interviewer photo, optional silent/consented source video, and Piper WAV as a **private dataset**.
2. Import `gpu_worker_setup.ipynb` and edit the three input paths in the input cell.
3. Run the cells top to bottom. Installation and checkpoint download take time and several gigabytes. Keep the media and notebook private; only upload assets you have permission to process.
4. Inspect `/kaggle/working/musetalk-results/benchmark.json` and play the generated MP4s in notebook output.
5. Save/download the notebook outputs before the Kaggle session expires. Do not rely on its local filesystem after the session ends.

The notebook makes a short five-second test clip from the portrait/audio and trims an optional input video to the same duration. It then invokes MuseTalk once with both tasks (when video is supplied), so the pretrained model loads once per run. It records GPU name, elapsed inference seconds, output FPS, resolution, frame count, and stream-duration difference. Results are the measurements from your Kaggle run; this repo contains no measured Kaggle numbers yet.

## Worker contract

`gpu_worker.protocol` defines the Django-facing interface and worker states. `gpu_worker.client` implements a generic authenticated HTTP adapter for a **future persistent GPU server**. It does not call Kaggle. Kaggle returns files as notebook artifacts; do not connect Django directly to an ephemeral notebook. To make live worker calls later, deploy this contract on a persistent authorized GPU host:

- `GET /v1/health/` → `{ "status": "disconnected|connecting|loading_model|ready|processing|error", "model": "MuseTalk 1.5", "detail": "..." }`.
- `POST /v1/jobs/` → multipart `session_id`, `mode` (`image` or `video`), `interviewer_media`, and `audio`; return HTTP 202 with `{ "job_id": "...", "session_id": "...", "status": "queued" }`.
- `GET /v1/jobs/{job_id}/` → `{ "job_id": "...", "session_id": "...", "status": "queued|processing|completed|failed|cancelled", "result_url": "...", "inference_ms": 1234, "error": "..." }`.
- `DELETE /v1/jobs/{job_id}/` → cancel queued/running work.
- A completed job's `result_url` returns the MP4 bytes.

Require bearer authentication and HTTPS for remote workers. Then configure `GPU_WORKER_URL` and `GPU_WORKER_TOKEN`.

## Reference links

- MuseTalk official repository: https://github.com/TMElyralab/MuseTalk
- MuseTalk license and component notice: https://github.com/TMElyralab/MuseTalk/blob/main/NOTICE
- LiveTalking usage and avatar preparation: https://doc.livetalking.ai/en/docs/usage/
- Kaggle notebooks and session documentation: https://www.kaggle.com/docs/notebooks
