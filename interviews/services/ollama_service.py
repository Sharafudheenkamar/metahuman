import json
import os
import requests
from interviews.models import Interview, InterviewMessage

OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434/api/generate")
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "llama3.2:1b")

class OllamaError(RuntimeError):
    pass

def _prompt(interview: Interview) -> str:
    history = list(interview.messages.order_by("timestamp", "id").values_list("speaker", "message"))[-12:]
    lines = [
        "You are a professional human interviewer conducting a live interview.",
        f"Interview type: {interview.get_interview_type_display()}. Difficulty: {interview.get_difficulty_display()}.",
        "Ask one question at a time. Keep each response concise, natural, and relevant to the candidate's last answer.",
        "Do not introduce yourself with a long speech. If there is no candidate answer yet, begin with a brief greeting and one opening question.",
        "Do not claim to be human or make up candidate facts.",
        "Conversation so far:",
    ]
    for speaker, message in history:
        label = {"interviewer": "Interviewer", "candidate": "Candidate", "system": "Note"}.get(speaker, speaker)
        lines.append(f"{label}: {message[:500]}")
    lines.append("Interviewer:")
    return "\n".join(lines)

def stream_response(interview: Interview):
    """Yield response text from Ollama's newline-delimited streaming API."""
    try:
        response = requests.post(
            OLLAMA_URL,
            json={"model": OLLAMA_MODEL, "prompt": _prompt(interview), "stream": True,
                  "options": {"num_predict": 120, "num_ctx": 2048, "temperature": 0.7}},
            stream=True,
            timeout=(5, 15),
        )
    except requests.RequestException as exc:
        raise OllamaError(f"Could not connect to Ollama at {OLLAMA_URL}. Start Ollama and check the configured model.") from exc
    try:
        if response.status_code >= 400:
            detail = response.text[:500]
            raise OllamaError(f"Ollama returned HTTP {response.status_code}: {detail}")
        for line in response.iter_lines(decode_unicode=True):
            if not line:
                continue
            try:
                data = json.loads(line)
            except json.JSONDecodeError as exc:
                raise OllamaError("Ollama returned an invalid streaming response.") from exc
            if data.get("error"):
                raise OllamaError(str(data["error"]))
            token = data.get("response", "")
            if token:
                yield token
            if data.get("done"):
                break
    except requests.RequestException as exc:
        raise OllamaError("The Ollama response stream was interrupted.") from exc
    finally:
        response.close()
