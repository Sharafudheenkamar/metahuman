FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV PIPER_VOICE=/app/voices/en_US-ryan-medium.onnx
ENV OLLAMA_URL=http://host.docker.internal:11434/api/generate

RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    libavcodec-extra \
    libgl1 \
    libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY . /app

EXPOSE 8010

CMD ["sh", "-c", "python manage.py migrate --noinput && python manage.py collectstatic --noinput && python -m daphne config.asgi:application --bind 0.0.0.0 --port 8010"]
