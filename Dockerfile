FROM python:3.13-slim
RUN apt-get update && apt-get install -y ffmpeg nodejs npm && rm -rf /var/lib/apt/lists/*
RUN node --version && which node
WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt && pip install -U yt-dlp
RUN yt-dlp --version
COPY . .
CMD ["python", "-u", "botmusic.py"]
