"""Make a full video from images and a script."""

from __future__ import annotations

import shutil
import tempfile
import threading
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path
from typing import Callable

from . import ffmpeg
from .captions import group_lines, restore_punctuation, write_ass
from .scenes import MOTIONS, prepare_image, render_segment
from .script import Scene, build_scenes
from .settings import VideoSettings
from .animate import action_prompt
from .depth import DEPTH_MOTIONS, depth_frames, heuristic_depth
from .voice import CachedVoice, EdgeVoice, VoiceEngine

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
    depth_estimator=None,
    cache_dir: Path | None = None,
) -> Path:
    """Render images + script to an MP4 at out_path and return the path.

    Pass scenes to use an already edited image/text pairing instead of
    splitting the script automatically. Each scene's effect decides how its
    picture moves: "pan_zoom" is free and fast; "depth_3d" uses
    depth_estimator (or loads the free depth model); "ai_video" needs an
    animator and falls back to the 3D effect if it fails or none is given.

    With cache_dir, narration and finished scenes are kept there, so running
    the same video again (after a crash, or with one scene changed) reuses
    everything that hasn't changed.
    """
    settings = settings or VideoSettings()
    voice = voice or EdgeVoice(settings.voice, settings.voice_rate, settings.voice_pitch)
    seg_cache = None
    if cache_dir is not None:
        cache_dir = Path(cache_dir)
        if getattr(voice, "cache_key", None):
            voice = CachedVoice(voice, cache_dir / "voice")
        seg_cache = cache_dir / "scenes"
        seg_cache.mkdir(parents=True, exist_ok=True)
        _remove_old(seg_cache, days=14)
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

        # 2. Images, timing, captions and motion.
        depth_estimator_holder = [depth_estimator]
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
            crossfade = settings.transition == "crossfade" and n > 1
            key = None
            if seg_cache is not None:
                key = _scene_key(
                    sc, settings, i, n, crossfade,
                    workdir / audio if audio else None,
                    workdir / subs if subs else None,
                )
                cached = seg_cache / f"{key}.mp4"
                if cached.exists() and cached.stat().st_size > 0:
                    shutil.copy(cached, workdir / f"seg_{i:03d}.mp4")
                    cached.touch()  # keep it from being cleaned up
                    jobs.append((img, audio, subs, duration, MOTIONS[i % len(MOTIONS)],
                                 f"seg_{i:03d}.mp4", None, True, None, key, True))
                    continue
            clip, clip_loop, depth = None, True, None
            effect = sc.effect
            if effect == "ai_video":
                if animator is None:
                    effect = "depth_3d"
                else:
                    progress(f"Animating image {i + 1} of {n} with AI", i / n)
                    try:
                        # Send the prepared picture: already cropped to the video's shape.
                        src = animator.animate(workdir / img, action_prompt(sc.motion_prompt, sc.text))
                        clip = f"clip_{i:03d}.mp4"
                        shutil.copy(src, workdir / clip)
                    except Exception as exc:
                        progress(f"AI video failed for scene {i + 1}, so it uses the free 3D effect instead. {exc}", i / n)
                        effect = "depth_3d"
            if effect != sc.effect:
                key = None  # a fallback; don't keep it in place of the real thing
            if effect == "depth_3d":
                progress(f"Reading depth in image {i + 1} of {n}", i / n)
                depth = _depth_for(workdir / img, settings, depth_estimator_holder, progress)
                clip, clip_loop = f"clip_{i:03d}.mp4", False
            jobs.append((img, audio, subs, duration, MOTIONS[i % len(MOTIONS)],
                         f"seg_{i:03d}.mp4", clip, clip_loop, depth, key, False))

        # 3. Render each scene.
        crossfade = settings.transition == "crossfade" and n > 1
        def render(i, job, counting):
            frames_in = None
            if job[8] is not None:  # the 3D effect, made frame by frame
                frames = max(int(round(job[3] * settings.fps)), 1)
                frames_in = counting(i, depth_frames(
                    workdir / job[0], job[8], settings.size, frames,
                    DEPTH_MOTIONS[i % len(DEPTH_MOTIONS)], settings.depth_strength,
                ))
            # With crossfades the blend happens when joining, so only the very
            # first and last scenes fade from and to black.
            return render_segment(
                workdir, *job[:5], settings, job[5],
                fade_in=not crossfade or i == 0,
                fade_out=not crossfade or i == n - 1,
                clip=None if frames_in is not None else job[6],
                clip_loop=job[7],
                frames_in=frames_in,
                intermediate=crossfade,
            )

        # Workers can't update the page themselves, so they count frames and
        # this thread reports progress about once a second.
        frame_counts = [max(int(round(j[3] * settings.fps)), 1) for j in jobs]
        total_frames = sum(frame_counts)
        counted = [0] * n
        lock = threading.Lock()

        def counting(i, frames_iter):
            for chunk in frames_iter:
                with lock:
                    counted[i] += 1
                yield chunk

        def run(i):
            job = jobs[i]
            if job[10]:  # reused from an earlier run
                dur = max(int(round(job[3] * settings.fps)), 1) / settings.fps
            else:
                path, dur = render(i, job, counting)
                if job[9] and seg_cache is not None:
                    tmp = seg_cache / f"{job[9]}.part"
                    shutil.copy(path, tmp)
                    tmp.replace(seg_cache / f"{job[9]}.mp4")
            with lock:
                counted[i] = frame_counts[i]
            return dur

        start = time.monotonic()
        durations = [0.0] * n
        with ThreadPoolExecutor(max_workers=max(1, settings.workers)) as pool:
            futures = {pool.submit(run, i): i for i in range(n)}
            pending = set(futures)
            while pending:
                finished, pending = wait(pending, timeout=1.0, return_when=FIRST_COMPLETED)
                for f in finished:
                    durations[futures[f]] = f.result()  # re-raises a scene's error
                with lock:
                    frac = sum(counted) / total_frames
                    scenes_done = n - len(pending)
                elapsed = time.monotonic() - start
                eta = ""
                if frac > 0.03 and elapsed > 5:
                    left = elapsed * (1 - frac) / frac
                    eta = f", about {_mins(left)} left for this step"
                progress(f"Rendering scenes: {scenes_done} of {n} done{eta}", frac)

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
    # The graph goes inline: -filter_complex_script was removed in FFmpeg 8
    # and its replacement doesn't exist before FFmpeg 7. Even 300 scenes stay
    # well inside Windows' command-line limit.
    args = []
    for nm in names:
        args += ["-i", nm]
    args += [
        "-filter_complex", ";".join(graph),
        "-map", "[v]", "-map", "[a]",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
        "-r", str(settings.fps), "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-ar", "44100",
        "joined.mp4",
    ]
    ffmpeg.run(args, cwd=workdir)


def _depth_for(image: Path, settings: VideoSettings, holder: list, progress: Progress):
    """Depth map for an image; loads the model on first use."""
    from PIL import Image

    if holder[0] is None:
        try:
            from .depth import DepthEstimator

            progress("Loading the free 3D model", 0.0)
            holder[0] = DepthEstimator(progress=progress)
        except Exception as exc:
            progress(f"3D model could not load, using a simpler depth guess: {exc}", 0.0)
            holder[0] = False
    with Image.open(image) as im:
        small = im.convert("RGB").resize((settings.size[0] // 2, settings.size[1] // 2))
    if holder[0]:
        return holder[0].estimate(small)
    return heuristic_depth(small.size)


def _mins(seconds: float) -> str:
    m = int(seconds // 60)
    return f"{m} min" if m >= 1 else "under a minute"


def _file_hash(path: Path) -> str:
    import hashlib

    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _scene_key(sc: Scene, settings: VideoSettings, i: int, n: int, crossfade: bool,
               audio: Path | None, subs: Path | None) -> str:
    """Everything that changes how a scene looks or sounds."""
    import hashlib
    import json
    from dataclasses import asdict

    from .depth import MODEL_PATH

    s = asdict(settings)
    for k in ("music", "music_volume", "workers", "voice", "voice_rate", "voice_pitch"):
        s.pop(k, None)
    parts = {
        "v": 1,
        "image": _file_hash(Path(sc.image)),
        "effect": sc.effect,
        "prompt": sc.motion_prompt if sc.effect == "ai_video" else "",
        "audio": _file_hash(audio) if audio else None,
        "subs": _file_hash(subs) if subs else None,
        "settings": s,
        "motion": i % 4,
        "fade_in": not crossfade or i == 0,
        "fade_out": not crossfade or i == n - 1,
        "crossfade": crossfade,
        "depth_model": MODEL_PATH.exists() if sc.effect != "pan_zoom" else None,
    }
    return hashlib.sha256(json.dumps(parts, sort_keys=True, default=str).encode()).hexdigest()[:24]


def _remove_old(folder: Path, days: int) -> None:
    cutoff = time.time() - days * 86400
    for f in folder.glob("*"):
        try:
            if f.stat().st_mtime < cutoff:
                f.unlink()
        except OSError:
            pass
