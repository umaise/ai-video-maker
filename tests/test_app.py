"""Smoke test of the Streamlit app without a browser."""

from pathlib import Path

from streamlit.testing.v1 import AppTest

APP = str(Path(__file__).parent.parent / "app.py")


def test_app_loads():
    at = AppTest.from_file(APP, default_timeout=30).run()
    assert not at.exception
    assert at.title[0].value == "AI Video Maker"
    assert any(b.label == "Split into scenes" for b in at.button)


def test_word_count_caption():
    at = AppTest.from_file(APP, default_timeout=30).run()
    at.text_area(key="script").set_value("One two three four.\n\nFive six.").run()
    assert not at.exception
    assert any("6 words" in c.value for c in at.caption)


def test_scene_editor_reorders(tmp_path):
    from PIL import Image

    imgs = []
    for i, c in enumerate(["red", "green"]):
        p = tmp_path / f"{i}.png"
        Image.new("RGB", (64, 64), c).save(p)
        imgs.append(p)
    at = AppTest.from_file(APP, default_timeout=30)
    at.session_state.workdir = tmp_path
    at.session_state.images = {}
    at.session_state.last_video = None
    at.session_state.scenes = [
        {"id": "a", "image": imgs[0], "text": "First scene.", "animate": False, "prompt": ""},
        {"id": "b", "image": imgs[1], "text": "Second scene.", "animate": False, "prompt": ""},
    ]
    at.run()
    assert not at.exception
    assert at.text_area(key="text_a").value == "First scene."
    at.button(key="down_a").click().run()
    assert [s["id"] for s in at.session_state.scenes] == ["b", "a"]
    assert any(b.label == "Generate video" for b in at.button)
