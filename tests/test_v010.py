from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from app.ui.compare_view import CompareView, MAX_ZOOM, MIN_ZOOM, qimage_from_rgb


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


def _img(color: tuple[int, int, int], w: int = 160, h: int = 90) -> np.ndarray:
    arr = np.zeros((h, w, 3), dtype=np.uint8)
    arr[:, :] = color
    return arr


def test_qimage_from_rgb_returns_independent_copy() -> None:
    arr = _img((10, 20, 30), 32, 16)
    qimg = qimage_from_rgb(arr)
    assert isinstance(qimg, QImage)
    assert (qimg.width(), qimg.height()) == (32, 16)
    arr[:, :] = 255
    assert qimg.pixelColor(0, 0).red() == 10


def test_qimage_from_rgb_rejects_bad_shape() -> None:
    with pytest.raises(ValueError):
        qimage_from_rgb(np.zeros((10, 10), dtype=np.uint8))


def test_compare_view_states_and_modes(qapp) -> None:
    view = CompareView()
    view.resize(640, 420)
    assert not view.has_images
    assert view.mode == "split"

    view.set_images(_img((200, 30, 30)), _img((30, 30, 200)))
    assert view.has_images
    assert view.split_ratio == 0.5
    assert view.zoom == 1.0

    view.set_mode("side")
    assert view.mode == "side"
    assert view.btn_side.isChecked() and not view.btn_split.isChecked()
    with pytest.raises(ValueError):
        view.set_mode("unknown")

    view.set_split_ratio(0.2)
    view.set_split_ratio(0.99)
    assert view.split_ratio == pytest.approx(0.95)
    view.set_split_ratio(-1)
    assert view.split_ratio == pytest.approx(0.05)


def test_compare_view_zoom_hold_and_reset(qapp) -> None:
    view = CompareView()
    view.resize(640, 420)
    view.set_images(_img((200, 30, 30)), _img((30, 30, 200)))

    view.set_zoom(100.0)
    assert view.zoom == MAX_ZOOM
    view.set_zoom(0.01)
    assert view.zoom == MIN_ZOOM
    view.zoom_in()
    assert view.zoom > MIN_ZOOM
    view.zoom_out()

    anchor = QPointF(120.0, 80.0)
    view.set_zoom(2.0, anchor)
    assert view.zoom == 2.0
    assert view._pan.x() != 0.0 or view._pan.y() != 0.0

    view.set_hold_original(True)
    assert view.holding_original
    view.set_hold_original(False)
    assert not view.holding_original

    view.set_mode("side")
    view.set_split_ratio(0.3)
    view.reset_view()
    assert view.zoom == 1.0
    assert view.split_ratio == 0.5
    assert view._pan.x() == 0.0 and view._pan.y() == 0.0
    assert view.mode == "side"


def test_compare_view_hold_button_press(qapp) -> None:
    view = CompareView()
    view.resize(400, 300)
    view.set_images(_img((1, 2, 3)), _img((4, 5, 6)))
    view.btn_hold.pressed.emit()
    assert view.holding_original
    view.btn_hold.released.emit()
    assert not view.holding_original


@pytest.mark.parametrize("mode", ["split", "side"])
def test_compare_view_renders_in_all_modes(qapp, mode: str) -> None:
    view = CompareView()
    view.resize(640, 420)
    view.set_images(_img((200, 30, 30), 320, 180), _img((30, 30, 200), 320, 180))
    view.show()
    qapp.processEvents()
    view.set_mode(mode)
    pix = view.grab()
    assert not pix.isNull()
    assert pix.width() >= 600 and pix.height() >= 380
    view.set_hold_original(True)
    assert not view.grab().isNull()
    view.close()


def test_show_compare_dialog(qapp) -> None:
    from app.ui.compare_view import show_compare_dialog

    dlg = show_compare_dialog(None, _img((180, 40, 40)), _img((40, 40, 180)), title="测试对比")
    qapp.processEvents()
    assert dlg.windowTitle() == "测试对比"
    views = dlg.findChildren(CompareView)
    assert len(views) == 1
    assert views[0].has_images
    dlg.close()


def test_compare_view_empty_placeholder_renders(qapp) -> None:
    view = CompareView()
    view.resize(480, 320)
    view.show()
    qapp.processEvents()
    pix = view.grab()
    assert not pix.isNull()
    view.clear()
    view.close()


# ---------------- 断点续跑检查点 ----------------
from app.runtime import checkpoint as ckpt


def test_chunk_plan_ranges() -> None:
    assert ckpt.chunk_plan(0, 10) == []
    assert ckpt.chunk_plan(10, 4) == [(0, 4), (4, 8), (8, 10)]
    assert ckpt.chunk_plan(5, 100) == [(0, 5)]
    assert ckpt.chunk_plan(-3, 10) == []


def test_checkpoint_create_load_mark_and_resume(tmp_path) -> None:
    src = tmp_path / "input.mp4"
    src.write_bytes(b"fake video data")
    out = tmp_path / "out" / "result.mp4"
    out.parent.mkdir()

    cp = ckpt.new_checkpoint(
        "watermark", src, out, {"crf": 18, "regions": [[1, 2, 3, 4]]},
        total_units=25, chunk_units=10,
    )
    assert ckpt.progress(cp) == (0, 3)
    assert ckpt.next_pending(cp)["index"] == 0
    assert ckpt.checkpoint_file(out).exists()

    loaded = ckpt.load_checkpoint(out)
    assert loaded is not None
    assert ckpt.is_compatible(loaded, src, {"crf": 18, "regions": [[1, 2, 3, 4]]})
    assert not ckpt.is_compatible(loaded, src, {"crf": 20, "regions": [[1, 2, 3, 4]]})

    # 模拟分片 0 完成
    f0 = ckpt.chunk_file(out, 0)
    f0.write_bytes(b"chunk-0-bytes")
    ckpt.mark_chunk_done(loaded, 0)
    ckpt.save_checkpoint(loaded)

    again = ckpt.load_checkpoint(out)
    assert ckpt.progress(again) == (1, 3)
    assert ckpt.next_pending(again)["index"] == 1
    assert again["chunks"][0]["size"] == len(b"chunk-0-bytes")

    # 分片文件被删后，normalize 会把它退回 pending
    f0.unlink()
    assert ckpt.normalize_chunks(again) == 1
    assert ckpt.progress(again) == (0, 3)
    assert ckpt.next_pending(again)["index"] == 0
    assert ckpt.is_compatible(again, src, {"regions": [[1, 2, 3, 4]], "crf": 18})  # 键顺序无关


def test_checkpoint_input_changed_and_failed_retry(tmp_path) -> None:
    src = tmp_path / "in.mp4"
    src.write_bytes(b"abc")
    out = tmp_path / "out.mp4"
    cp = ckpt.new_checkpoint("quickhd", src, out, {"scale": 2}, total_units=10, chunk_units=5)
    fp = ckpt.file_fingerprint(src)
    assert cp["input"] == fp

    ckpt.mark_chunk_failed(cp, 0, "编码中断")
    assert cp["chunks"][0]["status"] == "failed"
    assert ckpt.next_pending(cp)["index"] == 0
    assert "编码中断" in cp["chunks"][0]["error"]

    # 输入文件变化后不再兼容
    src.write_bytes(b"abcdef")
    assert not ckpt.is_compatible(cp, src, {"scale": 2})


def test_checkpoint_concat_list_and_cleanup(tmp_path) -> None:
    src = tmp_path / "in.mp4"
    src.write_bytes(b"x")
    out = tmp_path / "my 'out' 1.mp4"
    cp = ckpt.new_checkpoint("superres", src, out, {}, total_units=6, chunk_units=3)
    for i in range(2):
        ckpt.chunk_file(out, i).write_bytes(b"seg")
        ckpt.mark_chunk_done(cp, i)
    text = ckpt.concat_list_text(cp)
    lines = text.strip().splitlines()
    assert len(lines) == 2
    assert lines[0].startswith("file '")
    assert "my '\\''out'\\'' 1.jingying-chunks" in lines[0]
    assert ckpt.progress(cp) == (2, 2)
    assert ckpt.next_pending(cp) is None

    assert ckpt.checkpoint_dir(out).exists()
    ckpt.cleanup_checkpoint(out)
    assert not ckpt.checkpoint_dir(out).exists()
    assert ckpt.load_checkpoint(out) is None


def test_checkpoint_corrupt_returns_none(tmp_path) -> None:
    out = tmp_path / "broken.mp4"
    cdir = ckpt.checkpoint_dir(out)
    cdir.mkdir(parents=True)
    (cdir / ckpt.CHECKPOINT_NAME).write_text("{not json", encoding="utf-8")
    assert ckpt.load_checkpoint(out) is None
    (cdir / ckpt.CHECKPOINT_NAME).write_text('{"version": 999, "chunks": []}', encoding="utf-8")
    assert ckpt.load_checkpoint(out) is None


# ---------------- 文稿差异高亮 ----------------
from app.engines.doc_diff import diff_documents, diff_stats


def test_doc_diff_marks_removed_ai_markers() -> None:
    raw = "# 标题\n\n这是**加粗**内容。\n\nAs an AI language model, 我无法……\n"
    cleaned = "标题\n\n这是加粗内容。\n\n我无法……\n"
    r = diff_documents(raw, cleaned)
    assert "<del>" in r.html and "<ins>" in r.html
    assert "差异高亮" in r.html
    assert r.deleted_chars > 0
    assert r.before_chars == len(raw) and r.after_chars == len(cleaned)
    assert r.changed_blocks >= 1
    assert 0.0 < r.similarity <= 1.0
    s = diff_stats(raw, cleaned)
    assert s["deleted_chars"] == r.deleted_chars


def test_doc_diff_identical_text() -> None:
    text = "第一段\n\n第二段"
    r = diff_documents(text, text)
    assert r.deleted_chars == 0 and r.inserted_chars == 0
    assert r.changed_blocks == 0
    assert r.similarity == 1.0
    assert 'class="line del"' not in r.html
    assert 'class="line ins"' not in r.html


def test_doc_diff_escapes_html() -> None:
    r = diff_documents("<script>alert(1)</script>\nAI生成", "&lt;safe&gt;")
    assert "<script>alert(1)</script>" not in r.html
    assert "&lt;script&gt;" not in r.html
    assert "&lt;" in r.html and "&gt;" in r.html
    assert "class=\"line rep\"" in r.html


def test_doc_page_preview_builds_diff_tab(qapp) -> None:
    from app.ui.pages.doc_page import DocCleanPage

    page = DocCleanPage()
    page.input_edit.setPlainText("# 标题\n\n这是**加粗**内容。\n\nAs an AI language model, 测试\n")
    page._on_preview()
    assert page.tabs.count() == 3
    assert page.tabs.tabText(2) == "差异高亮"
    assert page._diff_html
    assert page.diff_view.toPlainText().strip()
    page.deleteLater()


# ---------------- AI 超分 ----------------
from app.engines import superres


def _nearest4(patch: np.ndarray) -> np.ndarray:
    return np.repeat(np.repeat(patch, 4, axis=0), 4, axis=1)


def test_tiled_upscale_matches_whole_image_with_tiles() -> None:
    rng = np.random.default_rng(7)
    rgb = rng.integers(0, 256, size=(70, 95, 3), dtype=np.uint8)
    expect = _nearest4(rgb)
    got = superres.tiled_upscale(rgb, _nearest4, scale=4, tile=32, overlap=8)
    assert got.shape == expect.shape
    assert got.dtype == np.uint8
    assert np.array_equal(got, expect)


def test_tiled_upscale_small_image_single_tile_and_progress() -> None:
    rgb = np.full((20, 30, 3), 123, dtype=np.uint8)
    calls: list[tuple[int, int]] = []
    out = superres.tiled_upscale(
        rgb, lambda p: _nearest4(p) if np.all(p == 123) else np.zeros((p.shape[0] * 4, p.shape[1] * 4, 3), np.uint8),
        scale=4, tile=64, overlap=8, progress_cb=lambda d, t: calls.append((d, t)),
    )
    assert out.shape == (80, 120, 3)
    assert (out == 123).all()
    assert calls[-1] == (1, 1)
    assert calls[-1][0] == calls[-1][1]


def test_tiled_upscale_cancel_and_bad_output() -> None:
    import threading

    from app.engines.common import CancelledError

    rgb = np.zeros((64, 64, 3), dtype=np.uint8)
    ev = threading.Event()
    ev.set()
    with pytest.raises(CancelledError):
        superres.tiled_upscale(rgb, _nearest4, scale=4, tile=32, overlap=8, cancel_event=ev)

    with pytest.raises(ValueError):
        superres.tiled_upscale(rgb, lambda p: p, scale=4, tile=32, overlap=8)


def test_superres_tile_tiers_and_models_forward() -> None:
    assert superres.tile_for_tier("v4") == 128
    assert superres.tile_for_tier("v6") == 256
    assert superres.tile_for_tier("v24") == 512
    assert superres.tile_for_tier("unknown") == 256
    assert superres.overlap_for_tile(128) == 8
    assert superres.overlap_for_tile(512) == 32

    import torch

    with torch.no_grad():
        srv = superres.build_model("x4v3")
        y = srv(torch.zeros(1, 3, 16, 16))
        assert tuple(y.shape) == (1, 3, 64, 64)
        rrdb = superres.build_model("x4plus-anime")
        y2 = rrdb(torch.zeros(1, 3, 8, 8))
        assert tuple(y2.shape) == (1, 3, 32, 32)
    with pytest.raises(ValueError):
        superres.build_model("nope")


# ---------------- 视频断点续跑（去水印管线） ----------------
class _FakeInpaintEngine:
    """把选区涂黑的最小假引擎；可设置在第 N 次调用时抛错，用于模拟中断。"""

    def __init__(self, fail_at: int | None = None) -> None:
        self.calls = 0
        self.fail_at = fail_at

    def reconstruct_crop(self, crop, mask):
        self.calls += 1
        if self.fail_at is not None and self.calls >= self.fail_at:
            raise RuntimeError("模拟中断")
        out = crop.copy()
        out[mask > 0] = 0
        return out

    def _blend_alpha(self, mask, feather, shape):
        return (mask > 0).astype(np.float32)


def test_process_video_chunked_resume_and_cleanup(sample_video, tmp_path) -> None:
    import threading

    from app.engines.video_pipeline import CancelledError, VideoOptions, process_video
    from app.runtime.ffmpeg import probe_video

    video, (rx, ry, rw, rh) = sample_video
    info = probe_video(video)
    out = tmp_path / "chunked.mp4"
    opts = VideoOptions(context=24, feather=1, dilate=1, crf=23, preset="ultrafast", temporal_smooth=False)

    # 第 9 次调用（第 9 帧）中断：前 6 帧为完整分片，6-7 帧为被丢弃的半片
    fail_engine = _FakeInpaintEngine(fail_at=9)
    with pytest.raises(RuntimeError):
        process_video(video, out, [(rx, ry, rw, rh)], engine=fail_engine, options=opts, chunk_seconds=0.5)
    assert not out.exists()
    cp = ckpt.load_checkpoint(out)
    assert cp is not None
    assert cp["task_type"] == "watermark"
    assert ckpt.progress(cp) == (1, 3)
    assert ckpt.next_pending(cp)["index"] == 1

    # 续跑：跳过已完成的第 0 片（6 帧不再推理），只处理剩余 12 帧
    ok_engine = _FakeInpaintEngine()
    progress: list[tuple[int, int]] = []
    saved = process_video(
        video, out, [(rx, ry, rw, rh)], engine=ok_engine, options=opts,
        chunk_seconds=0.5, progress_cb=lambda d, t: progress.append((d, t)),
    )
    assert saved == out and out.exists() and out.stat().st_size > 1000
    assert ok_engine.calls == info.nb_frames - 6
    assert progress and progress[-1][0] == info.nb_frames
    assert ckpt.load_checkpoint(out) is None
    assert not ckpt.checkpoint_dir(out).exists()
    out_info = probe_video(out)
    assert out_info.has_audio and abs(out_info.nb_frames - info.nb_frames) <= 1


def test_process_video_chunked_cancel_keeps_checkpoint(sample_video, tmp_path) -> None:
    import threading

    from app.engines.video_pipeline import CancelledError, VideoOptions, process_video

    video, (rx, ry, rw, rh) = sample_video
    out = tmp_path / "cancel_chunked.mp4"
    opts = VideoOptions(context=24, feather=1, dilate=1, crf=23, preset="ultrafast", temporal_smooth=False)

    class CancelEngine(_FakeInpaintEngine):
        def reconstruct_crop(self, crop, mask):
            self.calls += 1
            if self.calls >= 8:
                ev.set()
            out_arr = crop.copy()
            out_arr[mask > 0] = 0
            return out_arr

    ev = threading.Event()
    with pytest.raises(CancelledError):
        process_video(
            video, out, [(rx, ry, rw, rh)], engine=CancelEngine(), options=opts,
            chunk_seconds=0.5, cancel_event=ev,
        )
    assert not out.exists()
    cp = ckpt.load_checkpoint(out)
    assert cp is not None
    done, total_chunks = ckpt.progress(cp)
    assert done >= 1 and total_chunks == 3
    ckpt.cleanup_checkpoint(out)


def test_process_video_short_uses_single_pass(sample_video, tmp_path) -> None:
    from app.engines.video_pipeline import VideoOptions, process_video

    video, (rx, ry, rw, rh) = sample_video
    out = tmp_path / "short.mp4"
    opts = VideoOptions(context=24, feather=1, dilate=1, crf=23, preset="ultrafast", temporal_smooth=False)
    process_video(video, out, [(rx, ry, rw, rh)], engine=_FakeInpaintEngine(), options=opts, chunk_seconds=30.0)
    assert out.exists() and out.stat().st_size > 1000
    assert not ckpt.checkpoint_dir(out).exists()


# ---------------- 模型注册 / 页面入口 ----------------
def test_superres_models_registered_and_audited() -> None:
    from app.engines import model_manager, model_security
    from scripts import download_models as dm

    assert "real-esrgan-x4plus" in dm.ALL_MODEL_KEYS
    assert "real-esrgan-x4v3" in dm.ALL_MODEL_KEYS
    assert dm.FEATURE_MODELS["superres"] == ["real-esrgan-x4plus", "real-esrgan-x4v3"]
    for key in ("real-esrgan-x4plus", "real-esrgan-x4v3"):
        info = dm.model_info(key)
        assert info["layout"] == "file" and info["category"] == "superres"
        assert info["license"] == "BSD-3-Clause"
        rep = model_security.audit_model(key, deep=False)
        assert rep["safe"] is True, rep
        assert model_manager.model_path(key).name == info["filename"]
    assert "github.com" in model_security.ALLOWED_SOURCE_HOSTS


def test_hd_page_ai_mode_toggle(qapp) -> None:
    from app.ui.pages.hd_page import QuickHdPage

    page = QuickHdPage()
    assert page.mode_combo.count() == 3
    assert page.ai_model_combo.itemData(0) == "real-esrgan-x4plus"
    assert page.hd_btn.text().startswith("快速高清")
    page.mode_combo.setCurrentIndex(1)
    assert page.hd_btn.text().startswith("AI 超分")
    assert page._is_ai_mode()
    assert hasattr(page, "compare_btn") and not page.compare_btn.isEnabled()
    page.mode_combo.setCurrentIndex(2)
    assert page.mode_combo.currentData() == "face"
    assert page.face_consent_check.isEnabled()
    page.deleteLater()


def test_ai_superres_batch_workflow_and_group() -> None:
    from PIL import Image

    from app.engines import batch, group

    assert "ai_superres" in batch.WORKFLOWS
    steps = batch._merged_steps("ai_superres", {})
    assert steps[0]["module"] == "superres"
    assert steps[0]["params"]["model_key"] == "real-esrgan-x4plus"
    assert batch._final_ext("superres", {}, Path("a.png")) == ".png"
    assert batch._final_ext("superres", {}, Path("a.mp4")) == ".mp4"
    assert group.GROUP_FUNCTIONS["ai_superres"]["auto"] is True
    assert group.GROUP_FUNCTIONS["ai_superres"]["workflow"] == "ai_superres"


def test_superres_video_chunked_resume_and_cleanup(tmp_path, monkeypatch) -> None:
    import subprocess

    from app.engines import superres
    from app.runtime.ffmpeg import find_ffmpeg, probe_video

    src = tmp_path / "vin.mp4"
    subprocess.run(
        [find_ffmpeg(), "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=size=64x48:rate=4",
         "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100", "-t", "0.75",
         "-pix_fmt", "yuv420p", "-c:v", "libx264", "-c:a", "aac", str(src)],
        check=True,
    )

    class FakeEngine:
        def __init__(self, fail_at=None):
            self.calls = 0
            self.fail_at = fail_at

        def upscale(self, frame, cancel_event=None):
            if self.fail_at is not None and self.calls >= self.fail_at:
                from app.engines.common import CancelledError

                raise CancelledError("模拟中断")
            self.calls += 1
            return np.repeat(np.repeat(frame, 2, axis=0), 2, axis=1)

    first = FakeEngine(fail_at=2)
    monkeypatch.setattr(superres, "get_superres_engine", lambda *a, **k: first)
    dst = tmp_path / "out.mp4"
    with pytest.raises(Exception):
        superres.upscale_video_file(
            src, dst, weights_path=tmp_path / "w.pth", arch="x4v3",
            short_side=96, chunk_seconds=0.25, preset="ultrafast", prefer_cuda=False,
        )
    cp = ckpt.load_checkpoint(dst)
    assert cp is not None and cp["task_type"] == "superres"
    assert ckpt.progress(cp)[0] >= 1
    assert ckpt.checkpoint_dir(dst).exists()

    second = FakeEngine()
    monkeypatch.setattr(superres, "get_superres_engine", lambda *a, **k: second)
    superres.upscale_video_file(
        src, dst, weights_path=tmp_path / "w.pth", arch="x4v3",
        short_side=96, chunk_seconds=0.25, preset="ultrafast", prefer_cuda=False,
    )
    assert second.calls == 1  # 已完成的两片被跳过，只处理剩余 1 帧
    info = probe_video(dst)
    assert (info.width, info.height) == (128, 96)
    assert info.nb_frames == 3 and info.has_audio
    assert not ckpt.checkpoint_dir(dst).exists()


def test_convert_page_compare_button(qapp, tmp_path) -> None:
    from PIL import Image

    from app.ui.pages.convert_page import ConvertPage

    src = tmp_path / "a.jpg"
    out = tmp_path / "a.png"
    Image.fromarray(np.full((24, 32, 3), 128, dtype=np.uint8)).save(src)
    Image.fromarray(np.full((24, 32, 3), 128, dtype=np.uint8)).save(out)
    page = ConvertPage()
    page.load_path(str(src))
    assert not page.compare_btn.isEnabled()
    page._last_output = str(out)
    page.refresh_actions()
    assert page.compare_btn.isEnabled()
    assert page._can_compare()
    page.deleteLater()


def test_batch_page_ai_superres(qapp) -> None:
    from app.ui.pages.batch_page import BatchPage

    bp = BatchPage()
    idx = bp.workflow_combo.findData("ai_superres")
    assert idx >= 0
    bp.workflow_combo.setCurrentIndex(idx)
    params = bp.current_params()
    assert params["model_key"] == "real-esrgan-x4plus"
    assert "AI 超分" in bp.workflow_note.text()
    bp.deleteLater()


def test_ai_superres_batch_requires_downloaded_model(tmp_path, monkeypatch) -> None:
    from PIL import Image

    from app.engines import batch, model_manager

    src = tmp_path / "in.png"
    Image.fromarray(np.full((16, 16, 3), 200, dtype=np.uint8)).save(src)
    missing = tmp_path / "missing.pth"
    monkeypatch.setattr(model_manager, "model_path", lambda key: missing)
    try:
        batch.run_workflow(src, "ai_superres", {"short_side": 32}, output_dir=tmp_path / "out")
    except ValueError as exc:
        assert "尚未下载" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("未下载模型时应报错提示")


def test_ai_superres_batch_image_runs_with_fake_engine(tmp_path, monkeypatch) -> None:
    from PIL import Image

    from app.engines import batch, model_manager, superres

    src = tmp_path / "in.png"
    Image.fromarray(np.random.default_rng(2).integers(0, 255, (20, 30, 3), dtype=np.uint8)).save(src)
    weights = tmp_path / "fake.pth"
    weights.write_bytes(b"fake")
    monkeypatch.setattr(model_manager, "model_path", lambda key: weights)

    def fake_upscale_image(src_path, dst_path, *, out_scale=4.0, **kwargs):
        with Image.open(src_path) as im:
            w, h = im.size
        Image.fromarray(np.zeros((max(1, round(h * out_scale)), max(1, round(w * out_scale)), 3), dtype=np.uint8)).save(dst_path)
        return dst_path

    monkeypatch.setattr(superres, "upscale_image_file", fake_upscale_image)
    outs = batch.run_workflow(src, "ai_superres", {"short_side": 60, "model_key": "real-esrgan-x4v3"}, output_dir=tmp_path / "out")
    assert len(outs) == 1
    assert Path(outs[0]).name.endswith("_ai_hd.png")
    with Image.open(outs[0]) as im:
        assert im.size == (90, 60)