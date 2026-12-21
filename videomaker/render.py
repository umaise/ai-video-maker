"""Make a full video from images and a script."""

from __future__ import annotations

import shutil
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable

from . import ffmpeg
from .captions import group_lines, restore_punctuation, write_ass
from .scenes import MOTIONS, prepare_image, render_segment
from .script import Scene, build_scenes
from .settings import VideoSettings
from .voice import EdgeVoice, VoiceEngine

Progress = Callable[[str, float], None]


def _noop(stage: str, fraction: float) -> None:
    pass


def make_video(
    images: list[Path],
    script: str,
    out_path: Path,
    settings: VideoSettings | None = None,
    voice: VoiceEngine | None = None,
    progress: Progress = _noop,
    scenes: list[Scene] | None = None,
    keep_workdir: bool = False,
) -> Path:
    """Render images + script to an MP4 at out_path and return the path.

    Pass scenes to use an already edited image/text pairing instead of
    splitting the script automatically.
    """
    settings = settings or VideoSettings()
    voice = voice or EdgeVoice(settings.voice, settings.voice_rate, settings.voice_pitch)
    scenes = scenes or build_scenes(script, [Path(p) for p in images])
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    workdir = Path(tempfile.mkdtemp(prefix="videomaker_"))
    try:
        n = len(scenes)

        # 1. Narration for each scene.
        narrations: list[tuple[str | None, list]] = []
        for i, sc in enumerate(scenes):
            progress(f"Recording narration {i + 1} of {n}", i / n)
            if sc.text.strip():
                name = f"voice_{i:03d}.mp3"
                words = voice.synthesize(sc.text, workdir / name)
                narrations.append((name, restore_punctuation(words, sc.text)))
            else:
                narrations.append((None, []))

        # 2. Images, timing and captions.
        jobs = []
        for i, (sc, (audio, words)) in enumerate(zip(scenes, narrations)):
            progress(f"Preparing image {i + 1} of {n}", i / n)
            img = f"image_{i:03d}.jpg"
            prepare_image(sc.image, workdir / img, settings.size, settings.image_mode)
            if audio:
                spoken = ffmpeg.media_duration(workdir / audio)
                duration = settings.lead_seconds + spoken + settings.tail_seconds
            else:
                duration = settings.silent_scene_seconds
            subs = None
            if settings.captions and words:
                subs = f"captions_{i:03d}.ass"
                write_ass(
                    group_lines(words),
                    workdir / subs,
                    settings.size,
                    settings.caption_font,
                    offset=settings.lead_seconds,
                )
            jobs.append((img, audio, subs, duration, MOTIONS[i % len(MOTIONS)], f"seg_{i:03d}.mp4"))

        # 3. Render each scene.
        done = 0

        def render(job):
            return render_segment(workdir, *job[:5], settings, job[5])

        with ThreadPoolExecutor(max_workers=max(1, settings.workers)) as pool:
            for _ in pool.map(render, jobs):
                done += 1
                progress(f"Rendered scene {done} of {n}", done / n)

        # 4. Join scenes, add music, finish.
        progress("Joining scenes", 1.0)
        (workdir / "scenes.txt").write_text(
            "".join(f"file '{j[5]}'\n" for j in jobs), encoding="utf-8"
        )
        ffmpeg.run(
            ["-f", "concat", "-safe", "0", "-i", "scenes.txt", "-c", "copy", "joined.mp4"],
            cwd=workdir,
        )
        final = workdir / "final.mp4"
        if settings.music:
            progress("Adding music", 1.0)
            total = ffmpeg.media_duration(workdir / "joined.mp4")
            fade_out = min(3.0, total / 3)
            ffmpeg.run(
                [
                    "-i", "joined.mp4",
                    "-stream_loop", "-1", "-i", str(Path(settings.music).resolve()),
                    "-filter_complex",
                    "[1:a]aresample=44100,aformat=sample_fmts=fltp:channel_layouts=stereo,"
                    f"volume={settings.music_volume},atrim=0:{total:.3f},"
                    f"afade=t=out:st={total - fade_out:.3f}:d={fade_out:.3f}[m];"
                    "[0:a][m]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[a]",
                    "-map", "0:v", "-map", "[a]",
                    "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
                    "-movflags", "+faststart",
                    "final.mp4",
                ],
                cwd=workdir,
            )
        else:
            ffmpeg.run(
                ["-i", "joined.mp4", "-c", "copy", "-movflags", "+faststart", "final.mp4"],
                cwd=workdir,
            )
        shutil.move(str(final), out_path)
        progress("Done", 1.0)
        return out_path
    finally:
        if not keep_workdir:
            shutil.rmtree(workdir, ignore_errors=True)
