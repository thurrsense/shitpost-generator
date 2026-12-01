# Publisher service

Сервис отвечает только за подготовку и публикацию контента:

- `app/video_ad_splitter.py` — FFmpeg-обработка и нарезка;
- `app/publish_instagram.py` — Instagram Reels;
- `app/publish_youtube.py` — YouTube Shorts и комментарии;
- `app/scheduler_service.py` — очередь и ежедневные слоты;
- `app/youtube_auth.py` — однократная OAuth-авторизация YouTube;
- `Dockerfile` и `requirements.txt` — окружение сервиса.

Видео в `/data/input` обрабатываются в режиме нарезки с баннером.
AI-генератор атомарно помещает готовые наборы частей в `generated/` внутри
`work_dir`. Планировщик публикует эти части в порядке номеров. Состояние
доставки хранится в каталоге набора.
