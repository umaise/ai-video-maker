from pathlib import Path

from videomaker.script import _distribute, build_scenes, split_paragraphs, split_sentences

IMGS = [Path(f"img{i}.jpg") for i in range(5)]


def test_paragraphs():
    text = "One line.\nstill one.\n\n\nTwo.\r\n\r\nThree."
    assert split_paragraphs(text) == ["One line. still one.", "Two.", "Three."]


def test_sentences():
    assert split_sentences('He ran. "Stop!" she said. Then quiet?') == [
        "He ran.",
        '"Stop!" she said.',
        "Then quiet?",
    ]


def test_one_paragraph_per_image():
    script = "\n\n".join(f"Paragraph {i}." for i in range(5))
    scenes = build_scenes(script, IMGS)
    assert [s.text for s in scenes] == [f"Paragraph {i}." for i in range(5)]


def test_more_paragraphs_than_images_keeps_order_and_all_text():
    paras = [f"Paragraph number {i}." for i in range(12)]
    scenes = build_scenes("\n\n".join(paras), IMGS)
    assert len(scenes) == 5
    assert all(s.text for s in scenes)
    assert " ".join(s.text for s in scenes) == " ".join(paras)


def test_fewer_paragraphs_splits_sentences():
    scenes = build_scenes("A one. B two. C three.\n\nD four. E five.", IMGS)
    assert [s.text for s in scenes] == ["A one.", "B two.", "C three.", "D four.", "E five."]


def test_more_images_than_text_leaves_silent_scenes():
    scenes = build_scenes("Only this.", IMGS[:3])
    assert [s.text for s in scenes] == ["Only this.", "", ""]


def test_distribute_balances_length():
    groups = _distribute(["a" * 10] * 4 + ["b" * 40], 2)
    assert groups == [["a" * 10] * 4, ["b" * 40]]
