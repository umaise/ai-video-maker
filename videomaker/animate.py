"""AI animation: turn a still image into a short moving clip.

Uses an image-to-video model on Replicate (paid per clip, needs an API
token). Clips are cached, so making the same video again does not pay twice.
Without a token the app uses the free built-in pan and zoom instead.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

DEFAULT_MODEL = "wan-video/wan-2.2-i2v-fast"  # about $0.05 per clip, 480p, ~5 s
CACHE = Path(__file__).resolve().parent.parent / "cache" / "ai_clips"


STYLE = "Cinematic storybook scene, natural fluid movement, steady camera."


def default_prompt(scene_text: str) -> str:
    """An action prompt built from the scene's narration."""
    first = scene_text.strip().split(". ")[0][:200]
    return f"The characters act out this moment: {first}. {STYLE}"


def action_prompt(action: str, scene_text: str) -> str:
    """The prompt sent to the video model: the user's action, or the narration."""
    action = action.strip()
    return f"{action.rstrip('.')}. {STYLE}" if action else default_prompt(scene_text)


def get_token() -> str | None:
    try:
        from dotenv import load_dotenv

        load_dotenv(Path(__file__).resolve().parent.parent / ".env")
    except ImportError:
        pass
    return os.environ.get("REPLICATE_API_TOKEN") or None


class ReplicateAnimator:
    def __init__(self, token: str, model: str = DEFAULT_MODEL, cache: Path = CACHE, client=None):
        self.model = model
        self.cache = cache
        if client is None:
            import replicate

            client = replicate.Client(api_token=token)
        self.client = client

    def _key(self, image: Path, prompt: str) -> str:
        h = hashlib.sha256()
        h.update(self.model.encode())
        h.update(prompt.encode())
        h.update(Path(image).read_bytes())
        return h.hexdigest()[:20]

    def animate(self, image: Path, prompt: str) -> Path:
        """Return the path of an MP4 clip of the image in motion."""
        self.cache.mkdir(parents=True, exist_ok=True)
        out = self.cache / f"{self._key(image, prompt)}.mp4"
        if out.exists() and out.stat().st_size > 0:
            return out
        with open(image, "rb") as f:
            result = self.client.run(self.model, input={"image": f, "prompt": prompt})
        if isinstance(result, list):
            result = result[0]
        data = result.read() if hasattr(result, "read") else _download(str(result))
        tmp = out.with_suffix(".part")
        tmp.write_bytes(data)
        tmp.replace(out)
        return out


def _download(url: str) -> bytes:
    import urllib.request

    with urllib.request.urlopen(url, timeout=120) as r:
        return r.read()
