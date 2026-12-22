"""Make a video from the command line.

Example:
    python cli.py --images my_images --script story.txt --out story.mp4
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from videomaker import VideoSettings, make_video
from videomaker.settings import DEFAULT_VOICE, FORMATS

IMAGE_TYPES = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Turn images and a script into a narrated video.")
    ap.add_argument("--images", required=True, type=Path, help="folder of images, used in name order")
    ap.add_argument("--script", required=True, type=Path, help="text file; blank lines separate scenes")
    ap.add_argument("--out", required=True, type=Path, help="output .mp4 path")
    ap.add_argument("--format", choices=list(FORMATS), default="landscape")
    ap.add_argument("--quality", choices=["720p", "1080p"], default="1080p")
    ap.add_argument("--voice", default=DEFAULT_VOICE, help="edge-tts voice name")
    ap.add_argument("--rate", default="-8%", help="speaking rate, e.g. -10%% or +5%%")
    ap.add_argument("--music", type=Path, help="background music file")
    ap.add_argument("--music-volume", type=float, default=0.12)
    ap.add_argument("--fit", action="store_true", help="show whole images over a blurred background")
    ap.add_argument("--no-captions", action="store_true")
    args = ap.parse_args(argv)

    images = sorted(p for p in args.images.iterdir() if p.suffix.lower() in IMAGE_TYPES)
    if not images:
        print(f"No images found in {args.images}", file=sys.stderr)
        return 1
    script = args.script.read_text(encoding="utf-8")
    settings = VideoSettings(
        format=args.format,
        quality=args.quality,
        voice=args.voice,
        voice_rate=args.rate,
        music=args.music,
        music_volume=args.music_volume,
        image_mode="fit" if args.fit else "fill",
        captions=not args.no_captions,
    )

    def progress(stage: str, fraction: float) -> None:
        print(f"[{fraction:4.0%}] {stage}", flush=True)

    out = make_video(images, script, args.out, settings, progress=progress,
                     cache_dir=Path(__file__).parent / "cache")
    print(f"Saved {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
