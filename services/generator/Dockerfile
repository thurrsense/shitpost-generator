FROM node:22-bookworm-slim AS node
FROM python:3.12-slim-bookworm
COPY --from=node /usr/local/bin/node /usr/local/bin/node

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY services/generator/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY services/generator/app ./app
COPY services/generator/skills ./skills
COPY services/publisher/app/video_ad_splitter.py ./app/
CMD ["python", "app/generator.py"]
