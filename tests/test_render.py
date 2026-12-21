"""End-to-end render with a fake voice. Needs FFmpeg."""

import shutil
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from videomaker import VideoSettings, make_video
from videomaker import ffmpeg

from .fake_voice import FakeVoice

pytestmark = pytest.mark.skipif(
    shutil.which("ffmpeg") is None, reason="FFmpeg is not installed"
)


def _images(folder: Path) -> list[Path]:
    paths = []
    for i, (color, size) in enumerate([("#b04a3a", (1600, 1000)), ("#2f6f8f", (900, 1400)), ("#4f8f4a", (1200, 1200))]):
        im = Image.new("RGB", size, color)
        d = ImageDraw.Draw(im)
        d.rectangle([size[0] // 4, size[1] // 4, size[0] * 3 // 4, size[1] * 3 // 4], outline="white", width=20)
        p = folder / f"img{i}.png"
        im.save(p)
        paths.append(p)
    return paths


def _music(folder: Path) -> Path:
    p = folder / "music.mp3"
    ffmpeg.run(["-f", "lavfi", "-i", "sine=frequency=440:duration=4", "-c:a", "libmp3lame", str(p)])
    return p


@pytest.mark.parametrize(
    "fmt,mode,transition",
    [("landscape", "fill", "crossfade"), ("shorts", "fit", "fade_black")],
)
def test_make_video(tmp_path, fmt, mode, transition):
    script = (
        "The village slept under a silver moon.\n\n"
        "Far away, a wolf began to howl.\n\n"
        "And then, silence."
    )
    settings = VideoSettings(
        format=fmt, image_mode=mode, transition=transition, music=_music(tmp_path), fps=24
    )
    stages = []
    out = make_video(
        _images(tmp_path), script, tmp_path / "out.mp4", settings,
        voice=FakeVoice(), progress=lambda s, f: stages.append(s),
    )
    assert out.exists()
    log = ffmpeg.run(["-i", str(out), "-f", "null", "-"])
    w, h = settings.size
    assert f"{w}x{h}" in log
    # 3 scenes: lead + spoken + tail each, spoken = max(1, words * 0.3)
    words = [7, 7, 3]
    expected = sum(settings.lead_seconds + max(1.0, n * 0.3) + settings.tail_seconds for n in words)
    if transition == "crossfade":
        expected -= 2 * settings.fade_seconds  # scenes overlap while blending
    assert abs(ffmpeg.media_duration(out) - expected) < 0.5
    assert stages[-1] == "Done"
