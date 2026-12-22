"""Free AI motion: a 3D "living photo" effect from a depth map.

A small AI model (Depth Anything V2 Small, Apache-2.0) estimates how far
away each part of the picture is. The camera then drifts slowly, and near
things move more than far things, so the still image looks three-dimensional.
It runs on the computer's own CPU: no token, no cost. The model (about
100 MB) is downloaded once on first use.
"""

from __future__ import annotations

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


MODEL_BYTES = 99_060_839  # size of the published model file


def download_model(path: Path = MODEL_PATH, url: str = MODEL_URL, progress=None) -> Path:
    """Download the model once. A stalled download gives up after 30 seconds
    without data, and a broken one is deleted so the next try starts clean."""
    if path.exists() and path.stat().st_size >= (MODEL_BYTES * 0.9 if url == MODEL_URL else 1):
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".part")
    try:
        with urllib.request.urlopen(url, timeout=30) as r, open(tmp, "wb") as f:
            total = int(r.headers.get("Content-Length") or MODEL_BYTES)
            got, last = 0, -1
            while chunk := r.read(1 << 20):
                f.write(chunk)
                got += len(chunk)
                pct = int(100 * got / total)
                if progress and pct != last:
                    last = pct
                    progress(
                        f"Downloading the free 3D model (one time only): "
                        f"{got // 1_000_000} of {total // 1_000_000} MB",
                        got / total,
                    )
        if got < total * 0.9:
            raise IOError(f"download stopped early ({got} of {total} bytes)")
        tmp.replace(path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return path


class DepthEstimator:
    """Runs the depth model with ONNX Runtime. Loaded once, reused."""

    _lock = threading.Lock()

    def __init__(self, model_path: Path | None = None, progress=None):
        import onnxruntime as ort

        path = model_path or download_model(progress=progress)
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


def depth_frames(
    image_path: Path,
    depth: np.ndarray,
    size: tuple[int, int],
    frames: int,
    motion: str = "push_in",
    strength: float = 0.02,
):
    """Yield raw BGR frames of the image with depth-based camera motion."""
    import cv2

    w, h = size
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

    # Everything that doesn't change between frames is worked out once, so
    # each frame costs only a few fast OpenCV operations.
    xs, ys = np.meshgrid(np.arange(w, dtype=np.float32), np.arange(h, dtype=np.float32))
    cx, cy = (w - 1) / 2, (h - 1) / 2
    x0, y0 = xs - cx, ys - cy  # position relative to the centre
    x0d, y0d = x0 * d, y0 * d  # used by the push-in, where near things grow more
    amp = strength * max(w, h)
    base_zoom = 1.0 + 2.2 * strength  # enough margin for the largest shift
    map_x = np.empty_like(xs)
    map_y = np.empty_like(ys)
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
        # Source position = centre + offset / (zoom * (1 + push * depth))
        # - depth * shift. For small push, 1 / (1 + push*d) ~ 1 - push*d.
        inv = 1.0 / zoom
        cv2.addWeighted(x0, inv, x0d, -push * inv, cx, dst=map_x)
        cv2.addWeighted(y0, inv, y0d, -push * inv, cy, dst=map_y)
        if dx:
            cv2.scaleAdd(d, -dx, map_x, dst=map_x)
        if dy:
            cv2.scaleAdd(d, -dy, map_y, dst=map_y)
        frame = cv2.remap(img, map_x, map_y, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
        yield frame.tobytes()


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
    """Render a stand-alone clip of the 3D effect (used for previews and tests)."""
    w, h = size
    frames = max(int(round(duration * fps)), 1)
    ffmpeg.run_piped(
        [
            "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{w}x{h}", "-r", str(fps), "-i", "-",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
            str(out_path),
        ],
        depth_frames(image_path, depth, size, frames, motion, strength),
    )
    return out_path
