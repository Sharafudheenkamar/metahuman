
import requests
import subprocess
import re
import queue
import threading

OLLAMA_URL = "http://localhost:11434/api/generate"
MODEL = "llama3.2:1b"
VOICE = "voices/en_US-ryan-medium.onnx"

audio_queue = queue.Queue()

def generate_speech(text):
    """Convert one text chunk into speech."""
    process = subprocess.Popen(
        [
            "python", "-m", "piper",
            "--model", VOICE,
            "--output_file", "-"
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL
    )

    audio, _ = process.communicate(input=text.encode("utf-8"))

    filename = f"chunk_{threading.get_ident()}.wav"

    # Piper output to stdout is raw WAV data.
    with open(filename, "wb") as f:
        f.write(audio)

    audio_queue.put(filename)


def play_audio():
    while True:
        filename = audio_queue.get()

        if filename is None:
            break

        subprocess.run(
            ["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet", filename]
        )

        audio_queue.task_done()


def stream_interview():
    prompt = """
    You are a professional human interviewer.
    Ask the candidate one clear interview question.
    Speak naturally and keep your response short.
    """

    threading.Thread(target=play_audio, daemon=True).start()

    response = requests.post(
        OLLAMA_URL,
        json={
            "model": MODEL,
            "prompt": prompt,
            "stream": True
        },
        stream=True
    )

    buffer = ""

    for line in response.iter_lines():
        if not line:
            continue

        import json
        data = json.loads(line)

        token = data.get("response", "")
        buffer += token

        # Generate audio when a sentence is complete.
        if re.search(r'[.!?]\s*$', buffer):
            sentence = buffer.strip()
            buffer = ""

            print("Interviewer:", sentence)

            threading.Thread(
                target=generate_speech,
                args=(sentence,),
                daemon=True
            ).start()

    if buffer.strip():
        generate_speech(buffer.strip())

    audio_queue.join()
    audio_queue.put(None)


if __name__ == "__main__":
    stream_interview()
