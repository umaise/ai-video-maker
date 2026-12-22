import numpy as np
from PIL import Image

from videomaker import ffmpeg
from videomaker.depth import DepthEstimator, heuristic_depth, render_depth_clip


def _tiny_model(path):
    """A stand-in ONNX model with the same input and output shape as the real one."""
    import onnx
    from onnx import TensorProto, helper

    inp = helper.make_tensor_value_info("pixel_values", TensorProto.FLOAT, [1, 3, None, None])
    out = helper.make_tensor_value_info("predicted_depth", TensorProto.FLOAT, [1, None, None])
    axes = helper.make_tensor("axes", TensorProto.INT64, [1], [1])
    node = helper.make_node("ReduceMean", ["pixel_values", "axes"], ["predicted_depth"], keepdims=0)
    graph = helper.make_graph([node], "g", [inp], [out], [axes])
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 18)])
    model.ir_version = 9
    onnx.save(model, path)


def test_estimator_output(tmp_path):
    model = tmp_path / "m.onnx"
    _tiny_model(model)
    est = DepthEstimator(model)
    im = Image.linear_gradient("L").convert("RGB").resize((320, 200))
    d = est.estimate(im)
    assert d.shape == (200, 320)
    assert d.min() >= 0 and d.max() <= 1
    assert d[-1].mean() > d[0].mean()  # brighter (lower) rows read as nearer here


def test_depth_clip_moves(tmp_path):
    rng = np.random.default_rng(0)
    img = tmp_path / "i.jpg"
    Image.fromarray(rng.integers(0, 255, (360, 640, 3), dtype=np.uint8)).save(img)
    out = render_depth_clip(img, heuristic_depth((320, 180)), tmp_path / "c.mp4",
                            (640, 360), 1.0, 24, "drift_right")
    assert abs(ffmpeg.media_duration(out) - 1.0) < 0.1
    a, b = tmp_path / "a.png", tmp_path / "b.png"
    ffmpeg.run(["-i", str(out), "-vf", "select=eq(n\\,0)", "-frames:v", "1", str(a)])
    ffmpeg.run(["-sseof", "-0.1", "-i", str(out), "-frames:v", "1", str(b)])
    diff = np.abs(np.asarray(Image.open(a), dtype=np.int16) - np.asarray(Image.open(b), dtype=np.int16))
    assert diff.mean() > 5  # the picture actually moved


def test_download_model_progress_and_cleanup(tmp_path):
    from videomaker.depth import download_model

    src = tmp_path / "src.onnx"
    src.write_bytes(b"x" * 3_000_000)
    seen = []
    out = download_model(tmp_path / "m.onnx", src.as_uri(), progress=lambda s, f: seen.append(f))
    assert out.read_bytes() == src.read_bytes()
    assert seen[-1] == 1.0
    import pytest

    with pytest.raises(Exception):
        download_model(tmp_path / "n.onnx", (tmp_path / "missing.onnx").as_uri())
    assert not (tmp_path / "n.part").exists()
