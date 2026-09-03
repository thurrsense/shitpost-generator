# Video Content Automation

Проект автоматически обрабатывает исходные видео, добавляет рекламный баннер и дважды
в день публикует по одному фрагменту в Instagram и YouTube.

## Структура

```text
advert/
├── compose.yaml
├── config/
│   └── examples/             # безопасные шаблоны без секретов
├── data/
│   ├── input/                # входящие исходные видео
│   ├── assets/               # изображения и рекламные материалы
│   ├── work/                 # очередь готовых фрагментов
│   ├── archive/              # исходники и опубликованные ролики
│   └── state/                # состояние расписания
└── services/
    ├── publisher/            # готовый сервис обработки и публикации
    │   ├── app/
    │   ├── Dockerfile
    │   └── requirements.txt
    └── generator/            # отдельное место для AI-генератора
```

Подробнее о внутренностях: [Publisher](services/publisher/README.md) и
[Generator](services/generator/README.md).

## Быстрый запуск

```bash
mkdir -p config/youtube
cp config/examples/service.json config/service.json
cp config/examples/accounts.json config/accounts.json
cp config/examples/.env.example config/.env
```

Затем:

1. Укажите два времени и часовой пояс в `config/service.json`.
2. Замените `https://example.com` на ссылку вашего сайта.
3. Заполните Instagram-аккаунты в `config/accounts.json` и токены в `config/.env`.
4. Положите рекламное изображение в `data/assets/product-ad.png`.
5. Положите исходные видео в `data/input/`.

Запуск сервиса:

```bash
docker compose build
docker compose up -d
docker compose logs -f publisher
```

Остановка: `docker compose down`.

## Расписание и очередь

В `config/service.json` должны быть ровно два разных времени:

```json
{
  "timezone": "Europe/Moscow",
  "times": ["10:00", "20:00"]
}
```

В каждый слот публикуется один фрагмент. При пустом `data/work` сервис берёт самое
старое видео из `data/input`, добавляет баннер и режет его на минутные части.
Состояние хранится на хосте в `data/`, поэтому перезапуски контейнера не создают
дубли. Если одна платформа недоступна, повторяется только недостающая операция.

Проверка одного прохода без ожидания расписания:

```bash
docker compose run --rm publisher python app/scheduler_service.py \
  --config /config/service.json --run-once
```

## YouTube OAuth

В Google Cloud включите YouTube Data API v3, создайте Desktop OAuth client и
скачайте `client_secrets.json`. Однократно авторизуйте каждый канал локально:

```bash
python3 -m venv .venv
.venv/bin/pip install -r services/publisher/requirements.txt
.venv/bin/python services/publisher/app/youtube_auth.py \
  --client-secrets client_secrets.json \
  --output config/youtube/my_channel_token.json
```

Путь токена должен совпадать с `token_file` в `config/accounts.json`. Авторизация
запрашивает `youtube.upload` и `youtube.force-ssl`: второй scope нужен для
автоматического комментария.

## Ручные команды разработки

Нарезка без публикации:

```bash
python3 services/publisher/app/video_ad_splitter.py input.mp4 product-ad.png \
  --output-dir clips
```

Публикация подготовленных файлов в Instagram:

```bash
python3 services/publisher/app/publish_instagram.py clips \
  --config config/accounts.json --env-file config/.env --yes
```

## Ограничения платформ

- Instagram API работает с профессиональными аккаунтами Business/Creator.
- Официальные Instagram и YouTube API не позволяют закреплять комментарии.
- Instagram API не создаёт собственный верхнеуровневый комментарий под новым Reel,
  поэтому ссылка размещается в `instagram_caption`.
- YouTube-комментарий задаётся параметром `youtube_comment` в `service.json`.
- TikTok Content Posting API запрещает добавленное промо-брендирование, поэтому
  автоматическая публикация рекламных роликов в TikTok не включена.
- AI-генератор пока только выделен структурно; провайдер генерации ещё не выбран.
