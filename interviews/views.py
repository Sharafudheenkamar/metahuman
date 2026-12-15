import json
import logging
import re
import uuid
from django.contrib.auth.decorators import login_required
from django.http import FileResponse, HttpResponseBadRequest, JsonResponse, StreamingHttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from interviewers.models import Interviewer
from gpu_worker.client import get_gpu_worker
from webrtc.session_manager import get_session
from .forms import InterviewSetupForm
from .models import Interview, InterviewMessage
from .services.ollama_service import OllamaError, stream_response
from .services.piper_service import PiperError, generate_sentence
from .services.turn_service import audio_dir, turns

logger = logging.getLogger(__name__)

@login_required
def dashboard(request):
    qs = Interview.objects.all()
    worker_status = get_gpu_worker().health()
    return render(request, "dashboard.html", {"interviewer_count": Interviewer.objects.count(), "interview_count": qs.count(), "active_count": qs.filter(status="active").count(), "completed_count": qs.filter(status="completed").count(), "recent": qs.select_related("interviewer").order_by("-created_at")[:6], "gpu_status": worker_status.state.value.replace("_", " ").title(), "gpu_detail": worker_status.detail})

@login_required
def setup(request):
    form = InterviewSetupForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        item = form.save()
        return redirect("interview-detail", pk=item.pk)
    return render(request, "interviews/setup.html", {"form": form})

@login_required
def history(request):
    items = Interview.objects.select_related("interviewer").order_by("-created_at")
    return render(request, "interviews/history.html", {"interviews": items})

@login_required
def detail(request, pk):
    item = get_object_or_404(Interview.objects.select_related("interviewer").prefetch_related("messages"), pk=pk)
    if request.method == "POST" and request.POST.get("action") == "finish" and item.status in {"planned", "active"}:
        turns.cancel(item.pk)
        media_session = get_session(item.pk)
        if media_session and media_session.audio_track:
            media_session.audio_track.clear()
        item.finish()
        return redirect("interview-detail", pk=item.pk)
    worker_status = get_gpu_worker().health()
    return render(request, "interviews/detail.html", {"item": item, "gpu_status": worker_status.state.value.replace("_", " ").title(), "gpu_detail": worker_status.detail})

def _sse(event, **payload):
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"

def _complete_sentences(buffer):
    result = []
    while True:
        match = re.search(r"[.!?](?:[\"'’)]*)\s+", buffer)
        if not match:
            break
        result.append(buffer[:match.end()].strip())
        buffer = buffer[match.end():]
    return result, buffer

@login_required
def respond(request, pk):
    if request.method != "POST":
        return HttpResponseBadRequest("POST required")
    interview = get_object_or_404(Interview.objects.select_related("interviewer"), pk=pk)
    if interview.status not in {"planned", "active"}:
        return JsonResponse({"error": "This interview is no longer active."}, status=409)
    if interview.voice_mode != "piper":
        return JsonResponse({"error": "AI turns currently support Piper voice mode. Original recorded audio and voice cloning remain separate modes."}, status=409)
    if get_session(interview.pk) is None:
        return JsonResponse({"error": "Connect the authenticated WebRTC stream before starting an interview turn."}, status=409)
    answer = request.POST.get("candidate_answer", "").strip()
    opening = request.POST.get("opening") == "1"
    if len(answer) > 4000:
        return JsonResponse({"error": "Please keep each answer under 4,000 characters."}, status=400)
    if not answer and not opening:
        return JsonResponse({"error": "Enter a candidate answer or begin the interview."}, status=400)
    try:
        turn_id = uuid.UUID(request.POST.get("turn_id", ""))
    except (ValueError, AttributeError):
        return JsonResponse({"error": "A valid turn ID is required."}, status=400)
    if answer:
        InterviewMessage.objects.create(interview=interview, speaker="candidate", message=answer)
    if interview.status == "planned":
        interview.start()
    cancelled = turns.begin(interview.pk, str(turn_id))

    def generate():
        response_text = []
        sentence_buffer = ""
        index = 0
        completed = False
        directory = audio_dir(interview.pk, turn_id)
        directory.mkdir(parents=True, exist_ok=True)
        yield _sse("status", message="Connecting to Ollama…")
        try:
            for token in stream_response(interview):
                if cancelled.is_set():
                    break
                response_text.append(token)
                sentence_buffer += token
                yield _sse("text", text=token)
                sentences, sentence_buffer = _complete_sentences(sentence_buffer)
                for sentence in sentences:
                    if cancelled.is_set():
                        break
                    index += 1
                    path = generate_sentence(sentence, directory / f"chunk-{index:04d}.wav", cancelled)
                    media_session = get_session(interview.pk)
                    if media_session is None or not media_session.enqueue_audio(path):
                        raise PiperError("WebRTC disconnected before the speech chunk could be sent.")
                    yield _sse("audio", transport="webrtc", sentence=index)
            if not cancelled.is_set():
                if sentence_buffer.strip():
                    index += 1
                    path = generate_sentence(sentence_buffer.strip(), directory / f"chunk-{index:04d}.wav", cancelled)
                    media_session = get_session(interview.pk)
                    if media_session is None or not media_session.enqueue_audio(path):
                        raise PiperError("WebRTC disconnected before the speech chunk could be sent.")
                    yield _sse("audio", transport="webrtc", sentence=index)
                final_text = "".join(response_text).strip()
                if final_text and not cancelled.is_set():
                    InterviewMessage.objects.create(interview=interview, speaker="interviewer", message=final_text)
                    completed = True
            yield _sse("done", cancelled=cancelled.is_set(), completed=completed)
        except (OllamaError, PiperError) as exc:
            yield _sse("error", message=str(exc))
        except Exception:
            logger.exception("Unexpected error during interview turn %s", turn_id)
            yield _sse("error", message="The interviewer response failed. Check the Django log for details.")
        except GeneratorExit:
            cancelled.set()
            raise
        finally:
            turns.finish(interview.pk, str(turn_id))

    response = StreamingHttpResponse(generate(), content_type="text/event-stream; charset=utf-8")
    response["Cache-Control"] = "no-cache, no-transform"
    response["X-Accel-Buffering"] = "no"
    return response

@login_required
def cancel_turn(request, pk):
    if request.method != "POST":
        return HttpResponseBadRequest("POST required")
    interview = get_object_or_404(Interview, pk=pk)
    turn_id = request.POST.get("turn_id")
    if not turn_id:
        turns.cancel(interview.pk)
    else:
        try:
            turn_id = str(uuid.UUID(turn_id))
        except ValueError:
            return JsonResponse({"error": "Invalid turn ID."}, status=400)
        turns.cancel(interview.pk, turn_id)
    media_session = get_session(interview.pk)
    if media_session and media_session.audio_track:
        media_session.audio_track.clear()
    return JsonResponse({"cancelled": True})

@login_required
def audio_chunk(request, pk, turn_id, filename):
    interview = get_object_or_404(Interview, pk=pk)
    if not re.fullmatch(r"chunk-\d{4}\.wav", filename):
        return HttpResponseBadRequest("Invalid audio chunk name")
    path = audio_dir(interview.pk, turn_id) / filename
    if not path.is_file():
        return JsonResponse({"error": "Audio chunk not found."}, status=404)
    return FileResponse(path.open("rb"), content_type="audio/wav", filename=filename)
