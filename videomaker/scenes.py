"""Prepare images and render one scene to a video segment."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageFilter, ImageOps

from . import ffmpeg
from .settings import VideoSettings

# Images are prepared at twice the output size so the slow zoom stays sharp
# and smooth.
OVERSCALE = 1.5

MOTIONS = ("zoom_in", "pan_right", "zoom_out", "pan_left")


def prepare_image(src: Path, dst: Path, size: tuple[int, int], mode: str = "fill") -> None:
    w, h = int(size[0] * OVERSCALE), int(size[1] * OVERSCALE)
    with Image.open(src) as im:
        im = ImageOps.exif_transpose(im).convert("RGB")
        if mode == "fit":
            # Blur at quarter size: same look, much faster.
            bg = ImageOps.fit(im, (w // 4, h // 4), Image.Resampling.BILINEAR)
            bg = bg.filter(ImageFilter.GaussianBlur(12)).resize((w, h), Image.Resampling.BILINEAR)
            fg = ImageOps.contain(im, (w, h), Image.Resampling.LANCZOS)
            bg.paste(fg, ((w - fg.width) // 2, (h - fg.height) // 2))
            out = bg
        else:
            out = ImageOps.fit(im, (w, h), Image.Resampling.LANCZOS)
        out.save(dst, "JPEG", quality=92)


def _zoompan(motion: str, frames: int, zoom: float, size: tuple[int, int], fps: int) -> str:
    n = max(frames - 1, 1)
    p = f"(on/{n})"
    # Ease in and out so the motion starts and stops gently.
    ease = f"(0.5-0.5*cos(PI*{p}))"
    cx = "iw/2-(iw/zoom/2)"
    cy = "ih/2-(ih/zoom/2)"
    if motion == "zoom_in":
        z, x, y = f"1+{zoom}*{ease}", cx, cy
    elif motion == "zoom_out":
        z, x, y = f"1+{zoom}-{zoom}*{ease}", cx, cy
    elif motion == "pan_right":
        z, x, y = f"{1 + zoom}", f"(iw-iw/zoom)*{ease}", cy
    else:  # pan_left
        z, x, y = f"{1 + zoom}", f"(iw-iw/zoom)*(1-{ease})", cy
    w, h = size
    return f"zoompan=z='{z}':x='{x}':y='{y}':d={frames}:s={w}x{h}:fps={fps}"


def render_segment(
    workdir: Path,
    image: str,
    narration: str | None,
    captions: str | None,
    duration: float,
    motion: str,
    settings: VideoSettings,
    out_name: str,
    fade_in: bool = True,
    fade_out: bool = True,
    clip: str | None = None,
    clip_loop: bool = True,
    frames_in=None,
    intermediate: bool = False,
) -> tuple[Path, float]:
    """Render one scene. File names are relative to workdir.

    frames_in: raw BGR frames at the output size (the 3D effect), piped
    straight in so the picture is encoded only once.
    intermediate: the segment will be re-encoded when joined, so encode it
    quickly at high quality instead of small.
    Returns the segment path and its exact length (whole frames).
    Running FFmpeg inside workdir with relative names avoids Windows path
    escaping problems in the subtitles filter.
    """
    fps = settings.fps
    frames = max(int(round(duration * fps)), 1)
    duration = frames / fps
    fade = min(settings.fade_seconds, duration / 4)
    w, h = settings.size
    if frames_in is not None:
        vf = [f"setpts=N/({fps}*TB)"]
    elif clip and not clip_loop:
        # A clip made to the scene's exact length (the 3D effect).
        vf = [
            f"fps={fps}",
            f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},setsar=1",
            f"tpad=stop_mode=clone:stop_duration={duration:.3f},trim=duration={duration:.3f}",
        ]
    elif clip:
        # An AI clip is shorter than the narration: play it forwards then
        # backwards on a loop, which keeps the motion smooth.
        vf = [
            f"split[f][r];[r]reverse[rv];[f][rv]concat=n=2:v=1:a=0,loop=loop=-1:size=32767:start=0",
            f"setpts=N/({fps}*TB),fps={fps}",
            f"scale={w}:{h}:force_original_aspect_ratio=increase:flags=lanczos,crop={w}:{h},setsar=1",
            f"trim=duration={duration:.3f}",
        ]
    else:
        vf = [_zoompan(motion, frames, settings.zoom, settings.size, fps)]
    if settings.vignette:
        vf.append("vignette=angle=PI/5")
    if fade_in:
        vf.append(f"fade=t=in:st=0:d={fade:.3f}")
    if fade_out:
        vf.append(f"fade=t=out:st={duration - fade:.3f}:d={fade:.3f}")
    if captions:
        vf.append(f"subtitles={captions}")
    vf.append("format=yuv420p")

    if frames_in is not None:
        args = ["-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{w}x{h}", "-r", str(fps), "-i", "-"]
    elif clip:
        args = ["-an", "-i", clip]
    else:
        args = ["-i", image]
    if narration:
        args += ["-i", narration]
        delay = int(round(settings.lead_seconds * 1000))
        af = (
            "aresample=44100,aformat=sample_fmts=fltp:channel_layouts=stereo,"
            f"adelay={delay}|{delay},apad,atrim=0:{duration:.3f}"
        )
    else:
        args += ["-f", "lavfi", "-t", f"{duration:.3f}", "-i", "anullsrc=r=44100:cl=stereo"]
        af = f"aformat=sample_fmts=fltp:channel_layouts=stereo,apad,atrim=0:{duration:.3f}"
    args += [
        "-filter_complex",
        f"[0:v]{','.join(vf)}[v];[1:a]{af}[a]",
        "-map", "[v]",
        "-map", "[a]",
        "-c:v", "libx264",
        "-preset", "ultrafast" if intermediate else "veryfast",
        "-crf", "16" if intermediate else "20",
        "-r", str(fps),
        "-c:a", "aac",
        "-b:a", "192k",
        "-ar", "44100",
        "-t", f"{duration:.3f}",
        out_name,
    ]
    if frames_in is not None:
        ffmpeg.run_piped(args, frames_in, cwd=workdir)
    else:
        ffmpeg.run(args, cwd=workdir)
    return workdir / out_name, duration
