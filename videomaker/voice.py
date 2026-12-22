"""AI narration: turn text into speech with word timings."""

from __future__ import annotations

import asyncio
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol


@dataclass
class Word:
    text: str
    start: float  # seconds from the start of the clip
    end: float


class VoiceEngine(Protocol):
    def synthesize(self, text: str, out_path: Path) -> list[Word]:
        """Write speech for text to out_path (MP3) and return word timings."""
        ...


class EdgeVoice:
    """Microsoft Edge neural voices through edge-tts. Free, needs internet."""

    def __init__(self, voice: str, rate: str = "+0%", pitch: str = "+0Hz"):
        self.voice = voice
        self.rate = rate
        self.pitch = pitch
        self.cache_key = f"edge|{voice}|{rate}|{pitch}"

    async def _synthesize(self, text: str, out_path: Path) -> list[Word]:
        import edge_tts

        comm = edge_tts.Communicate(
            text,
            self.voice,
            rate=self.rate,
            pitch=self.pitch,
            boundary="WordBoundary",
        )
        words: list[Word] = []
        with open(out_path, "wb") as f:
            async for chunk in comm.stream():
                if chunk["type"] == "audio":
                    f.write(chunk["data"])
                elif chunk["type"] == "WordBoundary":
                    start = chunk["offset"] / 1e7  # 100-nanosecond units
                    words.append(Word(chunk["text"], start, start + chunk["duration"] / 1e7))
        if not words:
            raise RuntimeError("The voice service returned no speech.")
        return words

    def synthesize(self, text: str, out_path: Path) -> list[Word]:
        if sys.platform == "win32":
            # The default Windows event loop prints a harmless
            # "WinError 10054 ... forcibly closed" message after each request.
            loop = asyncio.SelectorEventLoop()
            try:
                return loop.run_until_complete(self._synthesize(text, out_path))
            finally:
                loop.close()
        return asyncio.run(self._synthesize(text, out_path))


def estimate_word_timings(text: str, duration: float) -> list[Word]:
    """Spread words over a clip by length, for voices with no timings."""
    tokens = text.split()
    if not tokens:
        return []
    weights = [len(t) + 2 for t in tokens]
    total = sum(weights)
    words, t = [], 0.0
    for tok, w in zip(tokens, weights):
        d = duration * w / total
        words.append(Word(tok, t, t + d))
        t += d
    return words


class CachedVoice:
    """Keeps narration on disk so a re-run doesn't record the same text again."""

    def __init__(self, inner, folder: Path):
        self.inner = inner
        self.folder = folder
        folder.mkdir(parents=True, exist_ok=True)

    def synthesize(self, text: str, out_path: Path) -> list[Word]:
        import hashlib
        import json
        import shutil

        key = hashlib.sha256(f"{self.inner.cache_key}|{text}".encode()).hexdigest()[:24]
        audio, meta = self.folder / f"{key}.mp3", self.folder / f"{key}.json"
        if audio.exists() and meta.exists():
            shutil.copy(audio, out_path)
            return [Word(*w) for w in json.loads(meta.read_text(encoding="utf-8"))]
        words = self.inner.synthesize(text, out_path)
        shutil.copy(out_path, audio)
        meta.write_text(json.dumps([[w.text, w.start, w.end] for w in words]), encoding="utf-8")
        return words
