from videomaker.captions import group_lines, restore_punctuation, write_ass
from videomaker.voice import Word, estimate_word_timings


def test_restore_punctuation():
    words = [Word("Once", 0, 0.3), Word("upon", 0.3, 0.6), Word("a", 0.6, 0.7), Word("time", 0.7, 1.0)]
    out = restore_punctuation(words, "Once upon a time,")
    assert [w.text for w in out] == ["Once", "upon", "a", "time,"]


def test_group_lines_breaks_on_sentence_end():
    words = estimate_word_timings("The night was cold. A wolf howled far away in the hills.", 4.0)
    lines = group_lines(words)
    assert lines[0][2] == "The night was cold."
    assert all(len(t.split()) <= 7 for _, _, t, _ in lines)
    assert all(s < e for s, e, *_ in lines)


def test_write_ass(tmp_path):
    p = tmp_path / "c.ass"
    write_ass([(0.0, 1.5, "Hello {world}")], p, (1920, 1080), offset=0.4, animated=False)
    text = p.read_text(encoding="utf-8")
    assert "PlayResX: 1920" in text
    assert "Dialogue: 0,0:00:00.40,0:00:01.90,Default,,0,0,0,,Hello (world)" in text


def test_animated_captions_use_karaoke(tmp_path):
    words = [Word("Once", 0.0, 0.4), Word("upon", 0.5, 0.9)]
    p = tmp_path / "k.ass"
    write_ass(group_lines(words), p, (1920, 1080))
    line = [l for l in p.read_text(encoding="utf-8").splitlines() if l.startswith("Dialogue")][0]
    assert line.endswith(r"{\fad(120,80)}{\k50}Once {\k40}upon")
