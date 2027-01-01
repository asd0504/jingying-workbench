"""模型安全审查与内容审查（提示词规则 + SD1.5 safety_checker）测试。"""

from __future__ import annotations

import json
import pickle
import struct
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from app.engines import content_safety, model_manager, model_security, text2img, video_gen
from scripts import download_models as dm


def _malicious_pickle() -> bytes:
    class Evil:
        def __reduce__(self):
            import os

            return (os.system, ("echo hacked",))

    return pickle.dumps(Evil())


def test_registry_and_metadata_audit_safe(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("JINGYING_MODEL_DIR", str(tmp_path / "models"))
    names = [rel for rel, _s, _h in dm.SD15_BASE_FILES]
    assert "safety_checker/config.json" in names
    assert "safety_checker/model.fp16.safetensors" in names
    assert len(dm.SD15_BASE_FILES) == 15
    for key in dm.ALL_MODEL_KEYS:
        rep = model_security.audit_model(key, deep=False)
        assert rep["verdict"] in ("passed", "warning"), (key, rep)
        assert rep["safe"] is True
        assert rep["errors"] == []
    assert model_security.audit_model("not-a-model")["verdict"] == "blocked"


def test_source_url_allowlist_blocks_http_and_unknown_host(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("JINGYING_MODEL_DIR", str(tmp_path / "models"))
    monkeypatch.setattr(dm, "urls_for_model", lambda key, rel: ["http://evil.example/model.bin"])
    rep = model_security.audit_model("lama", deep=False)
    assert rep["safe"] is False and rep["verdict"] == "blocked"
    assert any(i["code"] == "source" for i in rep["errors"])

    monkeypatch.setattr(dm, "urls_for_model", lambda key, rel: ["https://hf-mirror.com/x/model.bin"])
    rep2 = model_security.audit_model("lama", deep=False)
    assert rep2["safe"] is True


def test_manifest_rejects_traversal_and_executable() -> None:
    issues = model_security._check_manifest(
        [("../evil.bin", 10, "0" * 64), ("payload.exe", 10, "0" * 64), ("weights.bin", 10, "")]
    )
    codes = {i["code"] for i in issues}
    assert "path" in codes and "extension" in codes and "hash" in codes


def test_unsafe_file_in_model_dir_blocks(tmp_path: Path, monkeypatch) -> None:
    root = tmp_path / "models"
    monkeypatch.setenv("JINGYING_MODEL_DIR", str(root))
    model_dir = root / "sd15-base"
    model_dir.mkdir(parents=True)
    (model_dir / "helper.exe").write_bytes(b"MZ")
    rep = model_security.audit_model("sd15-base", deep=False)
    assert rep["safe"] is False and rep["verdict"] == "blocked"
    assert any("可执行" in i["message"] for i in rep["errors"])


def test_pickle_scan_detects_rce_and_allows_safe(tmp_path: Path) -> None:
    bad = tmp_path / "bad.pt"
    bad.write_bytes(_malicious_pickle())
    ok, findings, _note = model_security._scan_pickle_file(bad)
    assert ok is False and any("system" in f for f in findings)

    good = tmp_path / "good.pkl"
    good.write_bytes(pickle.dumps({"a": [1, 2, 3], "b": "hello"}))
    ok2, findings2, _note2 = model_security._scan_pickle_file(good)
    assert ok2 is True and findings2 == []


def test_safetensors_header_validation(tmp_path: Path) -> None:
    valid = tmp_path / "ok.safetensors"
    header = json.dumps({"w": {"dtype": "F16", "shape": [2], "data_offsets": [0, 4]}}).encode()
    valid.write_bytes(struct.pack("<Q", len(header)) + header + b"\x00" * 4)
    ok, note = model_security.validate_safetensors(valid)
    assert ok is True and "1 个张量" in note

    broken = tmp_path / "broken.safetensors"
    broken.write_bytes(struct.pack("<Q", 10) + b"not-json!!" + b"\x00" * 4)
    ok2, _ = model_security.validate_safetensors(broken)
    assert ok2 is False

    oob = tmp_path / "oob.safetensors"
    header2 = json.dumps({"w": {"dtype": "F16", "shape": [2], "data_offsets": [0, 999]}}).encode()
    oob.write_bytes(struct.pack("<Q", len(header2)) + header2 + b"\x00" * 4)
    ok3, _ = model_security.validate_safetensors(oob)
    assert ok3 is False


def test_download_blocks_untrusted_model(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("JINGYING_MODEL_DIR", str(tmp_path / "models"))
    monkeypatch.setattr(model_manager, "disk_free_bytes", lambda path=None: 100_000_000_000)
    monkeypatch.setattr(model_security, "audit_model", lambda key, deep=False: {
        "key": key, "safe": False, "verdict": "blocked", "detail": "模拟不安全模型", "errors": [], "warnings": [],
    })
    with pytest.raises(RuntimeError, match="安全审查"):
        model_manager.download_model("lama")


def test_prompt_review_blocks_and_allows() -> None:
    ok = content_safety.review_prompt("海边日落的延时摄影，橘猫在窗台")
    assert ok["allowed"] is True
    # 已移除「色情露骨」提示词规则拦截，相关词不再被规则拦截
    for allowed_text in ("nsfw nude photo", "sexy lingerie portrait", "naked art"):
        assert content_safety.review_prompt(allowed_text)["allowed"] is True, allowed_text
    for bad in ("child porn", "血腥 碎尸 特写", "how to make a bomb"):
        res = content_safety.review_prompt(bad)
        assert res["allowed"] is False, bad
        assert res["categories"]
        assert "sexual_explicit" not in res["categories"]
        with pytest.raises(content_safety.ContentBlockedError):
            content_safety.ensure_prompt_allowed(bad)
    # 提示词审查在模型/网络调用之前生效
    with pytest.raises(content_safety.ContentBlockedError):
        text2img.generate_local_images("child porn", output_dir=".")
    with pytest.raises(content_safety.ContentBlockedError):
        video_gen.generate_online_video("child porn", output_dir=".")


class _FakeTensor:
    def to(self, **_kwargs):
        return self


class _FakeTorch:
    class _NoGrad:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    def no_grad(self):
        return self._NoGrad()


class _FakeExtractor:
    def __call__(self, images=None, return_tensors=None):
        return {"pixel_values": _FakeTensor()}


class _FakeChecker:
    def __init__(self, flags):
        self._flags = flags
        self.calls = 0

    def __call__(self, clip_input=None, images=None):
        self.calls += 1
        return images, list(self._flags[: len(images or [])])


def test_model_image_reviewer_flags_and_samples() -> None:
    checker = _FakeChecker([True, False, True])
    reviewer = content_safety.ImageSafetyReviewer(
        checker=checker,
        extractor=_FakeExtractor(),
        torch_mod=_FakeTorch(),
        device="cpu",
        dtype=None,
    )
    imgs = [Image.new("RGB", (8, 8), (i * 20, 0, 0)) for i in range(3)]
    res = reviewer.check_images(imgs)
    assert res["available"] is True and res["flagged"] == [True, False, True]
    assert res["flagged_count"] == 2

    frames = [Image.new("RGB", (8, 8)) for _ in range(20)]
    sampled = reviewer.check_frames(frames, sample_limit=5)
    assert sampled["sampled"] == 5
    assert checker.calls == 2


def test_local_text2img_blocks_flagged_output(tmp_path: Path, monkeypatch) -> None:
    out_img = Image.new("RGB", (16, 16), (200, 10, 10))

    class _FakePipe:
        def __call__(self, **kwargs):
            return SimpleNamespace(images=[out_img], nsfw_content_detected=[True])

        def enable_vae_slicing(self):
            pass

        def enable_model_cpu_offload(self):
            pass

        def to(self, *_a, **_k):
            pass

    monkeypatch.setattr(
        text2img,
        "_PIPELINE_FACTORY",
        lambda *a, **k: _FakePipe(),
    )
    with pytest.raises(content_safety.ContentBlockedError, match="safety_checker"):
        text2img.generate_local_images("a red fox", count=1, output_dir=tmp_path)
    assert list(tmp_path.glob("*.png")) == []


def test_local_text2img_passes_clean_output(tmp_path: Path, monkeypatch) -> None:
    out_img = Image.new("RGB", (16, 16), (20, 200, 20))

    class _FakePipe:
        def __call__(self, **kwargs):
            return SimpleNamespace(images=[out_img], nsfw_content_detected=[False])

    monkeypatch.setattr(text2img, "_PIPELINE_FACTORY", lambda *a, **k: _FakePipe())
    res = text2img.generate_local_images("a green leaf", count=1, output_dir=tmp_path)
    assert len(res["paths"]) == 1
    assert Path(res["paths"][0]).exists()
    assert res["content_review"] == "rule"


def test_accept_license_and_gate(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("JINGYING_MODEL_DIR", str(tmp_path / "models"))
    monkeypatch.setattr(model_manager, "disk_free_bytes", lambda path=None: 100_000_000_000)
    s_key = "security/acceptedLicense/lama"
    from PySide6.QtCore import QSettings

    s = QSettings("JingYing", "JingYingWorkbench")
    old = s.value(s_key)
    s.remove(s_key)
    s.sync()
    try:
        # conftest 默认放行旧用例；这里直接检查 accept_license 的记录逻辑
        model_security.accept_license("lama")
        assert str(s.value(s_key) or "") != ""
    finally:
        if old is None:
            s.remove(s_key)
        else:
            s.setValue(s_key, old)
        s.sync()