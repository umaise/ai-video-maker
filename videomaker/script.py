"""Split a script into scenes and pair them with images."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

_SENTENCE_END = re.compile(r"(?<=[.!?])[\"')\]]*\s+(?=[A-Z0-9\"'(\[])")


@dataclass
class Scene:
    image: Path
    text: str  # may be empty: the image is shown without narration
    # How the picture moves: "pan_zoom" (free), "depth_3d" (free AI 3D
    # effect on this computer) or "ai_video" (paid AI clip, needs a token).
    effect: str = "pan_zoom"
    motion_prompt: str = ""  # for ai_video: what should move; empty = from the text


def split_paragraphs(script: str) -> list[str]:
    """Paragraphs are separated by one or more blank lines."""
    parts = re.split(r"\n\s*\n", script.replace("\r\n", "\n").strip())
    return [" ".join(p.split()) for p in parts if p.strip()]


def split_sentences(paragraph: str) -> list[str]:
    return [s.strip() for s in _SENTENCE_END.split(paragraph) if s.strip()]


def _distribute(units: list[str], n: int) -> list[list[str]]:
    """Split units into n contiguous, non-empty groups of similar text length.

    With fewer units than groups, the extra groups are empty.
    """
    if n <= 0:
        return []
    if len(units) <= n:
        return [[u] for u in units] + [[] for _ in range(n - len(units))]
    cum = [0]
    for u in units:
        cum.append(cum[-1] + len(u))
    total = cum[-1]
    cuts = [0]
    for k in range(1, n):
        lo = cuts[-1] + 1  # each group gets at least one unit
        hi = len(units) - (n - k)  # leave one unit for every later group
        target = total * k / n
        best = min(range(lo, hi + 1), key=lambda i: abs(cum[i] - target))
        cuts.append(best)
    cuts.append(len(units))
    return [units[a:b] for a, b in zip(cuts, cuts[1:])]


def build_scenes(script: str, images: list[Path], effect: str = "pan_zoom") -> list[Scene]:
    """Pair the script with the images, in order.

    Each paragraph becomes one scene when the counts match. With more
    paragraphs than images, neighbouring paragraphs share an image. With
    more images than paragraphs, paragraphs are split into sentences so
    every image gets narration where possible.
    """
    if not images:
        raise ValueError("At least one image is needed.")
    units = split_paragraphs(script)
    if len(units) < len(images):
        sentences = [s for p in units for s in split_sentences(p)]
        if len(sentences) > len(units):
            units = sentences
    groups = _distribute(units, len(images))
    return [Scene(image=img, text=" ".join(g), effect=effect) for img, g in zip(images, groups)]
