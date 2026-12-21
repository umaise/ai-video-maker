"""AI Video Maker: turn images and a script into a narrated video."""

from .settings import VideoSettings, VOICES
from .render import make_video

__all__ = ["VideoSettings", "VOICES", "make_video"]
