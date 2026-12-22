"""Free AI motion: a 3D "living photo" effect from a depth map.

A small AI model (Depth Anything V2 Small, Apache-2.0) estimates how far
away each part of the picture is. The camera then drifts slowly, and near
things move more than far things, so the still image looks three-dimensional.
It runs on the computer's own CPU: no token, no cost. The model (about
100 MB) is downloaded once on first use.
"""

from __future__ import annotations

import subprocess
import threading
import urllib.request
from pathlib import Path

import numpy as np
from PIL import Image

from . import ffmpeg

MODEL_URL = (
    "https://huggingface.co/onnx-community/depth-anything-v2-small/resolve/main/onnx/model.onnx"
)
MODEL_PATH = Path(__file__).resolve().parent.parent / "cache" / "models" / "depth_anything_v2_small.onnx"
INPUT_SIZE = 518  # the model's native resolution (a multiple of 14)
_MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
_STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)

DEPTH_MOTIONS = ("push_in", "drift_right", "rise", "drift_left")


def download_model(path: Path = MODEL_PATH, url: str = MODEL_URL) -> Path:
    if path.exists() and path.stat().st_size > 1_000_000:
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".part")
    with urllib.request.urlopen(url, timeout=60) as r, open(tmp, "wb") as f:
        while chunk := r.read(1 << 20):
            f.write(chunk)
    tmp.replace(path)
    return path


class DepthEstimator:
    """Runs the depth model with ONNX Runtime. Loaded once, reused."""

    _lock = threading.Lock()

    def __init__(self, model_path: Path | None = None):
        import onnxruntime as ort

        path = model_path or download_model()
        opts = ort.SessionOptions()
        opts.log_severity_level = 3
        self.session = ort.InferenceSession(str(path), opts, providers=["CPUExecutionProvider"])
        self.input_name = self.session.get_inputs()[0].name

    def estimate(self, image: Image.Image) -> np.ndarray:
        """Depth map in 0..1 at the image's size; 1 = nearest."""
        rgb = image.convert("RGB")
        x = np.asarray(rgb.resize((INPUT_SIZE, INPUT_SIZE), Image.Resampling.BICUBIC), dtype=np.float32)
        x = ((x / 255.0 - _MEAN) / _STD).transpose(2, 0, 1)[None]
        with self._lock:
            out = self.session.run(None, {self.input_name: x.astype(np.float32)})[0]
        d = np.squeeze(out).astype(np.float32)
        d = _normalize(d)
        return np.asarray(
            Image.fromarray(d).resize(rgb.size, Image.Resampling.BILINEAR), dtype=np.float32
        )


def heuristic_depth(size: tuple[int, int]) -> np.ndarray:
    """A rough depth guess (lower and central = nearer) if the model can't load."""
    w, h = size
    y = np.linspace(0, 1, h, dtype=np.float32)[:, None]
    x = np.linspace(-1, 1, w, dtype=np.float32)[None, :]
    return _normalize(0.75 * y + 0.25 * (1 - x**2))


def _normalize(d: np.ndarray) -> np.ndarray:
    lo, hi = np.percentile(d, 2), np.percentile(d, 98)
    return np.clip((d - lo) / max(hi - lo, 1e-6), 0, 1).astype(np.float32)


def render_depth_clip(
    image_path: Path,
    depth: np.ndarray,
    out_path: Path,
    size: tuple[int, int],
    duration: float,
    fps: int,
    motion: str = "push_in",
    strength: float = 0.02,
) -> Path:
    """Render a clip of the image with depth-based camera motion."""
    import cv2

    w, h = size
    frames = max(int(round(duration * fps)), 1)
    # Work slightly larger than the output so edges never show.
    with Image.open(image_path) as im:
        img = np.asarray(im.convert("RGB").resize((w, h), Image.Resampling.LANCZOS))
    img = img[:, :, ::-1].copy()  # RGB -> BGR for OpenCV and FFmpeg
    d = cv2.resize(depth, (w, h), interpolation=cv2.INTER_LINEAR)
    # Grow near objects a little, then soften, so their edges carry the
    # background along smoothly instead of smearing or tearing.
    grow = max(3, int(strength * max(w, h) * 0.6)) | 1
    d = cv2.dilate(d, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (grow, grow)))
    d = cv2.GaussianBlur(d, (0, 0), sigmaX=max(w, h) / 120)
    d = d - d.mean()  # the middle distance stays put; near and far move opposite ways

    xs, ys = np.meshgrid(np.arange(w, dtype=np.float32), np.arange(h, dtype=np.float32))
    cx, cy = (w - 1) / 2, (h - 1) / 2
    amp = strength * max(w, h)
    base_zoom = 1.0 + 2.2 * strength  # enough margin for the largest shift

    proc = subprocess.Popen(
        [
            ffmpeg.ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-y",
            "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{w}x{h}", "-r", str(fps), "-i", "-",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
            str(out_path),
        ],
        stdin=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        for i in range(frames):
            p = i / max(frames - 1, 1)
            e = 0.5 - 0.5 * np.cos(np.pi * p)  # ease in and out
            s = 2 * e - 1  # -1 .. 1
            zoom, dx, dy, push = base_zoom, 0.0, 0.0, 0.0
            if motion == "push_in":
                zoom = base_zoom + 0.6 * strength * e
                push = 0.9 * strength * e
            elif motion == "drift_right":
                dx = amp * s
            elif motion == "drift_left":
                dx = -amp * s
            else:  # rise
                dy = -0.7 * amp * s
            # Near pixels (d > 0) shift and grow more than far ones.
            local_zoom = np.float32(zoom) * (1 + np.float32(push) * d)
            map_x = (cx + (xs - cx) / local_zoom - d * np.float32(dx)).astype(np.float32, copy=False)
            map_y = (cy + (ys - cy) / local_zoom - d * np.float32(dy)).astype(np.float32, copy=False)
            frame = cv2.remap(img, map_x, map_y, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
            proc.stdin.write(frame.tobytes())
        proc.stdin.close()
        err = proc.stderr.read().decode("utf-8", "replace")
        if proc.wait() != 0:
            raise ffmpeg.FFmpegError(f"3D clip failed: {err[-800:]}")
    except BaseException:
        proc.kill()
        raise
    return out_path
