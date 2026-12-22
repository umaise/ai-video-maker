"""End-to-end render with a fake voice. Needs FFmpeg."""

import shutil
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from videomaker import VideoSettings, make_video
from videomaker import ffmpeg

from .fake_voice import FakeVoice

pytestmark = pytest.mark.skipif(
    shutil.which("ffmpeg") is None, reason="FFmpeg is not installed"
)


def _images(folder: Path) -> list[Path]:
    paths = []
    for i, (color, size) in enumerate([("#b04a3a", (1600, 1000)), ("#2f6f8f", (900, 1400)), ("#4f8f4a", (1200, 1200))]):
        im = Image.new("RGB", size, color)
        d = ImageDraw.Draw(im)
        d.rectangle([size[0] // 4, size[1] // 4, size[0] * 3 // 4, size[1] * 3 // 4], outline="white", width=20)
        p = folder / f"img{i}.png"
        im.save(p)
        paths.append(p)
    return paths


def _music(folder: Path) -> Path:
    p = folder / "music.mp3"
    ffmpeg.run(["-f", "lavfi", "-i", "sine=frequency=440:duration=4", "-c:a", "libmp3lame", str(p)])
    return p


@pytest.mark.parametrize(
    "fmt,mode,transition",
    [("landscape", "fill", "crossfade"), ("shorts", "fit", "fade_black")],
)
def test_make_video(tmp_path, fmt, mode, transition):
    script = (
        "The village slept under a silver moon.\n\n"
        "Far away, a wolf began to howl.\n\n"
        "And then, silence."
    )
    settings = VideoSettings(
        format=fmt, image_mode=mode, transition=transition, music=_music(tmp_path), fps=24
    )
    stages = []
    out = make_video(
        _images(tmp_path), script, tmp_path / "out.mp4", settings,
        voice=FakeVoice(), progress=lambda s, f: stages.append(s),
    )
    assert out.exists()
    log = ffmpeg.run(["-i", str(out), "-f", "null", "-"])
    w, h = settings.size
    assert f"{w}x{h}" in log
    # 3 scenes: lead + spoken + tail each, spoken = max(1, words * 0.3)
    words = [7, 7, 3]
    expected = sum(settings.lead_seconds + max(1.0, n * 0.3) + settings.tail_seconds for n in words)
    if transition == "crossfade":
        expected -= 2 * settings.fade_seconds  # scenes overlap while blending
    assert abs(ffmpeg.media_duration(out) - expected) < 0.5
    assert stages[-1] == "Done"


class FakeDepth:
    """Stands in for the depth model: a simple near-at-the-bottom guess."""

    def estimate(self, image):
        from videomaker.depth import heuristic_depth

        return heuristic_depth(image.size)


class FakeAnimator:
    """Makes a 2 second moving test clip instead of calling an AI service."""

    def __init__(self, folder: Path):
        self.folder = folder
        self.calls = []

    def animate(self, image, prompt):
        self.calls.append(prompt)
        out = self.folder / f"clip{len(self.calls)}.mp4"
        ffmpeg.run(["-f", "lavfi", "-i", "testsrc=size=832x480:rate=16:duration=2", "-pix_fmt", "yuv420p", str(out)])
        return out


def test_ai_animated_scene(tmp_path):
    from videomaker.script import Scene

    imgs = _images(tmp_path)
    scenes = [
        Scene(imgs[0], "A long quiet opening line that runs for a while here."),
        Scene(imgs[1], "The river moved.", effect="ai_video", motion_prompt="water flowing"),
        Scene(imgs[2], "The end.", effect="ai_video"),
    ]
    anim = FakeAnimator(tmp_path)
    settings = VideoSettings(fps=24)
    out = make_video([], "", tmp_path / "ai.mp4", settings, voice=FakeVoice(), scenes=scenes, animator=anim)
    assert anim.calls[0].startswith("water flowing. ")
    assert "The end." in anim.calls[1]
    words = [11, 3, 2]
    expected = sum(settings.lead_seconds + max(1.0, n * 0.3) + settings.tail_seconds for n in words)
    expected -= 2 * settings.fade_seconds
    assert abs(ffmpeg.media_duration(out) - expected) < 0.5


def test_failed_animation_falls_back(tmp_path):
    from videomaker.script import Scene

    class Broken:
        def animate(self, image, prompt):
            raise RuntimeError("no credit")

    imgs = _images(tmp_path)
    stages = []
    out = make_video(
        [], "", tmp_path / "f.mp4", VideoSettings(fps=24), voice=FakeVoice(),
        scenes=[Scene(imgs[0], "Hello there.", effect="ai_video")], animator=Broken(),
        depth_estimator=FakeDepth(),
        progress=lambda s, f: stages.append(s),
    )
    assert out.exists()
    assert any("AI video failed" in s for s in stages)


def test_replicate_animator_caches(tmp_path):
    from videomaker.animate import ReplicateAnimator

    class FakeOutput:
        def read(self):
            return b"fake-mp4" * 200

    class FakeClient:
        runs = 0

        def run(self, model, input):
            FakeClient.runs += 1
            assert set(input) == {"image", "prompt"}
            return FakeOutput()

    img = _images(tmp_path)[0]
    a = ReplicateAnimator("t", cache=tmp_path / "cache", client=FakeClient())
    p1 = a.animate(img, "move")
    p2 = a.animate(img, "move")
    assert p1 == p2 and p1.read_bytes() == b"fake-mp4" * 200
    assert FakeClient.runs == 1


def test_depth_3d_scene(tmp_path):
    from videomaker.script import Scene

    imgs = _images(tmp_path)
    settings = VideoSettings(fps=24)
    scenes = [Scene(imgs[0], "Mountains rose above the lake.", effect="depth_3d"),
              Scene(imgs[1], "Night fell.", effect="depth_3d")]
    out = make_video([], "", tmp_path / "d.mp4", settings, voice=FakeVoice(), scenes=scenes,
                     depth_estimator=FakeDepth())
    words = [5, 2]
    expected = sum(settings.lead_seconds + max(1.0, n * 0.3) + settings.tail_seconds for n in words)
    expected -= settings.fade_seconds
    assert abs(ffmpeg.media_duration(out) - expected) < 0.5


def test_rerun_reuses_finished_scenes(tmp_path, monkeypatch):
    import videomaker.render as render_mod

    calls = []
    real = render_mod.render_segment
    monkeypatch.setattr(render_mod, "render_segment", lambda *a, **k: calls.append(1) or real(*a, **k))
    script = "First part of the story.\n\nSecond part.\n\nThird part."
    imgs = _images(tmp_path)
    settings = VideoSettings(fps=24)
    cache = tmp_path / "cache"
    make_video(imgs, script, tmp_path / "a.mp4", settings, voice=FakeVoice(), cache_dir=cache)
    assert len(calls) == 3
    # Change only the last scene's text: the other two are reused.
    make_video(imgs, script.replace("Third part.", "A new ending."), tmp_path / "b.mp4",
               settings, voice=FakeVoice(), cache_dir=cache)
    assert len(calls) == 4
    assert abs(ffmpeg.media_duration(tmp_path / "b.mp4") - ffmpeg.media_duration(tmp_path / "a.mp4")) < 0.5


def test_voice_cache(tmp_path):
    from videomaker.voice import CachedVoice

    class Counting(FakeVoice):
        cache_key = "fake"
        n = 0

        def synthesize(self, text, out_path):
            Counting.n += 1
            return super().synthesize(text, out_path)

    v = CachedVoice(Counting(), tmp_path / "voice")
    w1 = v.synthesize("Hello there friend.", tmp_path / "1.mp3")
    w2 = v.synthesize("Hello there friend.", tmp_path / "2.mp3")
    assert Counting.n == 1 and w1 == w2 and (tmp_path / "2.mp3").exists()


def test_replicate_errors_are_explained(tmp_path):
    import pytest
    from replicate.exceptions import ModelError, ReplicateError

    from videomaker.animate import AnimationError, ReplicateAnimator

    img = _images(tmp_path)[0]
    cases = [
        (ReplicateError(status=401, detail="Unauthenticated"), "didn't accept the token"),
        (ReplicateError(status=402, detail="Insufficient credit"), "billing"),
        (ReplicateError(status=429), "Wait a minute"),
    ]
    for err, words in cases:
        class Failing:
            def run(self, model, input, _e=err):
                raise _e

        a = ReplicateAnimator("t", cache=tmp_path / "c", client=Failing())
        with pytest.raises(AnimationError, match=words):
            a.animate(img, f"p{words}")
    assert not list((tmp_path / "c").glob("*.mp4"))
