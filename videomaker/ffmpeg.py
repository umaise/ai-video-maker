"""Find and run FFmpeg."""

from __future__ import annotations

import re
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path


class FFmpegError(RuntimeError):
    pass


@lru_cache(maxsize=1)
def ffmpeg_exe() -> str:
    """FFmpeg from VIDEOMAKER_FFMPEG, else on PATH, else the copy bundled
    with imageio-ffmpeg."""
    import os

    override = os.environ.get("VIDEOMAKER_FFMPEG")
    if override:
        return override
    found = shutil.which("ffmpeg")
    if found:
        return found
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception as exc:  # pragma: no cover - depends on the machine
        raise FFmpegError(
            "FFmpeg was not found. Install it (on Windows: winget install Gyan.FFmpeg) "
            "and open a new terminal."
        ) from exc


def run(args: list[str], cwd: Path | None = None) -> str:
    """Run ffmpeg with args; return its log, or raise with the last lines."""
    cmd = [ffmpeg_exe(), "-hide_banner", "-nostdin", "-y", *args]
    proc = subprocess.run(
        cmd,
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode != 0:
        tail = "\n".join(proc.stderr.strip().splitlines()[-15:])
        raise FFmpegError(f"FFmpeg failed (exit {proc.returncode}):\n{tail}")
    return proc.stderr


def run_piped(args: list[str], chunks, cwd: Path | None = None) -> None:
    """Run ffmpeg reading raw data (e.g. video frames) from chunks on stdin."""
    import tempfile

    cmd = [ffmpeg_exe(), "-hide_banner", "-nostdin", "-loglevel", "error", "-y", *args]
    # stderr goes to a file so a full pipe can never stall FFmpeg.
    with tempfile.TemporaryFile() as err:
        proc = subprocess.Popen(cmd, cwd=cwd, stdin=subprocess.PIPE, stderr=err)
        try:
            for chunk in chunks:
                proc.stdin.write(chunk)
            proc.stdin.close()
            code = proc.wait()
        except BaseException:
            proc.kill()
            proc.wait()
            raise
        if code != 0:
            err.seek(0)
            tail = err.read().decode("utf-8", "replace")[-1500:]
            raise FFmpegError(f"FFmpeg failed (exit {code}):\n{tail}")


_DURATION = re.compile(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)")


def media_duration(path: Path) -> float:
    """Length of an audio or video file in seconds."""
    proc = subprocess.run(
        [ffmpeg_exe(), "-hide_banner", "-nostdin", "-i", str(path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    m = _DURATION.search(proc.stderr)
    if not m:
        raise FFmpegError(f"Could not read the length of {path}")
    h, mnt, sec = m.groups()
    return int(h) * 3600 + int(mnt) * 60 + float(sec)
