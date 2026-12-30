from __future__ import annotations

import threading
from pathlib import Path

import numpy as np
import pytest
from PIL import Image
from PySide6.QtCore import Qt

from app.engines.common import CancelledError
from app.engines.ocr import (
    OcrEngine,
    OcrLine,
    WatermarkCandidate,
    candidate_regions,
    cluster_video_candidates,
    watermark_candidates,
)
from app.engines.privacy import (
    FaceDetector,
    apply_privacy_mask,
    detect_privacy_targets,
    detect_sensitive_text,
    mask_image_file,
    mask_video_file,
    merge_privacy_regions,
    parse_manual_regions,
)
from app.engines.tracker import TemplateTracker, track_sequence
from app.runtime.ffmpeg import probe_video


def _gray_frame(w: int = 320, h: int = 200, seed: int = 1) -> np.ndarray:
    rng = np.random.default_rng(seed)
    base = np.full((h, w), 90, dtype=np.uint8)
    noise = rng.integers(-35, 35, size=(h, w), dtype=np.int16)
    return np.clip(base.astype(np.int16) + noise, 0, 255).astype(np.uint8)


def _br_frame(w: int = 320, h: int = 200, seed: int = 1) -> np.ndarray:
    g = _gray_frame(w, h, seed)
    rng = np.random.default_rng(seed + 10)
    b = rng.integers(-30, 30, size=(h, w), dtype=np.int16)
    return np.dstack(
        [
            np.clip(g.astype(np.int16) - b, 0, 255).astype(np.uint8),
            g,
            np.clip(g.astype(np.int16) + b, 0, 255).astype(np.uint8),
        ]
    )


# ---------------- OCR ----------------

def test_watermark_candidates_edge_and_center() -> None:
    edge = OcrLine("短视频水印", 0.95, (380, 310, 100, 20))
    center_body = OcrLine("这是一段很长的正文标题内容用于测试", 0.95, (80, 200, 120, 28))
    edge_cands = watermark_candidates([edge], 500, 360)
    assert edge_cands and edge_cands[0].text == "短视频水印"
    assert edge_cands[0].score >= 0.48
    center_cands = watermark_candidates([center_body], 400, 300)
    assert all(c.text != center_body.text for c in center_cands)


def test_candidate_to_regions_merge_and_video_cluster() -> None:
    cands = [
        WatermarkCandidate("水印", 0.9, (10, 10, 50, 20), "角落短文本"),
        WatermarkCandidate("水印2", 0.8, (30, 15, 45, 20), "角落短文本"),
        WatermarkCandidate("居中", 0.6, (100, 100, 100, 30), "普通文本"),
    ]
    regions = candidate_regions(cands, 400, 300, pad=0)
    assert regions and regions[0][0] <= 10 and regions[0][1] <= 10 and regions[-1][2] >= 60
    merged = candidate_regions(cands[:2], 400, 300, pad=0)
    assert merged and (merged[0][2] >= 60)

    f1 = [cands[0], cands[1]]
    f2 = [WatermarkCandidate("水印", 0.85, (12, 11, 50, 20), "x")]
    f3 = [WatermarkCandidate("水印", 0.88, (9, 12, 50, 20), "x"), WatermarkCandidate("闪", 0.6, (200, 200, 20, 10), "x")]
    clustered = cluster_video_candidates([f1, f2, f3], 400, 300, frame_count=3, min_ratio=0.5)
    texts = [c.text for c in clustered]
    assert "水印" in texts
    assert "闪" not in texts  # 只出现 1/3 帧，被过滤


def test_ocr_engine_parses_backend_result(tmp_path: Path) -> None:
    eng = OcrEngine(model_dir=tmp_path)
    eng._engine = lambda img: ([[[[10, 20], [90, 20], [90, 50], [10, 50]], "示例水印", 0.93]], None)  # type: ignore[assignment]
    lines = eng.recognize(_br_frame(200, 120))
    assert len(lines) == 1
    line = lines[0]
    assert line.text == "示例水印" and line.score == pytest.approx(0.93, abs=1e-6)
    assert line.box == (10, 20, 80, 30)


# ---------------- 跟踪 ----------------

def test_tracker_follows_moving_patch() -> None:
    frames = []
    truth = []
    for i in range(14):
        f = _br_frame()
        x, y = 40 + i * 8, 50 + i * 3
        patch = _br_frame(64, 32, seed=99)
        f[y : y + 32, x : x + 64] = patch
        frames.append(f)
        truth.append((x, y, 64, 32))
    res = track_sequence(frames, truth[0])
    assert len(res) == len(frames)
    last = res[-1]
    err = np.hypot(last[0] - truth[-1][0], last[1] - truth[-1][1])
    assert err < 10, f"tracking drift too large: {err}"


def test_tracker_holds_position_when_target_vanishes() -> None:
    f0 = _br_frame()
    x, y = 40, 50
    f0[y : y + 32, x : x + 64] = _br_frame(64, 32, seed=99)
    tracker = TemplateTracker(f0, (x, y, 64, 32), smooth=0.85)
    blank = np.full_like(f0, 120)
    box1 = tracker.update(blank)
    box2 = tracker.update(blank)
    assert abs(box1[0] - x) < 20 and abs(box2[0] - x) < 20


def test_keyframes_from_boxes() -> None:
    from app.engines.tracker import keyframes_from_boxes

    boxes = [(10 + i * 2, 10, 40, 20) for i in range(20)]
    kf = keyframes_from_boxes(boxes, times=[float(i) for i in range(20)], max_keyframes=6)
    assert 2 <= len(kf) <= 6
    assert kf[0]["t"] == 0 and kf[-1]["t"] == 19
    assert kf[0]["box"] == [10, 10, 40, 20]


def test_process_video_moving_mode(tmp_path: Path, sample_video) -> None:
    from app.engines.video_pipeline import process_video

    src, (rx, ry, rw, rh) = sample_video

    class FakeEngine:
        def reconstruct_crop(self, img, mask):
            out = img.copy()
            out[mask > 0] = (120, 200, 120)
            return out

        def _blend_alpha(self, mask, feather, shape):
            return np.ones(shape, dtype=np.float32)

    out = tmp_path / "moving_out.mp4"
    real_rect = (float(rx), float(ry), float(rw), float(rh))
    result_path = process_video(src, out, [real_rect], engine=FakeEngine(), moving=True, progress_cb=lambda *a: None)
    assert Path(result_path) == out and out.exists() and out.stat().st_size > 1000
    v = probe_video(out)
    assert v.width == 256 and v.height == 144
    assert v.has_audio
    assert v.nb_frames >= 17


# ---------------- 隐私打码 ----------------

def test_detect_sensitive_text_kinds_and_merge() -> None:
    lines = [
        OcrLine("联系电话 13812345678", 0.99, (10, 10, 180, 22)),
        OcrLine("身份证 440101199001011234", 0.98, (10, 50, 240, 22)),
        OcrLine("邮箱 test.user@example.com", 0.97, (10, 90, 220, 22)),
        OcrLine("粤B12345", 0.95, (10, 130, 110, 22)),
        OcrLine("普通正文内容", 0.99, (10, 170, 100, 22)),
    ]
    hits = detect_sensitive_text(lines)
    kinds = {h.kind for h in hits}
    assert {"phone", "id_card", "email", "license_plate"} <= kinds
    assert all("普通正文" not in h.text for h in hits)


def test_parse_manual_regions() -> None:
    assert parse_manual_regions("") == []
    assert parse_manual_regions("10,20,30,40; 5,5,10,10") == [(10, 20, 30, 40), (5, 5, 10, 10)]
    assert parse_manual_regions("10,20,30,40；5,5,10,10") == [(10, 20, 30, 40), (5, 5, 10, 10)]
    with pytest.raises(ValueError):
        parse_manual_regions("10,20,abc,40")
    with pytest.raises(ValueError):
        parse_manual_regions("10,20,0,40")


def test_merge_privacy_regions_expands_and_merges() -> None:
    merged = merge_privacy_regions([(10, 10, 40, 40), (25, 25, 40, 40)], 200, 200, pad=4)
    assert len(merged) == 1
    x, y, w, h = merged[0]
    assert x <= 6 and y <= 6 and x + w >= 69 and y + h >= 69
    # 越界裁剪
    clipped = merge_privacy_regions([(-10, -10, 30, 30)], 100, 100, pad=0)
    assert clipped == [(0, 0, 20, 20)]


@pytest.mark.parametrize("style", ["mosaic", "blur", "solid"])
def test_apply_privacy_mask_styles(style: str) -> None:
    rgb = _br_frame(240, 160)
    region = (40, 30, 90, 60)
    out = apply_privacy_mask(rgb, [region], style=style, block=12, radius=15, padding=0)
    assert out.shape == rgb.shape
    mask = np.zeros(rgb.shape[:2], dtype=bool)
    x, y, w, h = region
    mask[y : y + h, x : x + w] = True
    assert np.array_equal(out[~mask], rgb[~mask])
    assert int(np.abs(out[mask].astype(int) - rgb[mask].astype(int)).mean()) > 3
    if style == "solid":
        assert np.all(out[y : y + h, x : x + w] == np.array([15, 15, 15], dtype=np.uint8))
    with pytest.raises(ValueError):
        apply_privacy_mask(rgb, [region], style="unknown")


def test_detect_privacy_targets_with_fakes(monkeypatch) -> None:
    import app.engines.privacy as privacy_mod

    class FakeFace:
        def detect(self, rgb):
            return [(10, 10, 40, 40)]

    class FakeOcr:
        def recognize(self, rgb):
            return [OcrLine("电话 13812345678", 0.99, (60, 60, 160, 22))]

    monkeypatch.setattr(privacy_mod, "FaceDetector", lambda *a, **k: FakeFace())
    monkeypatch.setattr("app.engines.ocr.get_ocr_engine", lambda *a, **k: FakeOcr())
    rgb = _br_frame(260, 160)
    found = detect_privacy_targets(rgb, detect_faces=True, detect_text=True)
    assert len(found["faces"]) == 1
    assert len(found["text_matches"]) == 1 and found["text_matches"][0].kind == "phone"
    assert len(found["regions"]) >= 1


def test_mask_image_file_manual_keeps_outside_pixels(tmp_path: Path) -> None:
    rgb = _br_frame(200, 120)
    src = tmp_path / "src.png"
    dst = tmp_path / "out.png"
    Image.fromarray(rgb).save(src)
    res = mask_image_file(src, dst, [(30, 20, 60, 40)], style="mosaic", block=10, padding=0)
    assert dst.exists()
    out = np.array(Image.open(dst).convert("RGB"))
    assert np.array_equal(out[:20], rgb[:20])
    assert not np.array_equal(out[20:60, 30:90], rgb[20:60, 30:90])
    assert res["regions"] == [(30, 20, 60, 40)]


def test_mask_image_file_auto_text_via_mock(tmp_path: Path, monkeypatch) -> None:
    import app.engines.privacy as privacy_mod

    def fake_detect(rgb, detect_faces=False, detect_text=False, **kwargs):
        return {"faces": [], "text_matches": [], "regions": [(10, 10, 80, 20)]}

    monkeypatch.setattr(privacy_mod, "detect_privacy_targets", fake_detect)
    src = tmp_path / "src.png"
    dst = tmp_path / "out.png"
    Image.fromarray(_br_frame(160, 100)).save(src)
    res = mask_image_file(src, dst, None, detect_text=True, style="blur", padding=2)
    assert dst.exists() and res["regions"]

    with pytest.raises(ValueError):
        mask_image_file(src, tmp_path / "none.png", None, detect_faces=False, detect_text=False)


def test_mask_video_file_manual_preserves_audio(tmp_path: Path, sample_video) -> None:
    src, rect = sample_video
    dst = tmp_path / "masked.mp4"
    progress = []
    res = mask_video_file(
        src,
        dst,
        [tuple(float(v) for v in rect)],
        detect_faces=False,
        detect_text=False,
        style="mosaic",
        block=12,
        padding=0,
        progress_cb=lambda d, t: progress.append((d, t)),
    )
    assert dst.exists()
    assert probe_video(dst).has_audio
    v = probe_video(dst)
    assert v.width == 256 and v.height == 144
    assert res["frames"] >= 17
    assert progress and progress[-1][0] == progress[-1][1]


def test_prune_dist_removes_rapidocr_bundled_models(tmp_path: Path) -> None:
    import importlib.util

    script = Path(__file__).resolve().parents[1] / "scripts" / "prune_dist.py"
    spec = importlib.util.spec_from_file_location("prune_dist_v011", script)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    inc = tmp_path / "dist" / "_internal"
    models = inc / "rapidocr_onnxruntime" / "models"
    models.mkdir(parents=True)
    (models / "ch_PP-OCRv4_det_infer.onnx").write_bytes(b"model")
    cfg = inc / "rapidocr_onnxruntime" / "config.yaml"
    cfg.write_text("Global:", encoding="utf-8")
    mod.prune(tmp_path / "dist")
    assert not models.exists()
    assert cfg.exists()


def test_mask_video_file_cancel(tmp_path: Path, sample_video) -> None:
    src, rect = sample_video
    dst = tmp_path / "cancelled.mp4"
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(CancelledError):
        mask_video_file(
            src,
            dst,
            [tuple(float(v) for v in rect)],
            detect_faces=False,
            detect_text=False,
            cancel_event=cancel,
        )
    assert not dst.exists()


def test_face_detector_instantiable() -> None:
    det = FaceDetector()
    assert det.backend() in ("yunet", "haar", "none")


# ---------------- 模型注册 / 工作流 / 界面 ----------------

def test_ocr_and_face_models_registered() -> None:
    from scripts.download_models import ALL_MODEL_KEYS, FEATURE_MODELS, model_info
    from app.engines.model_security import audit_model

    assert "rapidocr-v4" in ALL_MODEL_KEYS and "yunet-face" in ALL_MODEL_KEYS
    assert FEATURE_MODELS["ocr"] == ["rapidocr-v4"]
    assert FEATURE_MODELS["face"] == ["yunet-face"]
    assert "privacy" in FEATURE_MODELS
    assert model_info("rapidocr-v4")["category"] == "ocr"
    assert model_info("yunet-face")["category"] == "privacy"
    assert audit_model("rapidocr-v4", deep=False)["verdict"] == "passed"
    assert audit_model("yunet-face", deep=False)["verdict"] == "passed"


def test_batch_privacy_workflow(tmp_path: Path, sample_image, monkeypatch) -> None:
    from app.engines.batch import WORKFLOWS, run_workflow

    assert "privacy_mask" in WORKFLOWS
    assert WORKFLOWS["privacy_mask"]["param_kind"] == "none"
    import app.engines.privacy as privacy_mod

    seen = {}

    def fake_mask(src, dst, regions=None, **kw):
        seen.update(kw)
        Path(dst).write_bytes(b"masked")
        return {"regions": [(1, 1, 5, 5)]}

    monkeypatch.setattr(privacy_mod, "mask_image_file", fake_mask)
    src, _ = sample_image
    outs = run_workflow(src, "privacy_mask", {}, output_dir=tmp_path)
    assert outs and Path(outs[0]).exists() and Path(outs[0]).name.endswith("_privacy.jpg")
    assert seen["detect_faces"] is True and seen["detect_text"] is True
    assert seen["style"] == "mosaic" and seen["block"] == 16 and seen["padding"] == 4


def test_group_functions_include_privacy() -> None:
    from app.engines.group import GROUP_FUNCTIONS

    assert "privacy_mask" in GROUP_FUNCTIONS and GROUP_FUNCTIONS["privacy_mask"]["auto"] is True
    assert GROUP_FUNCTIONS["privacy_mask"]["workflow"] == "privacy_mask"
    assert "privacy" in GROUP_FUNCTIONS and GROUP_FUNCTIONS["privacy"]["page"] == 14


def test_ocr_dialog_selection(qtbot) -> None:
    from app.ui.ocr_dialog import OcrCandidateDialog

    cands = [
        WatermarkCandidate("水印一", 0.9, (10, 10, 60, 20), "角落短文本"),
        WatermarkCandidate("水印二", 0.8, (10, 40, 60, 20), "边角文本"),
    ]
    dlg = OcrCandidateDialog(cands)
    qtbot.addWidget(dlg)
    assert dlg.list_widget.count() == 2
    assert dlg.list_widget.item(0).checkState() == Qt.CheckState.Checked
    dlg.list_widget.item(1).setCheckState(Qt.CheckState.Unchecked)
    sel = dlg.selected_candidates()
    assert [c.text for c in sel] == ["水印一"]


def test_privacy_page_preview_and_export_flow(qtbot, tmp_path: Path, sample_image, monkeypatch) -> None:
    from app.ui.pages import privacy_page as pp_mod
    from app.ui.pages.privacy_page import PrivacyPage

    page = PrivacyPage()
    qtbot.addWidget(page)
    monkeypatch.setattr(pp_mod, "ensure_model_ready", lambda *a, **k: "ok")
    src, (rx, ry, rw, rh) = sample_image
    assert not page.preview_btn.isEnabled()
    page.load_path(str(src))
    assert page.original_frame is not None
    assert page.preview_btn.isEnabled()
    assert page.compare_btn.isEnabled() is False

    page.face_check.setChecked(False)
    page.text_check.setChecked(False)
    page.manual_edit.setText(f"{rx},{ry},{rw},{rh}")
    assert page.preview_btn.isEnabled()
    qtbot.mouseClick(page.preview_btn, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: not page._busy and page._worker is None, timeout=30000)
    assert page.preview_result is not None and page.preview_result.shape == page.original_frame.shape
    assert page.compare_btn.isEnabled()

    page.style_combo.setCurrentIndex(page.style_combo.findData("blur"))
    page._sync_style_controls()
    assert page.block_spin.isEnabled() is False and page.radius_spin.isEnabled() is True


def test_main_window_apply_ocr_regions_to_image_and_video(qtbot, sample_image, sample_video, monkeypatch) -> None:
    from app.ui.main_window import MainWindow

    window = MainWindow()
    qtbot.addWidget(window)
    window.show()
    window.load_path(str(sample_image[0]))
    window._apply_detected_regions([(10, 10, 40, 30)])
    assert window.canvas.mask is not None
    assert int(window.canvas.mask[20, 20]) == 255
    assert window.preview_btn.isEnabled()

    window.load_path(str(sample_video[0]))
    assert window.moving_check.isHidden() is False
    window._apply_detected_regions([(5, 5, 20, 20)])
    assert any(r[0] >= 0 for r in window.canvas.regions)
    window.close()