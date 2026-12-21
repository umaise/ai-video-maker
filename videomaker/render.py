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
from .animate import default_prompt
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
    animator=None,
) -> Path:
    """Render images + script to an MP4 at out_path and return the path.

    Pass scenes to use an already edited image/text pairing instead of
    splitting the script automatically. Scenes marked animate=True are
    turned into AI clips when an animator is given; otherwise, or if the AI
    service fails, they get the free pan and zoom.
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
                    animated=settings.animated_captions,
                )
            clip = None
            if sc.animate and animator is not None:
                progress(f"Animating image {i + 1} of {n} with AI", i / n)
                try:
                    src = animator.animate(sc.image, sc.motion_prompt or default_prompt(sc.text))
                    clip = f"clip_{i:03d}.mp4"
                    shutil.copy(src, workdir / clip)
                except Exception as exc:
                    progress(f"AI animation failed for scene {i + 1}, using pan and zoom: {exc}", i / n)
            jobs.append((img, audio, subs, duration, MOTIONS[i % len(MOTIONS)], f"seg_{i:03d}.mp4", clip))

        # 3. Render each scene.
        crossfade = settings.transition == "crossfade" and n > 1
        done = 0

        def render(item):
            i, job = item
            # With crossfades the blend happens when joining, so only the very
            # first and last scenes fade from and to black.
            return render_segment(
                workdir, *job[:5], settings, job[5],
                fade_in=not crossfade or i == 0,
                fade_out=not crossfade or i == n - 1,
                clip=job[6],
            )

        durations = []
        with ThreadPoolExecutor(max_workers=max(1, settings.workers)) as pool:
            for _, dur in pool.map(render, enumerate(jobs)):
                durations.append(dur)
                done += 1
                progress(f"Rendered scene {done} of {n}", done / n)

        # 4. Join scenes, add music, finish.
        progress("Joining scenes", 1.0)
        names = [j[5] for j in jobs]
        if crossfade:
            _join_crossfade(workdir, names, durations, settings)
        else:
            (workdir / "scenes.txt").write_text(
                "".join(f"file '{nm}'\n" for nm in names), encoding="utf-8"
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


def _join_crossfade(
    workdir: Path, names: list[str], durations: list[float], settings: VideoSettings
) -> None:
    """Blend each scene into the next, picture and sound."""
    t = min([settings.fade_seconds] + [d / 3 for d in durations])
    graph = []
    v, a = "[0:v]", "[0:a]"
    elapsed = durations[0]
    for i in range(1, len(names)):
        offset = elapsed - t
        last = i == len(names) - 1
        vo, ao = ("[v]", "[a]") if last else (f"[v{i}]", f"[a{i}]")
        graph.append(f"{v}[{i}:v]xfade=transition=fade:duration={t:.3f}:offset={offset:.3f}{vo}")
        graph.append(f"{a}[{i}:a]acrossfade=d={t:.3f}{ao}")
        v, a = vo, ao
        elapsed = elapsed + durations[i] - t
    (workdir / "join.txt").write_text(";\n".join(graph), encoding="utf-8")
    args = []
    for nm in names:
        args += ["-i", nm]
    args += [
        "-filter_complex_script", "join.txt",
        "-map", "[v]", "-map", "[a]",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
        "-r", str(settings.fps), "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-ar", "44100",
        "joined.mp4",
    ]
    ffmpeg.run(args, cwd=workdir)
