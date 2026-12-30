from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from app.engines.common import CancelledError
from app.engines.face_restore import (
    FFHQ_TEMPLATE,
    FaceLandmark,
    align_face,
    estimate_face_transform,
    paste_aligned_face,
    restore_image_array,
    restore_image_file,
)


def test_codeformer_registered_as_noncommercial_optional_model() -> None:
    from app.engines.model_security import audit_model
    from scripts.download_models import ALL_MODEL_KEYS, FEATURE_MODELS, model_info

    assert "codeformer-v010" in ALL_MODEL_KEYS
    assert FEATURE_MODELS["face_restore"] == ["codeformer-v010"]
    info = model_info("codeformer-v010")
    assert info["layout"] == "file"
    assert info["category"] == "face_restore"
    assert "非商用" in info["license"]
    assert info["size"] == 376_637_898

    report = audit_model("codeformer-v010", deep=False)
    assert report["safe"] is True
    assert report["verdict"] == "passed"


def test_face_alignment_maps_landmarks_to_ffhq_template() -> None:
    matrix = estimate_face_transform(FFHQ_TEMPLATE)
    points = FFHQ_TEMPLATE.reshape(-1, 1, 2)
    mapped = np.squeeze(cv2_transform(matrix, points))
    assert np.allclose(mapped, FFHQ_TEMPLATE, atol=2.0)

    image = np.zeros((640, 640, 3), dtype=np.uint8)
    aligned = align_face(image, matrix)
    assert aligned.shape == (512, 512, 3)


def cv2_transform(matrix, points):
    import cv2

    return cv2.transform(points, matrix)


def test_paste_aligned_face_feathers_center_but_keeps_corners() -> None:
    original = np.zeros((512, 512, 3), dtype=np.uint8)
    restored = np.full((512, 512, 3), 255, dtype=np.uint8)
    merged = paste_aligned_face(original, restored, np.eye(2, 3, dtype=np.float32))

    assert merged.shape == original.shape
    assert int(merged[270, 256].mean()) > 200
    assert int(merged[8, 8].mean()) < 20


class _FakeRestorer:
    def __init__(self, *_args, **_kwargs) -> None:
        self.calls = 0

    def restore_aligned(self, aligned: np.ndarray, fidelity: float = 0.5) -> np.ndarray:
        self.calls += 1
        assert 0.0 <= fidelity <= 1.0
        return aligned.copy()


def _fake_face() -> FaceLandmark:
    return FaceLandmark(
        box=(180, 120, 260, 320),
        landmarks=FFHQ_TEMPLATE.copy(),
        score=0.99,
    )


def test_restore_image_array_processes_each_face_and_reports_progress() -> None:
    image = np.zeros((512, 512, 3), dtype=np.uint8)
    events: list[tuple[int, int, str]] = []
    result, faces = restore_image_array(
        image,
        _FakeRestorer(),
        fidelity=0.4,
        face_detector=lambda _rgb: [_fake_face()],
        progress_cb=lambda i, n, msg: events.append((i, n, msg)),
    )
    assert result.shape == image.shape
    assert len(faces) == 1
    assert events[-1][:2] == (1, 1)


def test_restore_image_array_requires_face() -> None:
    with pytest.raises(ValueError, match="未检测到"):
        restore_image_array(
            np.zeros((64, 64, 3), dtype=np.uint8),
            _FakeRestorer(),
            face_detector=lambda _rgb: [],
        )


def test_restore_image_array_respects_cancel_event() -> None:
    class Cancel:
        def is_set(self) -> bool:
            return True

    with pytest.raises(CancelledError):
        restore_image_array(
            np.zeros((512, 512, 3), dtype=np.uint8),
            _FakeRestorer(),
            face_detector=lambda _rgb: [_fake_face()],
            cancel_event=Cancel(),
        )


def test_restore_image_file_roundtrip(tmp_path: Path, monkeypatch) -> None:
    src = tmp_path / "in.png"
    dst = tmp_path / "out.png"
    Image.fromarray(np.zeros((512, 512, 3), dtype=np.uint8), "RGB").save(src)
    weights = tmp_path / "codeformer.pth"
    weights.write_bytes(b"fake")

    import app.engines.face_restore as fr

    monkeypatch.setattr(fr, "CodeFormerRestorer", _FakeRestorer)
    monkeypatch.setattr(fr, "detect_face_landmarks", lambda _rgb: [_fake_face()])

    result = restore_image_file(src, dst, weights, fidelity=0.6)
    assert Path(result["output"]) == dst
    assert result["faces"] == 1
    assert "AI" in result["notice"]
    with Image.open(dst) as im:
        assert im.size == (512, 512)


def test_hd_page_face_mode_requires_authorization_and_image(qtbot) -> None:
    from app.ui.pages.hd_page import QuickHdPage

    page = QuickHdPage()
    qtbot.addWidget(page)
    page.input_path = "fake.png"
    page.kind = "image"
    page.src_size = (512, 512)

    index = page.mode_combo.findData("face")
    assert index >= 0
    page.mode_combo.setCurrentIndex(index)
    page.refresh_actions()
    assert not page.hd_btn.isEnabled()
    assert not page.face_consent_check.isHidden()

    page.face_consent_check.setChecked(True)
    page.refresh_actions()
    assert page.hd_btn.isEnabled()

    page.kind = "video"
    page.refresh_actions()
    assert not page.hd_btn.isEnabled()
