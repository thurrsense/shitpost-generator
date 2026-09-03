# Publisher service

Сервис отвечает только за подготовку и публикацию контента:

- `app/video_ad_splitter.py` — FFmpeg-обработка и нарезка;
- `app/publish_instagram.py` — Instagram Reels;
- `app/publish_youtube.py` — YouTube Shorts и комментарии;
- `app/scheduler_service.py` — очередь и два ежедневных запуска;
- `app/youtube_auth.py` — однократная OAuth-авторизация YouTube;
- `Dockerfile` и `requirements.txt` — окружение сервиса.

Контракт с другими сервисами простой: готовое исходное видео помещается в
`/data/input`. Publisher сам забирает его, обрабатывает и архивирует.
