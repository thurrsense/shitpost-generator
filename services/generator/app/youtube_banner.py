"""Find a popular YouTube video and reuse the publisher's banner splitter."""

import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, urlparse


PARTS = 5
SECONDS = 30
VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}")
SPLITTER = Path(__file__).with_name("video_ad_splitter.py")


def youtube_id(value: str) -> str:
    url = urlparse(value)
    if url.scheme == "https" and url.hostname in {"youtube.com", "www.youtube.com", "m.youtube.com"}:
        if url.path == "/watch":
            identifier = parse_qs(url.query).get("v", [""])[0]
        else:
            prefix, _, identifier = url.path.lstrip("/").partition("/")
            if prefix != "shorts":
                identifier = ""
    elif url.scheme == "https" and url.hostname == "youtu.be":
        identifier = url.path.lstrip("/")
    else:
        identifier = ""
    if not VIDEO_ID.fullmatch(identifier):
        raise ValueError("Укажите ссылку на одно видео YouTube")
    return identifier


def yt_dlp(*args: str, capture: bool = False) -> str:
    result = subprocess.run(
        ["yt-dlp", "--ignore-config", "--no-playlist", "--js-runtimes", "node", *args],
        check=True, text=True, stdout=subprocess.PIPE if capture else None,
    )
    return result.stdout or ""


def popular(query: str) -> str:
    results = yt_dlp("--flat-playlist", "--dump-single-json", "--", f"ytsearch20:{query}", capture=True)
    eligible = [
        item for item in json.loads(results)["entries"]
        if item and VIDEO_ID.fullmatch(item.get("id") or "")
        and (item.get("duration") or 0) >= PARTS * SECONDS
        and not item.get("is_live")
        and (item.get("view_count") or 0) > 0
    ]
    if not eligible:
        raise ValueError("По теме нет результатов с известным числом просмотров и длиной от 150 секунд")
    return max(eligible, key=lambda item: item["view_count"])["id"]


def prepare(identifier: str, job: Path, settings: dict) -> tuple[dict, list[Path]]:
    url = f"https://www.youtube.com/watch?v={identifier}"
    source = job / f"{job.name}.mp4"
    metadata_file = job / "youtube.json"
    if metadata_file.exists():
        info = json.loads(metadata_file.read_text(encoding="utf-8"))
    else:
        info = json.loads(yt_dlp("--skip-download", "--dump-single-json", "--", url, capture=True))
        if (info.get("duration") or 0) < PARTS * SECONDS or info.get("is_live"):
            raise ValueError("Нужна завершённая запись YouTube длиной от 150 секунд")
        selected = {key: info.get(key) for key in ("title", "channel", "view_count", "license")}
        selected["url"] = url
        metadata_file.write_text(json.dumps(selected, ensure_ascii=False, indent=2), encoding="utf-8")
        info = selected
    if not source.exists():
        yt_dlp(
            "--format", "bv*[height<=1080]+ba/b[height<=1080]",
            "--merge-output-format", "mp4", "--remux-video", "mp4",
            "--output", str(source.with_suffix(".%(ext)s")), "--", url,
        )
    expected = [job / f"{job.name}_part_{index:03d}.mp4" for index in range(PARTS)]
    if not all(path.is_file() for path in expected):
        with TemporaryDirectory(dir=job) as staging:
            subprocess.run([
                sys.executable, str(SPLITTER), str(source), settings["ad_image"],
                "--output-dir", staging, "--duration", str(SECONDS), "--max-parts", str(PARTS),
                "--vertical-short", "--position", settings.get("ad_position", "bottom-right"),
                "--width", str(settings.get("ad_width_percent", 28)),
            ], check=True)
            for path in expected:
                (Path(staging) / path.name).replace(path)
    return info, expected
