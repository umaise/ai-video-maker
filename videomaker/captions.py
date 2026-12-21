"""Burned-in captions as an ASS subtitle file."""

from __future__ import annotations

import re
from pathlib import Path

from .voice import Word

_STRIP = re.compile(r"[^\w']+", re.UNICODE)


def _norm(s: str) -> str:
    return _STRIP.sub("", s.lower().replace("\u2019", "'"))


def restore_punctuation(words: list[Word], text: str) -> list[Word]:
    """TTS word timings drop punctuation; put the script's own words back."""
    tokens = text.split()
    out: list[Word] = []
    ti = 0
    for w in words:
        target = _norm(w.text)
        # Look a few tokens ahead in case the voice skipped a symbol.
        for j in range(ti, min(ti + 4, len(tokens))):
            if _norm(tokens[j]) == target or (target and _norm(tokens[j]).startswith(target)):
                out.append(Word(tokens[j], w.start, w.end))
                ti = j + 1
                break
        else:
            out.append(w)
    return out


CaptionLine = tuple[float, float, str, list[Word]]


def group_lines(
    words: list[Word], max_words: int = 7, max_chars: int = 38, max_gap: float = 0.6
) -> list[CaptionLine]:
    """Group words into short caption lines: (start, end, text, words)."""
    lines: list[CaptionLine] = []
    cur: list[Word] = []

    def flush() -> None:
        if cur:
            lines.append((cur[0].start, cur[-1].end, " ".join(w.text for w in cur), list(cur)))
            cur.clear()

    for w in words:
        if cur:
            text_len = sum(len(x.text) + 1 for x in cur) + len(w.text)
            if (
                len(cur) >= max_words
                or text_len > max_chars
                or w.start - cur[-1].end > max_gap
            ):
                flush()
        cur.append(w)
        if w.text[-1:] in ".!?;:" or (w.text[-1:] == "," and len(cur) >= 4):
            flush()
    flush()
    # Hold each line until the next one starts, so captions don't flicker.
    held = []
    for i, (s, e, t, ws) in enumerate(lines):
        nxt = lines[i + 1][0] if i + 1 < len(lines) else e + 0.3
        held.append((s, max(e, min(nxt, e + 0.8)), t, ws))
    return held


def _karaoke(start: float, words: list[Word]) -> str:
    """ASS karaoke tags: each word turns to the highlight colour as it is spoken."""
    out = []
    if words[0].start > start:
        out.append(f"{{\\k{int(round((words[0].start - start) * 100))}}}")
    for i, w in enumerate(words):
        nxt = words[i + 1].start if i + 1 < len(words) else w.end
        out.append(f"{{\\k{max(1, int(round((nxt - w.start) * 100)))}}}{_escape(w.text)}")
    return " ".join(out)


def _ts(t: float) -> str:
    t = max(t, 0.0)
    cs = int(round(t * 100))
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("{", "(").replace("}", ")").replace("\n", " ")


def write_ass(
    lines: list,
    path: Path,
    size: tuple[int, int],
    font: str = "Arial",
    offset: float = 0.0,
    animated: bool = True,
) -> None:
    """Write captions. Lines are (start, end, text) or (start, end, text, words).

    Animated captions fade in, and each word turns yellow as it is spoken.
    """
    w, h = size
    font_size = round(min(w, h) * 0.058)
    margin_v = round(h * (0.08 if h > w else 0.06))
    margin_h = round(w * 0.08)
    primary = "&H0033D9FF" if animated else "&H00FFFFFF"  # ASS colours are BGR: yellow
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {w}
PlayResY: {h}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{font},{font_size},{primary},&H00FFFFFF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,{max(2, font_size // 14)},{max(1, font_size // 28)},2,{margin_h},{margin_h},{margin_v},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events = []
    for line in lines:
        s, e, t = line[:3]
        words = line[3] if len(line) > 3 else None
        if animated and words:
            body = "{\\fad(120,80)}" + _karaoke(s, words)
        else:
            body = _escape(t)
        events.append(f"Dialogue: 0,{_ts(s + offset)},{_ts(e + offset)},Default,,0,0,0,,{body}")
    path.write_text(header + "\n".join(events) + "\n", encoding="utf-8")
