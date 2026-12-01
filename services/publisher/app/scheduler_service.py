#!/usr/bin/env python3
"""Persistent scheduled video processing and publishing service."""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo


VIDEO_EXTENSIONS = {".mp4", ".mov", ".mkv", ".webm", ".avi"}


def log(message: str) -> None:
    print(f"{datetime.now().astimezone().isoformat(timespec='seconds')} {message}", flush=True)


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def run(command: list[str]) -> bool:
    log("Запуск: " + " ".join(command[:3]) + (" ..." if len(command) > 3 else ""))
    return subprocess.run(command, check=False).returncode == 0


class Service:
    def __init__(self, config_path: Path) -> None:
        self.config_path = config_path.resolve()
        self.config = load_json(self.config_path)
        self.root = Path(__file__).resolve().parent
        self.input_dir = Path(self.config["input_dir"])
        self.work_dir = Path(self.config["work_dir"])
        self.archive_dir = Path(self.config["archive_dir"])
        self.ad_image = Path(self.config["ad_image"])
        self.accounts = Path(self.config.get("accounts", "/config/accounts.json"))
        self.env_file = Path(self.config.get("env_file", "/config/.env"))
        self.timezone = ZoneInfo(self.config.get("timezone", "UTC"))
        self.times = set(self.config.get("times", ["10:00", "20:00"]))
        if not self.times:
            raise ValueError("Укажите хотя бы один слот публикации в times")
        for value in self.times:
            try:
                parsed = datetime.strptime(value, "%H:%M")
                if parsed.strftime("%H:%M") != value:
                    raise ValueError(value)
            except ValueError as exc:
                raise ValueError(f"некорректное время публикации: {value}") from exc
        self.slot_state = Path(self.config.get("state_file", "/data/state/scheduler.json"))
        for directory in (self.input_dir, self.work_dir, self.archive_dir, self.slot_state.parent):
            directory.mkdir(parents=True, exist_ok=True)

    def prepare_if_needed(self) -> list[Path]:
        generated = self.work_dir / "generated"
        ready = list(self.work_dir.glob("*.mp4"))
        for batch in generated.glob("advert-*"):
            first_part = min(batch.glob("*.mp4"), default=None)
            if first_part:
                ready.append(first_part)
        ready.sort(key=lambda p: (p.stat().st_mtime, p.name))
        if ready:
            return ready
        sources = sorted(
            (p for p in self.input_dir.iterdir() if p.is_file() and p.suffix.lower() in VIDEO_EXTENSIONS),
            key=lambda p: (p.stat().st_mtime, p.name),
        )
        if not sources:
            return []
        source = sources[0]
        command = [
            sys.executable,
            str(self.root / "video_ad_splitter.py"),
            str(source),
            str(self.ad_image),
            "--output-dir",
            str(self.work_dir),
            "--duration",
            str(self.config.get("clip_duration", 60)),
            "--position",
            self.config.get("ad_position", "bottom-right"),
            "--width",
            str(self.config.get("ad_width_percent", 28)),
        ]
        if self.config.get("vertical_short", False):
            command.append("--vertical-short")
        if not run(command):
            log(f"Не удалось обработать {source.name}; повторю в следующий слот")
            return []
        source_archive = self.archive_dir / "sources"
        source_archive.mkdir(parents=True, exist_ok=True)
        shutil.move(str(source), str(source_archive / source.name))
        return sorted(self.work_dir.glob(f"{source.stem}_part_*.mp4"))

    def publish_one(self) -> bool:
        ready = self.prepare_if_needed()
        if not ready:
            log("Очередь пуста")
            return True
        clip = ready[0]
        pattern = clip.name
        targets = self.config.get("publish_to", ["instagram", "youtube"])
        ok = True
        if "instagram" in targets:
            ok = run([
                sys.executable, str(self.root / "publish_instagram.py"), str(clip.parent),
                "--config", str(self.accounts), "--env-file", str(self.env_file),
                "--pattern", pattern, "--caption", self.config.get("instagram_caption", "{filename}"),
                "--use-caption-files", "--yes",
            ]) and ok
        if "youtube" in targets:
            ok = run([
                sys.executable, str(self.root / "publish_youtube.py"), str(clip.parent),
                "--config", str(self.accounts), "--pattern", pattern,
                "--title", self.config.get("youtube_title", "{filename} — часть {part}"),
                "--description", self.config.get("youtube_description", "{filename}"),
                "--comment", self.config.get("youtube_comment", ""), "--yes",
            ]) and ok
        if ok:
            published_dir = self.archive_dir / "published"
            published_dir.mkdir(parents=True, exist_ok=True)
            shutil.move(str(clip), str(published_dir / clip.name))
            log(f"Полностью опубликован и архивирован: {clip.name}")
        else:
            log(f"Не все каналы приняли {clip.name}; успешные не будут продублированы")
        return ok

    def run_forever(self) -> None:
        state = load_json(self.slot_state) if self.slot_state.exists() else {"completed_slots": []}
        completed = set(state.get("completed_slots", []))
        log(f"Сервис запущен; часовой пояс {self.timezone}, слоты {sorted(self.times)}")
        while True:
            now = datetime.now(self.timezone)
            hhmm = now.strftime("%H:%M")
            slot = f"{now.date().isoformat()}T{hhmm}"
            if hhmm in self.times and slot not in completed:
                self.publish_one()
                completed.add(slot)
                completed = {item for item in completed if item[:10] >= now.date().isoformat()}
                pending_state = self.slot_state.with_suffix(".tmp")
                pending_state.write_text(
                    json.dumps({"completed_slots": sorted(completed)}, indent=2) + "\n",
                    encoding="utf-8",
                )
                pending_state.replace(self.slot_state)
            time.sleep(20)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", type=Path, default=Path("/config/service.json"))
    parser.add_argument("--run-once", action="store_true")
    args = parser.parse_args()
    service = Service(args.config)
    if args.run_once:
        raise SystemExit(0 if service.publish_one() else 1)
    service.run_forever()


if __name__ == "__main__":
    main()
