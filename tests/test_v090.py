from __future__ import annotations

import sys
from pathlib import Path

import pytest

from app.engines import chat, deploy, github_integration as gh, model_catalog
from app.runtime import gpu_profile, housekeeping
from app.runtime.gpu_profile import PROFILES, VRAM_TIERS, VRAM_ORDER, classify_gpu, gpu_matrix, vram_tier_for


# ---------------- GPU 4–24GB ----------------
@pytest.mark.parametrize(
    "name,vram,expected",
    [
        ("NVIDIA GeForce RTX 3050 Laptop GPU", 4.0, "v4"),
        ("NVIDIA GeForce RTX 4050 Laptop GPU", 6.0, "v6"),
        ("NVIDIA GeForce RTX 5060", 8.0, "v8"),
        ("NVIDIA GeForce RTX 5060 Laptop GPU", 8.0, "v8"),
        ("NVIDIA GeForce RTX 3060", 12.0, "v12"),
        ("NVIDIA GeForce RTX 4080", 16.0, "v16"),
        ("NVIDIA GeForce RTX 4090", 24.0, "v24"),
    ],
)
def test_gpu_tiers_cover_nvidia_4_to_24gb(name, vram, expected) -> None:
    info = classify_gpu(name, vram, cuda=True)
    assert info["vram_tier"] == expected
    assert info["vram_gb"] == vram
    assert info["recommended_catalog"]["image"]
    assert info["recommended_catalog"]["video"]
    assert info["recommended_catalog"]["chat"]
    assert info["supports_sdxl"] == (vram >= 7.5)


def test_gpu_matrix_has_six_tiers_in_order() -> None:
    rows = gpu_matrix()
    assert [r["key"] for r in rows] == VRAM_ORDER
    assert len(rows) == 6
    assert set(VRAM_TIERS) == set(VRAM_ORDER)
    # 旧版三档仍然保留
    assert set(PROFILES) == {"low", "mid", "high"}
    assert vram_tier_for(24, True) == "v24"
    assert vram_tier_for(0, False) == "v4"


def test_active_profile_accepts_vram_override(monkeypatch) -> None:
    monkeypatch.setenv(gpu_profile.ENV_PROFILE, "v24")
    p = gpu_profile.active_profile(refresh=True)
    assert p["vram_tier"] == "v24" and p["forced"] is True
    assert p["outfit_max_side"] == VRAM_TIERS["v24"]["outfit_max_side"]
    monkeypatch.setenv(gpu_profile.ENV_PROFILE, "v12")
    p2 = gpu_profile.active_profile(refresh=True)
    assert p2["vram_tier"] == "v12" and "12GB" in p2["vram_label"]


# ---------------- 模型目录 / 外部后端 ----------------
def test_model_catalog_coverage_and_recommendations() -> None:
    models = model_catalog.all_models()
    assert len(models) >= 25
    for tier in VRAM_ORDER:
        rec = model_catalog.recommendations({"vram_tier": tier})
        assert all(cat in rec for cat in ("image", "video", "upscale", "restore", "chat"))
    low = model_catalog.recommendations({"vram_tier": "v4"})
    ids_low = {m["id"] for cat in low.values() for m in cat}
    assert "lama" in ids_low and "sd15" in ids_low and "qwen3-4b" in ids_low
    assert "wan22-14b" not in ids_low and "qwen3.8-27b" not in ids_low
    high = model_catalog.recommendations({"vram_tier": "v24"})
    ids_high = {m["id"] for cat in high.values() for m in cat}
    assert {"wan22-14b", "qwen-image-2.1", "qwen3.8-27b", "seedvr2-3b"} <= ids_high
    cov = model_catalog.coverage_summary()
    assert len(cov) == 6 and all(c["count"] > 0 for c in cov)


def test_deploy_backend_detection(monkeypatch, tmp_path: Path) -> None:
    class Resp:
        status_code = 200

        @staticmethod
        def json():
            return {"models": [{"name": "qwen3:4b"}, {"name": "qwen3.5:9b"}]}

    monkeypatch.setattr(deploy.httpx, "get", lambda *a, **k: Resp())
    st = deploy.detect_ollama(timeout=0.1)
    assert st["running"] is True
    assert "qwen3:4b" in st["models"]
    assert "2 个" in st["detail"]
    monkeypatch.setenv("JINGYING_SD_CPP_EXE", str(tmp_path / "sd.exe"))
    (tmp_path / "sd.exe").write_bytes(b"fake")
    assert deploy.detect_sd_cpp()["installed"] is True
    plan = deploy.deployment_plan({"name": "RTX 5060", "vram_gb": 8.0, "vram_tier": "v8", "vram_label": "8GB 档", "vram_range": "7.5–10.5 GB", "cuda": True})
    assert plan["profile"]["vram_tier"] == "v8"
    assert plan["recommendations"]["image"]
    assert any("不会自动下载" in x for x in [plan["note"]])


# ---------------- 对话助手 ----------------
def test_chat_messages_and_local_ollama(monkeypatch) -> None:
    assert chat.normalize_provider("ollama") == "local"
    msgs = chat.build_messages([{"role": "user", "content": "你好"}, {"role": "assistant", "content": "在"}], "继续")
    assert msgs[0]["role"] == "system"
    assert [m["role"] for m in msgs] == ["system", "user", "assistant", "user"]

    captured = {}

    class Resp:
        status_code = 200
        text = ""

        @staticmethod
        def json():
            return {"choices": [{"message": {"content": "这是本地回复"}}]}

    def fake_post(url, headers=None, json=None, timeout=None):
        captured["url"] = url
        captured["json"] = json
        captured["headers"] = headers or {}
        return Resp()

    monkeypatch.setattr(chat.httpx, "post", fake_post)
    out = chat.send_chat("local", msgs, base_url="http://127.0.0.1:11434/v1", model="qwen3:4b")
    assert out == "这是本地回复"
    assert captured["url"] == "http://127.0.0.1:11434/v1/chat/completions"
    assert "Authorization" not in captured["headers"]
    assert captured["json"]["model"] == "qwen3:4b"


def test_chat_online_requires_key(monkeypatch) -> None:
    monkeypatch.setattr(chat.api_settings, "get_api_key", lambda: "")
    with pytest.raises(ValueError, match="API Key"):
        chat.send_chat("online", [{"role": "user", "content": "hi"}], base_url="https://example.com/v1", model="demo")


def test_chat_list_models_local(monkeypatch) -> None:
    class Resp:
        status_code = 200

        @staticmethod
        def json():
            return {"data": [{"id": "qwen3:4b"}, {"id": "qwen3.5:9b"}]}

    monkeypatch.setattr(chat.httpx, "get", lambda *a, **k: Resp())
    names = chat.list_models("local", base_url="http://127.0.0.1:11434/v1")
    assert names == ["qwen3:4b", "qwen3.5:9b"]


def test_save_chat_settings_rejects_insecure_remote() -> None:
    with pytest.raises(ValueError):
        chat.save_chat_settings("online", "http://example.com/v1", "demo")
    saved = chat.save_chat_settings("local", "http://127.0.0.1:11434/v1", "qwen3:4b")
    assert saved["provider"] == "local"


# ---------------- GitHub ----------------
@pytest.mark.parametrize(
    "source,expected",
    [
        ("github:owner/repo", ("owner", "repo")),
        ("https://github.com/owner/repo", ("owner", "repo")),
        ("https://github.com/owner/repo.git", ("owner", "repo")),
        ("owner/repo/", ("owner", "repo")),
    ],
)
def test_parse_repo_source(source, expected) -> None:
    assert gh.parse_repo_source(source) == expected
    with pytest.raises(ValueError):
        gh.parse_repo_source("not-a-repo")


def test_github_device_flow(monkeypatch) -> None:
    calls = []

    class Resp:
        def __init__(self, payload, status=200):
            self._payload = payload
            self.status_code = status
            self.text = str(payload)

        def json(self):
            return self._payload

    def fake_post(url, data=None, headers=None, timeout=None):
        calls.append((url, dict(data or {})))
        if url == gh.DEVICE_CODE_URL:
            return Resp({"device_code": "dev123", "user_code": "ABCD-1234", "verification_uri": "https://github.com/login/device", "expires_in": 900, "interval": 1})
        return Resp({"access_token": "gho_test_token", "token_type": "bearer", "scope": "read:user"})

    monkeypatch.setattr(gh.httpx, "post", fake_post)
    flow = gh.start_device_flow("cid_test", scope="read:user")
    assert flow["user_code"] == "ABCD-1234"
    token = gh.poll_device_token("cid_test", "dev123")
    assert token["access_token"] == "gho_test_token"
    assert "device_code" in calls[1][1] and "grant_type" in calls[1][1]


def test_github_poll_pending_slow_down_denied(monkeypatch) -> None:
    def make(payload):
        class Resp:
            status_code = 200
            text = str(payload)
            @staticmethod
            def json():
                return payload
        return Resp()

    for payload, exc in [
        ({"error": "authorization_pending"}, gh.DeviceFlowPending),
        ({"error": "slow_down"}, gh.DeviceFlowSlowDown),
        ({"error": "access_denied"}, gh.DeviceFlowDenied),
    ]:
        monkeypatch.setattr(gh.httpx, "post", lambda *a, _p=payload, **k: make(_p))
        with pytest.raises(exc):
            gh.poll_device_token("cid", "dev")


def test_github_wait_for_token_and_release(monkeypatch) -> None:
    seq = [gh.DeviceFlowPending("pending"), gh.DeviceFlowPending("pending"), {"access_token": "tok"}]
    sleeps = []

    def fake_poll(cid, code):
        item = seq.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    token = gh.wait_for_token("cid", {"device_code": "dev", "interval": 1, "expires_in": 30}, poll_fn=fake_poll, sleep_fn=sleeps.append)
    assert token == "tok" and sleeps == [1, 1]

    def fake_api(path, token=None, method="GET", json_body=None, timeout=20.0):
        assert path == "/repos/owner/repo/releases/latest"
        return {
            "tag_name": "v0.9.0", "name": "v0.9.0", "body": "notes", "html_url": "https://github.com/owner/repo/releases/tag/v0.9.0",
            "assets": [
                {"name": "files.zip", "size": 10, "browser_download_url": "https://github.com/owner/repo/releases/download/v0.9.0/files.zip"},
                {"name": "latest.json", "size": 100, "browser_download_url": "https://github.com/owner/repo/releases/download/v0.9.0/latest.json"},
            ],
        }

    monkeypatch.setattr(gh, "api_request", fake_api)
    info = gh.release_summary("github:owner/repo")
    assert info["version"] == "0.9.0" and len(info["assets"]) == 2
    assert gh.resolve_update_source("github:owner/repo").endswith("/latest.json")
    assert gh.resolve_update_source("https://example.com/latest.json") == "https://example.com/latest.json"
    assert gh.mask_token("gho_abcdefgh1234").startswith("gho_") and "****" in gh.mask_token("gho_abcdefgh1234")
    monkeypatch.setenv(gh.ENV_TOKEN, "envtoken")
    assert gh.get_token() == "envtoken"


# ---------------- 性能 / 磁盘 ----------------
def test_housekeeping_cleanup_safe(monkeypatch, tmp_path: Path) -> None:
    data = tmp_path / "data"
    models = tmp_path / "models"
    monkeypatch.setenv("JINGYING_DATA_DIR", str(data))
    monkeypatch.setenv("JINGYING_MODEL_DIR", str(models))
    (data / "updates" / "old").mkdir(parents=True)
    (data / "updates" / "old" / "a.bin").write_bytes(b"x" * 1024)
    (data / "backups" / "old").mkdir(parents=True)
    (data / "backups" / "old" / "b.bin").write_bytes(b"y" * 2048)
    (models / "real").mkdir(parents=True)
    (models / "real" / "weight.safetensors").write_bytes(b"keep")
    (models / "partial.part").write_bytes(b"z" * 512)
    rep = housekeeping.storage_report()
    assert rep["sizes"]["models"] >= 512 + 4
    res = housekeeping.cleanup_cache()
    assert res["removed_count"] == 3
    assert res["freed_bytes"] >= 1024 + 2048 + 512
    assert (models / "real" / "weight.safetensors").exists()
    assert not (data / "updates" / "old").exists()
    assert not (models / "partial.part").exists()


def test_prune_dist_keeps_needed_files(tmp_path: Path) -> None:
    import importlib.util

    script = Path(__file__).resolve().parents[1] / "scripts" / "prune_dist.py"
    spec = importlib.util.spec_from_file_location("prune_dist", script)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    root = tmp_path / "dist"
    inc = root / "_internal"
    (inc / "torch" / "include").mkdir(parents=True)
    (inc / "torch" / "include" / "a.h").write_text("h")
    (inc / "torch" / "__pycache__").mkdir(parents=True)
    (inc / "torch" / "__pycache__" / "x.pyc").write_bytes(b"1")
    (inc / "a.pdb").write_bytes(b"2")
    (inc / "a.lib").write_bytes(b"3")
    (inc / "needed.dll").write_bytes(b"keep")
    (inc / "app.py").write_text("print(1)")
    res = mod.prune(root)
    assert res["saved_bytes"] > 0
    assert (inc / "needed.dll").exists() and (inc / "app.py").exists()
    assert not (inc / "torch" / "include").exists()
    assert not (inc / "a.pdb").exists() and not (inc / "a.lib").exists()


def test_sd_cpp_external_backend_adapter(monkeypatch, tmp_path: Path) -> None:
    from app.engines import sd_cpp

    exe = tmp_path / "sd.exe"
    exe.write_bytes(b"fake")
    model = tmp_path / "z-image.gguf"
    model.write_bytes(b"fake")
    monkeypatch.setenv("JINGYING_SD_CPP_EXE", str(exe))
    cmd = sd_cpp.build_command(exe=str(exe), model=str(model), prompt="a cat", negative_prompt="blurry", width=512, height=768, steps=4, seed=7, output=str(tmp_path / "out.png"))
    assert cmd[0] == str(exe) and "-m" in cmd and "-p" in cmd and "-W" in cmd
    assert cmd[cmd.index("-n") + 1] == "blurry"
    assert cmd[cmd.index("--seed") + 1] == "7"

    captured = {}

    def fake_run(args, **kwargs):
        captured["args"] = args
        out = Path(args[args.index("-o") + 1])
        out.write_bytes(b"\x89PNG\r\n\x1a\nfake")

        class P:
            returncode = 0
            stdout = ""
            stderr = ""
        return P()

    monkeypatch.setattr(sd_cpp.subprocess, "run", fake_run)
    res = sd_cpp.generate_image("a cat", model=str(model), output_dir=tmp_path / "out", width=512, height=768, steps=4, exe=str(exe))
    assert res["mode"] == "external_sd_cpp" and res["backend"] == "stable-diffusion.cpp"
    assert Path(res["paths"][0]).exists()
    assert "-o" in captured["args"]
    with pytest.raises(ValueError, match="不存在"):
        sd_cpp.generate_image("a cat", model=str(tmp_path / "missing.gguf"), output_dir=tmp_path / "out", exe=str(exe))


# ---------------- 界面 ----------------
def test_chat_and_deploy_pages_construct(qtbot, monkeypatch) -> None:
    from app.ui.pages.chat_page import ChatPage
    from app.ui.pages.deploy_page import DeployPage

    monkeypatch.setenv("JINGYING_OLLAMA_URL", "http://127.0.0.1:9")
    cp = ChatPage()
    qtbot.addWidget(cp)
    assert cp.provider == "local" and len(cp.quick_buttons) == 4
    cp.provider = "online"
    cp._apply_provider("online")
    assert cp.provider == "online" and cp.online_btn.isChecked()
    cp.input_edit.setPlainText("hello")
    cp._on_clear()
    assert cp.history == []

    dp = DeployPage()
    qtbot.addWidget(dp)
    assert "4GB" in dp.matrix_label.text() and "24GB" in dp.matrix_label.text()
    assert "当前档位推荐" not in dp.recommend_label.text()
    assert len(dp.backend_status_labels) == 3
    assert "不会自动下载" in dp.steps_label.text() or "不自动下载" in dp.steps_label.text()