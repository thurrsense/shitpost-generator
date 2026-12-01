#!/usr/bin/env python3
"""Publish local MP4 clips as Instagram Reels using Meta's official API."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path


def part_number(path: Path, fallback: int) -> int:
    match = re.search(r"_part_(\d+)$", path.stem)
    return int(match.group(1)) + 1 if match else fallback


def fail(message: str) -> "NoReturn":
    print(f"Ошибка: {message}", file=sys.stderr)
    raise SystemExit(2)


def load_dotenv(path: Path) -> None:
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip()
        if value[:1] == value[-1:] and value[:1] in {"'", '"'}:
            value = value[1:-1]
        os.environ.setdefault(key, value)


def request_json(
    url: str,
    *,
    method: str = "GET",
    fields: dict[str, object] | None = None,
    headers: dict[str, str] | None = None,
    body: bytes | None = None,
    timeout: int = 300,
) -> dict:
    if fields is not None:
        encoded = urllib.parse.urlencode(fields).encode()
        body = encoded if method == "POST" else None
        if method == "GET":
            url += ("&" if "?" in url else "?") + encoded.decode()
    req = urllib.request.Request(url, data=body, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            payload = response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        details = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {exc.code}: {details}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"сетевая ошибка: {exc.reason}") from exc
    try:
        return json.loads(payload) if payload else {}
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"API вернул не JSON: {payload[:300]}") from exc


def publish_reel(
    video: Path,
    account: dict,
    caption: str,
    version: str,
    poll_seconds: int,
    timeout_seconds: int,
) -> str:
    token_env = account["access_token_env"]
    token = os.environ.get(token_env)
    if not token:
        raise RuntimeError(f"не задан секрет {token_env}")
    user_id = str(account["user_id"])
    host = account.get("graph_host", "graph.facebook.com")
    graph = f"https://{host}/{version}"

    container = request_json(
        f"{graph}/{user_id}/media",
        method="POST",
        fields={
            "access_token": token,
            "media_type": "REELS",
            "upload_type": "resumable",
            "caption": caption,
            "share_to_feed": str(account.get("share_to_feed", True)).lower(),
        },
    )
    container_id = container.get("id")
    if not container_id:
        raise RuntimeError(f"не получен ID контейнера: {container}")

    upload_url = container.get(
        "uri", f"https://rupload.facebook.com/ig-api-upload/{version}/{container_id}"
    )
    size = video.stat().st_size
    with video.open("rb") as stream:
        upload = request_json(
            upload_url,
            method="POST",
            headers={
                "Authorization": f"OAuth {token}",
                "offset": "0",
                "file_size": str(size),
                "Content-Length": str(size),
                "Content-Type": "video/mp4",
            },
            body=stream.read(),
        )
    if upload.get("success") is False:
        raise RuntimeError(f"Meta не приняла видео: {upload}")

    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        status = request_json(
            f"{graph}/{container_id}",
            fields={"fields": "status_code,status", "access_token": token},
        )
        code = status.get("status_code")
        if code == "FINISHED":
            break
        if code in {"ERROR", "EXPIRED"}:
            raise RuntimeError(f"обработка видео завершилась ошибкой: {status}")
        time.sleep(poll_seconds)
    else:
        raise RuntimeError("Meta слишком долго обрабатывает видео")

    result = request_json(
        f"{graph}/{user_id}/media_publish",
        method="POST",
        fields={"creation_id": container_id, "access_token": token},
    )
    media_id = result.get("id")
    if not media_id:
        raise RuntimeError(f"публикация не подтверждена: {result}")
    return str(media_id)


def main() -> None:
    parser = argparse.ArgumentParser(description="Публикует MP4-фрагменты как Instagram Reels.")
    parser.add_argument("clips", type=Path, help="папка с MP4-фрагментами")
    parser.add_argument("--config", type=Path, default=Path("accounts.json"))
    parser.add_argument("--env-file", type=Path, default=Path(".env"))
    parser.add_argument("--caption", default="{filename}", help="шаблон: {filename}, {part}")
    parser.add_argument("--use-caption-files", action="store_true")
    parser.add_argument("--pattern", default="*.mp4", help="маска файлов для публикации")
    parser.add_argument("--api-version", default="v25.0")
    parser.add_argument("--delay", type=int, default=5, help="пауза между публикациями")
    parser.add_argument("--poll", type=int, default=5, help="интервал проверки обработки")
    parser.add_argument("--timeout", type=int, default=600, help="таймаут обработки одного Reel")
    parser.add_argument("--yes", action="store_true", help="обязательное подтверждение публикации")
    args = parser.parse_args()

    if not args.yes:
        fail("публикация не начата; проверьте настройки и добавьте --yes")
    if not args.clips.is_dir():
        fail(f"папка не найдена: {args.clips}")
    if not args.config.is_file():
        fail(f"конфигурация не найдена: {args.config}")
    load_dotenv(args.env_file)
    config = json.loads(args.config.read_text(encoding="utf-8"))
    accounts = config.get("instagram", [])
    clips = sorted(path for path in args.clips.glob(args.pattern) if path.is_file())
    if not accounts:
        fail("в конфигурации нет аккаунтов instagram")
    if not clips:
        fail("в папке нет MP4-фрагментов")

    state_path = args.clips / ".instagram-published.json"
    state = json.loads(state_path.read_text()) if state_path.exists() else {}
    failures = 0
    for account in accounts:
        name = account.get("name", str(account.get("user_id", "account")))
        for index, clip in enumerate(clips, start=1):
            key = f"{name}:{clip.name}"
            if key in state:
                print(f"Пропуск {key}: уже опубликован ({state[key]})")
                continue
            caption_file = clip.with_suffix(".caption.txt")
            if args.use_caption_files and caption_file.is_file():
                caption = caption_file.read_text(encoding="utf-8").strip()
            else:
                caption = args.caption.format(filename=clip.stem, part=part_number(clip, index))
            print(f"Публикация {clip.name} → @{name}")
            try:
                media_id = publish_reel(
                    clip, account, caption, args.api_version, args.poll, args.timeout
                )
            except (RuntimeError, KeyError) as exc:
                failures += 1
                print(f"Ошибка {key}: {exc}", file=sys.stderr)
                continue
            state[key] = media_id
            state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n")
            print(f"Опубликовано: {media_id}")
            if args.delay:
                time.sleep(args.delay)
    if failures:
        fail(f"неудачных публикаций: {failures}; успешные сохранены в {state_path}")


if __name__ == "__main__":
    main()
