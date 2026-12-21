"""A stand-in voice for tests: a quiet tone instead of real speech."""

from __future__ import annotations

from pathlib import Path

from videomaker import ffmpeg
from videomaker.voice import Word, estimate_word_timings


class FakeVoice:
    seconds_per_word = 0.3

    def synthesize(self, text: str, out_path: Path) -> list[Word]:
        duration = max(1.0, len(text.split()) * self.seconds_per_word)
        ffmpeg.run(
            [
                "-f", "lavfi", "-i", f"sine=frequency=220:duration={duration}:sample_rate=24000",
                "-af", "volume=0.2", "-ac", "1", "-c:a", "libmp3lame", "-b:a", "48k",
                str(out_path),
            ]
        )
        return estimate_word_timings(text, duration)
