"""Settings for one video render."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

# Narrator voices from Microsoft Edge TTS that suit storytelling.
# The key is what the UI shows; the value is the edge-tts voice name.
VOICES: dict[str, str] = {
    "Andrew (US, warm male)": "en-US-AndrewNeural",
    "Brian (US, calm male)": "en-US-BrianNeural",
    "Christopher (US, deep male)": "en-US-ChristopherNeural",
    "Ryan (UK, male)": "en-GB-RyanNeural",
    "Emma (US, warm female)": "en-US-EmmaNeural",
    "Ava (US, expressive female)": "en-US-AvaNeural",
    "Sonia (UK, female)": "en-GB-SoniaNeural",
}

DEFAULT_VOICE = "en-US-AndrewNeural"

FORMATS: dict[str, tuple[int, int]] = {
    "landscape": (1920, 1080),  # normal YouTube video, 16:9
    "shorts": (1080, 1920),  # YouTube Shorts, 9:16
}


@dataclass
class VideoSettings:
    format: str = "landscape"
    # "1080p" is Full HD; "720p" renders about twice as fast and still looks
    # good on YouTube.
    quality: str = "1080p"
    fps: int = 30
    voice: str = DEFAULT_VOICE
    # Storytelling reads a little slower than the default speaking rate.
    voice_rate: str = "-8%"
    voice_pitch: str = "+0Hz"
    captions: bool = True
    caption_font: str = "Arial"
    music: Path | None = None
    music_volume: float = 0.12  # 0 to 1, relative to the narration
    # "fill" crops each image to fill the frame; "fit" shows the whole
    # image over a blurred copy of itself.
    image_mode: str = "fill"
    zoom: float = 0.08  # how far the slow zoom moves over one scene
    animated_captions: bool = True  # words light up as they are spoken
    # "crossfade" blends each image into the next; "fade_black" dips to black.
    transition: str = "crossfade"
    fade_seconds: float = 0.6
    vignette: bool = True  # darker edges for a cinematic look
    lead_seconds: float = 0.4  # silence before each scene's narration
    tail_seconds: float = 0.7  # silence after each scene's narration
    silent_scene_seconds: float = 3.0  # length of a scene with no text
    depth_strength: float = 0.02  # how strong the free 3D effect is
    ai_model: str = "wan-video/wan-2.2-i2v-fast"
    # Scenes rendered at the same time: about half the computer's cores.
    workers: int = field(default_factory=lambda: max(2, (os.cpu_count() or 4) // 2))

    @property
    def size(self) -> tuple[int, int]:
        try:
            w, h = FORMATS[self.format]
        except KeyError:
            raise ValueError(
                f"Unknown format {self.format!r}; use one of {list(FORMATS)}"
            ) from None
        if self.quality == "720p":
            return w * 2 // 3, h * 2 // 3
        return w, h


EFFECTS: dict[str, str] = {
    "pan_zoom": "Pan and zoom (free, fast)",
    "depth_3d": "3D living photo (free AI, slower)",
    "ai_video": "AI video clip (Replicate, about $0.05)",
}
