#!/usr/bin/env python3
"""Upload local MP4 clips to one or more YouTube channels."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path


def part_number(path: Path, fallback: int) -> int:
    match = re.search(r"_part_(\d+)$", path.stem)
    return int(match.group(1)) + 1 if match else fallback


def fail(message: str) -> "NoReturn":
    print(f"Ошибка: {message}", file=sys.stderr)
    raise SystemExit(2)


YOUTUBE_SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.force-ssl",
]


def youtube_client(account: dict):
    try:
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from googleapiclient.discovery import build
    except ImportError as exc:
        raise RuntimeError("не установлены Google API библиотеки из requirements.txt") from exc

    token_path = Path(account["token_file"])
    if not token_path.is_file():
        raise RuntimeError(f"не найден OAuth-токен: {token_path}")
    credentials = Credentials.from_authorized_user_file(str(token_path), YOUTUBE_SCOPES)
    if credentials.expired and credentials.refresh_token:
        credentials.refresh(Request())
        token_path.write_text(credentials.to_json(), encoding="utf-8")
    if not credentials.valid:
        raise RuntimeError(f"OAuth-токен недействителен: {token_path}")

    return build("youtube", "v3", credentials=credentials, cache_discovery=False)


def upload_video(youtube, video: Path, account: dict, title: str, description: str) -> str:
    from googleapiclient.http import MediaFileUpload

    body = {
        "snippet": {
            "title": title[:100],
            "description": description[:5000],
            "tags": account.get("tags", []),
            "categoryId": str(account.get("category_id", "22")),
        },
        "status": {
            "privacyStatus": account.get("privacy_status", "public"),
            "selfDeclaredMadeForKids": bool(account.get("made_for_kids", False)),
        },
    }
    request = youtube.videos().insert(
        part="snippet,status",
        body=body,
        media_body=MediaFileUpload(str(video), chunksize=8 * 1024 * 1024, resumable=True),
    )
    response = None
    while response is None:
        _, response = request.next_chunk()
    video_id = response.get("id")
    if not video_id:
        raise RuntimeError(f"YouTube не вернул ID видео: {response}")
    return str(video_id)


def post_comment(youtube, video_id: str, text: str) -> str:
    channels = youtube.channels().list(part="id", mine=True).execute().get("items", [])
    if not channels:
        raise RuntimeError("не удалось определить ID YouTube-канала")
    response = youtube.commentThreads().insert(
        part="snippet",
        body={
            "snippet": {
                "channelId": channels[0]["id"],
                "videoId": video_id,
                "topLevelComment": {"snippet": {"textOriginal": text}},
            }
        },
    ).execute()
    comment_id = response.get("snippet", {}).get("topLevelComment", {}).get("id")
    if not comment_id:
        raise RuntimeError(f"YouTube не вернул ID комментария: {response}")
    return str(comment_id)


def main() -> None:
    from googleapiclient.errors import HttpError

    parser = argparse.ArgumentParser(description="Публикует MP4 в YouTube.")
    parser.add_argument("clips", type=Path)
    parser.add_argument("--config", type=Path, default=Path("accounts.json"))
    parser.add_argument("--pattern", default="*.mp4")
    parser.add_argument("--title", default="{filename} — часть {part}")
    parser.add_argument("--description", default="{filename}")
    parser.add_argument("--comment", default="", help="комментарий после загрузки; пусто — не создавать")
    parser.add_argument("--yes", action="store_true")
    args = parser.parse_args()
    if not args.yes:
        fail("публикация не начата; добавьте --yes")
    config = json.loads(args.config.read_text(encoding="utf-8"))
    accounts = config.get("youtube", [])
    clips = sorted(path for path in args.clips.glob(args.pattern) if path.is_file())
    if not accounts:
        fail("в конфигурации нет аккаунтов youtube")
    if not clips:
        fail("не найдено видео для публикации")
    state_path = args.clips / ".youtube-published.json"
    state = json.loads(state_path.read_text()) if state_path.exists() else {}
    comments_path = args.clips / ".youtube-comments.json"
    comments = json.loads(comments_path.read_text()) if comments_path.exists() else {}
    failures = 0
    for account in accounts:
        name = account.get("name", "youtube")
        for part, clip in enumerate(clips, 1):
            key = f"{name}:{clip.name}"
            values = {"filename": clip.stem, "part": part_number(clip, part)}
            try:
                youtube = youtube_client(account)
                if key in state:
                    video_id = state[key]
                    print(f"Видео уже загружено: {key} ({video_id})")
                else:
                    print(f"Публикация {clip.name} → YouTube/{name}")
                    video_id = upload_video(
                        youtube, clip, account, args.title.format(**values), args.description.format(**values)
                    )
                    state[key] = video_id
                    state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n")
                    print(f"Опубликовано: https://youtu.be/{video_id}")
                if args.comment and key not in comments:
                    comment_id = post_comment(youtube, video_id, args.comment.format(**values))
                    comments[key] = comment_id
                    comments_path.write_text(
                        json.dumps(comments, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
                    )
                    print(f"Комментарий добавлен: {comment_id}")
            except (RuntimeError, KeyError, OSError, HttpError) as exc:
                failures += 1
                print(f"Ошибка {key}: {exc}", file=sys.stderr)
                continue
    if failures:
        fail(f"неудачных публикаций: {failures}")


if __name__ == "__main__":
    main()
