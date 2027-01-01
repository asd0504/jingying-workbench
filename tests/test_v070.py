"""v0.7.0 测试：显卡档位 / 多模型按需下载 / 模型目录 / 通用应用内更新与回滚。"""

from __future__ import annotations

import json
import os
import shutil
import threading
from pathlib import Path

import pytest

from app.engines import model_manager
from app.engines.common import CancelledError
from app.runtime import paths as runtime_paths
from app.runtime import updater
from app.runtime.gpu_profile import PROFILES, classify_gpu
from scripts import download_models as dm


# ---------------- 显卡档位 ----------------

def test_gpu_classify_target_cards() -> None:
    r5060 = classify_gpu("NVIDIA GeForce RTX 5060", 8.0, True)
    assert r5060["tier"] == "high" and r5060["supports_sdxl"] is True
    assert r5060["lama_max_side"] == PROFILES["high"]["lama_max_side"] == 1280
    assert "5060 桌面端" in r5060["detected"]

    l5060 = classify_gpu("NVIDIA GeForce RTX 5060 Laptop GPU", 8.0, True)
    assert l5060["tier"] == "high" and l5060["detected"] == "RTX 5060 Laptop"

    l3050_4 = classify_gpu("NVIDIA GeForce RTX 3050 Laptop GPU", 4.0, True)
    assert l3050_4["tier"] == "low" and l3050_4["supports_sdxl"] is False
    assert l3050_4["outfit_max_side"] == 512
    assert "3050 Laptop" in l3050_4["detected"]

    l3050_6 = classify_gpu("NVIDIA GeForce RTX 3050 Laptop GPU", 6.0, True)
    assert l3050_6["tier"] == "mid" and l3050_6["outfit_max_side"] == 640

    cpu = classify_gpu("CPU", 0.0, False)
    assert cpu["tier"] == "low" and cpu["cuda"] is False and cpu["supports_sdxl"] is False


def test_gpu_profile_env_override(monkeypatch) -> None:
    from app.runtime.gpu_profile import active_profile

    monkeypatch.setenv("JINGYING_GPU_PROFILE", "low")
    p = active_profile()
    assert p["tier"] == "low" and p["forced"] is True
    monkeypatch.setenv("JINGYING_GPU_PROFILE", "high")
    p = active_profile()
    assert p["tier"] == "high" and p["outfit_max_side"] == 768
    monkeypatch.setenv("JINGYING_GPU_PROFILE", "auto")
    assert active_profile()["forced"] is False


# ---------------- 模型注册表与按需下载 ----------------

def test_model_registry_and_optional_download(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("JINGYING_MODEL_DIR", str(tmp_path / "models"))
    monkeypatch.delenv("JINGYING_LAMA_PATH", raising=False)
    monkeypatch.delenv("JINGYING_SD15_DIR", raising=False)
    monkeypatch.delenv("JINGYING_OUTFIT_MODEL", raising=False)
    statuses = {s["key"]: s for s in model_manager.model_status_all(deep=False)}
    assert set(statuses) == set(dm.ALL_MODEL_KEYS)
    assert set(dm.OUTFIT_MODEL_KEYS) == {"sd15-inpaint", "realisticvision-inpaint", "sdxl-inpaint"}
    assert statuses["lcm-lora-sdv1-5"]["optional"] is True
    assert statuses["lcm-lora-sdv1-5"]["size"] == 134621556
    assert statuses["realisticvision-inpaint"]["size"] > 2_000_000_000
    assert statuses["sdxl-inpaint"]["size"] > 6_000_000_000
    assert statuses["sdxl-inpaint"]["min_tier"] == "high"
    # 可选模型默认缺失，不会被自动创建或下载
    assert not (tmp_path / "models" / "lcm-lora-sdv1-5").exists()
    assert not (tmp_path / "models" / "sdxl-inpaint").exists()

    calls: list[Path] = []

    def fake_download_one(dest, size, sha, urls, *, force, check_only, progress_cb=None, cancel_event=None):
        calls.append(Path(dest))
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"x" * 16)
        if progress_cb:
            progress_cb(size // 2, size)
            progress_cb(size, size)
        return True

    monkeypatch.setattr(dm, "_download_one", fake_download_one)
    progress: list[tuple[int, int, str]] = []
    model_manager.download_model("lcm-lora-sdv1-5", progress_cb=lambda p, t, m: progress.append((p, t, m)))
    assert len(calls) == 1 and calls[0].name == "pytorch_lora_weights.safetensors"
    assert progress and progress[-1][0] == 100 and "LCM" in progress[-1][2] or "LCM-LoRA" in progress[-1][2]

    calls.clear()
    model_manager.download_model("realisticvision-inpaint")
    assert len(calls) == len(dm.RV_INPAINT_FILES)
    assert any(c.name == "diffusion_pytorch_model.safetensors" for c in calls)
    with pytest.raises(ValueError):
        model_manager.download_model("not-a-model")
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(CancelledError):
        model_manager.download_model("lcm-lora-sdv1-5", cancel_event=cancel)


def test_outfit_model_selection_and_dirs(tmp_path: Path, monkeypatch) -> None:
    from app.engines import outfit

    monkeypatch.setenv("JINGYING_MODEL_DIR", str(tmp_path / "models"))
    monkeypatch.delenv("JINGYING_SD15_DIR", raising=False)
    monkeypatch.setenv("JINGYING_OUTFIT_MODEL", "realisticvision-inpaint")
    assert outfit.active_model_key() == "realisticvision-inpaint"
    assert outfit.model_dir() == tmp_path / "models" / "realisticvision-inpaint"
    assert model_manager.model_path("sd15-inpaint") == tmp_path / "models" / "sd15-inpaint"
    assert len(outfit.missing_model_files()) == len(dm.RV_INPAINT_FILES)
    monkeypatch.setenv("JINGYING_OUTFIT_MODEL", "sd15-inpaint")
    assert len(outfit.missing_model_files()) == 13

    # 冻结版默认目录在用户目录（可用 JINGYING_DATA_DIR 指定），不写进安装目录
    monkeypatch.delenv("JINGYING_MODEL_DIR", raising=False)
    monkeypatch.delenv("JINGYING_OUTFIT_MODEL", raising=False)
    monkeypatch.setattr(runtime_paths, "is_frozen", lambda: True)
    monkeypatch.setenv("JINGYING_DATA_DIR", str(tmp_path / "appdata"))
    monkeypatch.setattr(runtime_paths, "_saved_model_dir", lambda: "")
    assert runtime_paths.models_dir() == tmp_path / "appdata" / "models"


def test_outfit_defaults_with_lcm_and_profile(tmp_path: Path, monkeypatch) -> None:
    from app.engines import outfit

    monkeypatch.setenv("JINGYING_MODEL_DIR", str(tmp_path / "models"))
    monkeypatch.setenv("JINGYING_OUTFIT_MODEL", "sd15-inpaint")
    monkeypatch.setenv("JINGYING_GPU_PROFILE", "low")
    d = outfit.outfit_defaults()
    assert d["steps"] == 18 and d["max_side"] == 512 and d["lcm"] is False
    monkeypatch.setattr(outfit, "lcm_ready", lambda: True)
    d = outfit.outfit_defaults()
    assert d["lcm"] is True and d["steps"] == 6 and d["guidance"] == 1.5


# ---------------- 应用内更新 ----------------

def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _make_update_fixture(tmp_path: Path):
    install = tmp_path / "install"
    _write(install / "JingYing.exe", "old-exe")
    _write(install / "_internal" / "a.txt", "old-a")
    _write(install / "_internal" / "same.txt", "same")
    _write(install / "old_only.txt", "to-delete")
    _write(install / "_internal" / "models" / "lama.pt", "model-not-in-manifest")
    local = updater.build_local_manifest(install, "0.7.0")
    assert all(not f["path"].startswith("_internal/models/") for f in local["files"])
    (install / updater.LOCAL_MANIFEST_NAME).write_text(
        json.dumps(local, ensure_ascii=False), encoding="utf-8"
    )

    release = tmp_path / "release_src"
    _write(release / "JingYing.exe", "new-exe")
    _write(release / "_internal" / "a.txt", "new-a")
    _write(release / "_internal" / "same.txt", "same")
    _write(release / "_internal" / "new.txt", "new-file")
    remote_local = updater.build_local_manifest(release, "0.8.0", notes="测试更新")
    remote_local["delete"] = ["old_only.txt"]

    pkg = tmp_path / "pkg"
    for f in remote_local["files"]:
        src = release / f["path"]
        dst = pkg / "files" / f["path"]
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
    remote = updater.build_remote_manifest(remote_local, notes="测试更新")
    (pkg / "latest.json").write_text(json.dumps(remote, ensure_ascii=False), encoding="utf-8")
    return install, pkg, remote


def test_update_check_plan_download_apply(tmp_path: Path) -> None:
    install, pkg, remote = _make_update_fixture(tmp_path)
    info = updater.check_for_update(pkg / "latest.json", "0.7.0")
    assert info["available"] is True and info["newer"] is True and info["remote_version"] == "0.8.0"
    assert info["kind"] == "local"
    same_ver = updater.check_for_update(pkg / "latest.json", "0.8.0")
    assert same_ver["available"] is False

    loaded = updater.load_manifest_from_source(pkg / "latest.json")
    plan = updater.plan_update(info["manifest"], install, loaded)
    assert {c["path"] for c in plan["changes"]} == {"JingYing.exe", "_internal/a.txt", "_internal/new.txt"}
    assert plan["unchanged"] == 1 and plan["deletes"] == ["old_only.txt"]
    assert all(c["source"].startswith(str(pkg)) for c in plan["changes"])

    staging = tmp_path / "staging"
    events: list[tuple[int, int, str]] = []
    updater.download_update(
        info["manifest"], plan, loaded, staging,
        progress_cb=lambda d, t, m: events.append((d, t, m)),
    )
    assert events and events[-1][0] == events[-1][1] == plan["total_bytes"]
    assert (staging / "files" / "_internal" / "new.txt").read_text(encoding="utf-8") == "new-file"
    assert (staging / updater.STAGED_MANIFEST_NAME).exists()

    res = updater.apply_staged_update(staging, install, info["manifest"])
    assert res["ok"] and res["updated"] == plan["change_count"] == 3
    assert (install / "_internal" / "a.txt").read_text(encoding="utf-8") == "new-a"
    assert (install / "_internal" / "new.txt").read_text(encoding="utf-8") == "new-file"
    assert not (install / "old_only.txt").exists()
    # 模型目录（不在清单中）不受更新影响
    assert (install / "_internal" / "models" / "lama.pt").read_text(encoding="utf-8") == "model-not-in-manifest"
    installed = json.loads((install / updater.LOCAL_MANIFEST_NAME).read_text(encoding="utf-8"))
    assert installed["version"] == "0.8.0"
    # 应用后再检查：已是最新的同一版本，无需重复更新
    plan2 = updater.plan_update(info["manifest"], install, loaded)
    assert plan2["change_count"] == 0 and plan2["deletes"] == []


def test_update_rollback_on_failure(tmp_path: Path, monkeypatch) -> None:
    install, pkg, remote = _make_update_fixture(tmp_path)
    loaded = updater.load_manifest_from_source(pkg / "latest.json")
    plan = updater.plan_update(remote, install, loaded)
    staging = tmp_path / "staging_rb"
    updater.download_update(remote, plan, loaded, staging)

    real_replace = os.replace
    counter = {"n": 0}

    def flaky_replace(src, dst):
        if str(dst).endswith((".txt", ".exe")) and ".part" not in str(dst):
            counter["n"] += 1
            if counter["n"] == 2:
                raise OSError("模拟磁盘写入失败")
        return real_replace(src, dst)

    monkeypatch.setattr(updater.os, "replace", flaky_replace)
    with pytest.raises(OSError):
        updater.apply_staged_update(staging, install, remote)
    monkeypatch.setattr(updater.os, "replace", real_replace)
    # 回滚后原文件恢复，本地清单仍是旧版本
    assert (install / "JingYing.exe").read_text(encoding="utf-8") == "old-exe"
    assert (install / "_internal" / "a.txt").read_text(encoding="utf-8") == "old-a"
    local = json.loads((install / updater.LOCAL_MANIFEST_NAME).read_text(encoding="utf-8"))
    assert local["version"] == "0.7.0"


def test_update_manifest_safety_and_compat(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        updater.validate_manifest({
            "schema": 1, "version": "9.9.9",
            "files": [{"path": "../evil.txt", "size": 1, "sha256": "a" * 64}],
        })
    with pytest.raises(ValueError):
        updater.validate_manifest({
            "schema": 1, "version": "9.9.9",
            "files": [{"path": "C:/evil.txt", "size": 1, "sha256": "a" * 64}],
        })
    # 最低兼容版本高于当前版本：提示需完整安装包
    install, pkg, remote = _make_update_fixture(tmp_path)
    remote["min_compatible_version"] = "0.7.5"
    (pkg / "latest.json").write_text(json.dumps(remote, ensure_ascii=False), encoding="utf-8")
    info = updater.check_for_update(pkg / "latest.json", "0.7.0")
    assert info["newer"] is True and info["compatible"] is False and info["available"] is False
    assert updater.compare_versions("0.10.0", "0.9.9") > 0


def test_build_update_manifest_script_outputs(tmp_path: Path) -> None:
    import subprocess
    import sys

    dist = tmp_path / "dist"
    _write(dist / "JingYing.exe", "fake")
    _write(dist / "_internal" / "models" / "x.pt", "skip")
    _write(dist / "file_manifest.json", "{}")
    local_out = dist / "file_manifest.json"
    remote_out = tmp_path / "release" / "latest.json"
    root = Path(__file__).resolve().parents[1]
    proc = subprocess.run(
        [
            sys.executable, str(root / "scripts" / "build_update_manifest.py"),
            "--dist", str(dist), "--version", "1.2.3", "--notes", "演示",
            "--local-out", str(local_out), "--remote-out", str(remote_out),
        ],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    assert proc.returncode == 0, proc.stderr
    local = json.loads(local_out.read_text(encoding="utf-8"))
    assert local["version"] == "1.2.3" and len(local["files"]) == 1 and local["files"][0]["path"] == "JingYing.exe"
    remote = json.loads(remote_out.read_text(encoding="utf-8"))
    assert remote["files"][0]["url"].startswith("files/") and remote["notes"] == "演示"


def test_settings_page_v070_sections(qtbot, tmp_path: Path, monkeypatch) -> None:
    from PySide6.QtWidgets import QApplication
    from app.ui.pages.settings_page import SettingsPage

    monkeypatch.setenv("JINGYING_MODEL_DIR", str(tmp_path / "models"))
    monkeypatch.delenv("JINGYING_UPDATE_URL", raising=False)
    page = SettingsPage()
    qtbot.addWidget(page)
    assert set(page._status_labels) == set(dm.ALL_MODEL_KEYS)
    assert "SDXL" in page.gpu_profile_label.text()
    assert page.update_install_btn.isEnabled() is False
    assert page.outfit_combo.findData("sdxl-inpaint") >= 0
    # 检查更新（本地清单），只读取不下载
    page.update_url_edit.setText("")
    page._on_check_update(silent=True)
    assert "请先填写" in page.update_status_label.text()
    page.deleteLater()
    QApplication.processEvents()