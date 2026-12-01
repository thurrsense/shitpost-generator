#!/usr/bin/env python3
"""Split a video into fixed-length MP4 clips and overlay an advertising image."""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path


POSITIONS = {
    "top-left": "{m}:{m}",
    "top-right": "W-w-{m}:{m}",
    "bottom-left": "{m}:H-h-{m}",
    "bottom-right": "W-w-{m}:H-h-{m}",
    "bottom-center": "(W-w)/2:H-h-{m}",
    "below-video": "(W-w)/2:(H+405)/2+{m}",
    "center": "(W-w)/2:(H-h)/2",
}


def fail(message: str) -> "NoReturn":
    print(f"Ошибка: {message}", file=sys.stderr)
    raise SystemExit(2)


def executable(name: str) -> str:
    path = shutil.which(name)
    if not path:
        fail(
            f"не найден {name}. Установите FFmpeg и убедитесь, что {name} доступен в PATH"
        )
    return path


def probe_duration(ffprobe: str, video: Path) -> float:
    command = [
        ffprobe,
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "json",
        str(video),
    ]
    try:
        result = subprocess.run(command, check=True, text=True, capture_output=True)
        duration = float(json.loads(result.stdout)["format"]["duration"])
    except (subprocess.CalledProcessError, KeyError, ValueError, json.JSONDecodeError) as exc:
        details = getattr(exc, "stderr", "").strip()
        fail(f"не удалось прочитать длительность видео{': ' + details if details else ''}")
    if duration <= 0:
        fail("у видео некорректная длительность")
    return duration


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(
        description="Нарезает видео на MP4-фрагменты и добавляет рекламный баннер."
    )
    result.add_argument("video", type=Path, help="исходное видео")
    result.add_argument("ad_image", type=Path, help="PNG/JPG/WebP с рекламой")
    result.add_argument(
        "-o", "--output-dir", type=Path, default=Path("clips"), help="папка результата"
    )
    result.add_argument(
        "--duration", type=float, default=60, help="длина фрагмента в секундах (60)"
    )
    result.add_argument(
        "--position", choices=POSITIONS, default="bottom-right", help="положение баннера"
    )
    result.add_argument(
        "--width", type=float, default=28, help="ширина баннера в %% от ширины кадра (28)"
    )
    result.add_argument("--max-parts", type=int, help="максимальное число полных частей")
    result.add_argument("--margin", type=int, default=24, help="отступ от края в пикселях (24)")
    result.add_argument(
        "--opacity", type=float, default=1.0, help="прозрачность баннера от 0 до 1 (1)"
    )
    result.add_argument(
        "--vertical-short",
        action="store_true",
        help="поместить исходное видео по центру холста 720x1280 с полями сверху и снизу",
    )
    result.add_argument("--crf", type=int, default=20, help="качество H.264: 0–51, меньше — лучше (20)")
    result.add_argument("--preset", default="medium", help="preset кодека x264 (medium)")
    result.add_argument("--overwrite", action="store_true", help="перезаписать существующие фрагменты")
    result.add_argument("--dry-run", action="store_true", help="показать команду, не запускать FFmpeg")
    result.add_argument(
        "--publish-instagram", action="store_true", help="после нарезки опубликовать все фрагменты"
    )
    result.add_argument("--accounts", type=Path, default=Path("accounts.json"))
    result.add_argument("--env-file", type=Path, default=Path(".env"))
    result.add_argument("--caption", default="{filename}", help="подпись Reel; доступны {filename}, {part}")
    return result


def validate(args: argparse.Namespace) -> None:
    if not args.video.is_file():
        fail(f"видео не найдено: {args.video}")
    if not args.ad_image.is_file():
        fail(f"изображение не найдено: {args.ad_image}")
    if args.max_parts is not None and args.max_parts < 1:
        fail("--max-parts должен быть больше 0")
    if args.duration <= 0:
        fail("--duration должен быть больше 0")
    if not 1 <= args.width <= 100:
        fail("--width должен быть от 1 до 100")
    if args.margin < 0:
        fail("--margin не может быть отрицательным")
    if not 0 <= args.opacity <= 1:
        fail("--opacity должен быть от 0 до 1")
    if not 0 <= args.crf <= 51:
        fail("--crf должен быть от 0 до 51")


def build_command(
    args: argparse.Namespace, ffmpeg: str, output_pattern: Path, *, start: float | None = None,
) -> list[str]:
    x_y = POSITIONS[args.position].format(m=args.margin)
    fraction = args.width / 100
    if args.vertical_short:
        base_filter = (
            "[0:v]scale=720:1280:force_original_aspect_ratio=decrease:"
            "force_divisible_by=2,pad=720:1280:(ow-iw)/2:(oh-ih)/2:color=black[base];"
        )
        banner_filter = f"[1:v]scale={round(720 * fraction)}:-1[ad];"
        base_label = "base"
    else:
        base_filter = "[0:v]null[base];"
        banner_filter = (
            f"[1:v][base]scale2ref=w=main_w*{fraction:.6f}:h=-1[ad][base_ref];"
        )
        base_label = "base_ref"
    # scale2ref makes the banner width relative to the actual video resolution.
    filters = (
        base_filter
        + banner_filter
        + f"[ad]format=rgba,colorchannelmixer=aa={args.opacity:.6f}[ad_alpha];"
        + f"[{base_label}][ad_alpha]overlay={x_y}:format=auto:shortest=1[v]"
    )
    keyframes = f"expr:gte(t,n_forced*{args.duration:g})"
    seek = [] if start is None else ["-ss", f"{start:g}"]
    if start is None:
        output_options = [
            "-force_key_frames", keyframes, "-sc_threshold", "0", "-shortest",
            "-f", "segment", "-segment_time", f"{args.duration:g}", "-reset_timestamps", "1",
            "-segment_format_options", "movflags=+faststart",
        ]
    else:
        output_options = ["-r", "30", "-t", f"{args.duration:g}", "-movflags", "+faststart"]
    return [
        ffmpeg,
        "-hide_banner",
        "-loglevel",
        "warning",
        "-y" if args.overwrite else "-n",
        *seek,
        "-i",
        str(args.video),
        "-loop",
        "1",
        "-i",
        str(args.ad_image),
        "-filter_complex",
        filters,
        "-map",
        "[v]",
        "-map",
        "0:a?",
        "-c:v",
        "libx264",
        "-preset",
        args.preset,
        "-crf",
        str(args.crf),
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        *output_options,
        str(output_pattern),
    ]


def main() -> None:
    args = parser().parse_args()
    validate(args)
    ffmpeg = executable("ffmpeg")
    ffprobe = executable("ffprobe")
    duration = probe_duration(ffprobe, args.video)
    expected = max(1, int((duration + args.duration - 0.000001) // args.duration))
    if args.max_parts is not None:
        if duration < args.max_parts * args.duration:
            fail("видео слишком короткое для указанного числа полных частей")
        expected = args.max_parts
    output_pattern = args.output_dir / f"{args.video.stem}_part_%03d.mp4"

    if not args.overwrite:
        existing = list(args.output_dir.glob(f"{args.video.stem}_part_*.mp4")) if args.output_dir.exists() else []
        if existing:
            fail(f"в {args.output_dir} уже есть фрагменты этого видео; используйте --overwrite")

    if args.max_parts is None:
        commands = [build_command(args, ffmpeg, output_pattern)]
    else:
        commands = [
            build_command(
                args, ffmpeg, args.output_dir / f"{args.video.stem}_part_{index:03d}.mp4",
                start=index * args.duration,
            )
            for index in range(args.max_parts)
        ]
    if args.dry_run:
        import shlex

        for command in commands:
            print(shlex.join(command))
        return

    args.output_dir.mkdir(parents=True, exist_ok=True)
    print(f"Видео: {duration:.1f} с; ожидается фрагментов: {expected}")
    print(f"Результат: {args.output_dir.resolve()}")
    try:
        for command in commands:
            subprocess.run(command, check=True)
    except subprocess.CalledProcessError as exc:
        fail(f"FFmpeg завершился с кодом {exc.returncode}")
    created = sorted(args.output_dir.glob(f"{args.video.stem}_part_*.mp4"))
    if args.max_parts is not None and len(created) != expected:
        fail(f"ожидалось {expected} частей, получено {len(created)}")
    print(f"Готово: создано файлов — {len(created)}")
    if args.publish_instagram:
        publisher = Path(__file__).with_name("publish_instagram.py")
        publish_command = [
            sys.executable,
            str(publisher),
            str(args.output_dir),
            "--config",
            str(args.accounts),
            "--env-file",
            str(args.env_file),
            "--caption",
            args.caption,
            "--pattern",
            f"{args.video.stem}_part_*.mp4",
            "--yes",
        ]
        print("Запускаю публикацию в Instagram...")
        subprocess.run(publish_command, check=True)


if __name__ == "__main__":
    main()
