"""v0.14.0 模型部署 2.0（保守版）：Ollama 四态检测、按需拉取（确认/进度/取消）、部署清单、对话助手错误提示条与模型下拉联动。"""

from __future__ import annotations

import threading
from pathlib import Path

import pytest

from app.engines import chat, deploy
from app.engines.common import CancelledError


# ---------------- 引擎 ----------------
def test_detect_ollama_four_states(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.delenv("JINGYING_OLLAMA_EXE", raising=False)
    fake_exe = tmp_path / "ollama.exe"
    fake_exe.write_bytes(b"fake")

    monkeypatch.setattr(deploy, "_guess_executable", lambda name: "")
    monkeypatch.setattr(deploy, "_ollama_tags", lambda timeout=0.8: (False, [], "connection refused"))
    st = deploy.detect_ollama(timeout=0.1)
    assert st["state"] == "not_installed" and st["state_label"] == "未安装"
    assert st["installed"] is False and st["running"] is False
    assert st["checked_at"]

    monkeypatch.setattr(deploy, "_guess_executable", lambda name: str(fake_exe))
    st = deploy.detect_ollama(timeout=0.1)
    assert st["state"] == "installed_not_running" and st["state_label"] == "已安装未运行"
    assert st["installed"] is True and st["running"] is False

    monkeypatch.setattr(deploy, "_ollama_tags", lambda timeout=0.8: (True, [], ""))
    st = deploy.detect_ollama(timeout=0.1)
    assert st["state"] == "running_no_models" and st["state_label"] == "运行中（暂无模型）"

    monkeypatch.setattr(deploy, "_ollama_tags", lambda timeout=0.8: (True, ["qwen3:4b", "gemma3:latest"], ""))
    st = deploy.detect_ollama(timeout=0.1)
    assert st["state"] == "ready" and st["state_label"] == "就绪"
    assert st["models"] == ["qwen3:4b", "gemma3:latest"]


def test_normalize_and_match_ollama_tags() -> None:
    assert deploy.normalize_ollama_tag("qwen3:4b") == "qwen3:4b"
    assert deploy.normalize_ollama_tag("qwen3") == "qwen3:latest"
    assert deploy.is_model_installed("qwen3:4b", ["qwen3:4b"])
    assert deploy.is_model_installed("gemma3", ["gemma3:latest"])
    assert deploy.is_model_installed("GEMMA3:LATEST", ["gemma3:latest"])
    assert not deploy.is_model_installed("qwen3:4b", ["qwen3.5:9b"])
    assert not deploy.is_model_installed("", ["qwen3:4b"])


def test_recommended_ollama_models_marks_installed() -> None:
    prof = {"vram_tier": "v6", "vram_gb": 6.0, "name": "RTX 4050", "cuda": True}
    items = deploy.recommended_ollama_models(prof, installed_models=["qwen3:4b"])
    assert items, "6GB 档应有 Ollama 推荐模型"
    assert all(it["tag"] for it in items)
    by_tag = {it["tag"]: it for it in items}
    assert by_tag["qwen3:4b"]["installed"] is True
    assert by_tag["qwen3.5:4b"]["installed"] is False
    assert not deploy.recommended_ollama_models(prof, installed_models=[])[0]["installed"]


def test_pull_model_stream_progress_and_success(monkeypatch) -> None:
    class Resp:
        status_code = 200

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def iter_lines(self):
            import json

            for obj in (
                {"status": "pulling manifest"},
                {"status": "pulling abc", "total": 100, "completed": 25},
                {"status": "pulling abc", "total": 100, "completed": 100},
                {"status": "success"},
            ):
                yield json.dumps(obj)

    captured = {}

    def fake_stream(method, url, **kw):
        captured["method"] = method
        captured["url"] = url
        captured["json"] = kw.get("json")
        return Resp()

    monkeypatch.setattr(deploy.httpx, "stream", fake_stream)
    progress: list[tuple[int, str]] = []
    res = deploy.pull_model("qwen3:4b", progress_cb=lambda p, s: progress.append((p, s)))
    assert res["ok"] is True and res["tag"] == "qwen3:4b"
    assert captured["method"] == "POST" and captured["url"].endswith("/api/pull")
    assert captured["json"] == {"name": "qwen3:4b", "stream": True}
    assert (25, "pulling abc") in progress and (100, "success") in progress


def test_pull_model_cancel_and_error(monkeypatch) -> None:
    class RespLines:
        status_code = 200

        def __init__(self, lines):
            self._lines = lines

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def iter_lines(self):
            yield from self._lines

    import json

    cancel = threading.Event()

    def progress_cb(p, s):
        cancel.set()  # 第一段进度后请求取消

    monkeypatch.setattr(
        deploy.httpx, "stream",
        lambda *a, **k: RespLines([json.dumps({"status": "pulling", "total": 10, "completed": 1}), json.dumps({"status": "success"})]),
    )
    with pytest.raises(CancelledError):
        deploy.pull_model("qwen3:4b", progress_cb=progress_cb, cancel_event=cancel)

    # 已取消的 event 直接拒绝，不发请求
    called = {"n": 0}

    def should_not_call(*a, **k):
        called["n"] += 1
        return RespLines([])

    monkeypatch.setattr(deploy.httpx, "stream", should_not_call)
    with pytest.raises(CancelledError):
        deploy.pull_model("qwen3:4b", cancel_event=cancel)
    assert called["n"] == 0

    # 服务端 error 字段
    monkeypatch.setattr(
        deploy.httpx, "stream",
        lambda *a, **k: RespLines([json.dumps({"error": "model not found"})]),
    )
    with pytest.raises(RuntimeError, match="model not found"):
        deploy.pull_model("missing-model")


def test_start_ollama_cases(monkeypatch, tmp_path: Path) -> None:
    calls = []

    class FakeProc:
        pass

    exe = tmp_path / "ollama.exe"
    exe.write_bytes(b"fake")

    states = iter([
        {"running": False, "installed": True, "path": str(exe)},  # 初次检测：已安装未运行
        {"running": True, "installed": True, "path": str(exe)},   # 轮询：已启动
    ])
    monkeypatch.setattr(deploy, "detect_ollama", lambda timeout=0.8: next(states))
    monkeypatch.setattr(deploy.subprocess, "Popen", lambda args, **kw: calls.append(args) or FakeProc())
    res = deploy.start_ollama(timeout=1.0)
    assert res["ok"] is True and calls and calls[0][0] == str(exe) and calls[0][1] == "serve"

    monkeypatch.setattr(deploy, "detect_ollama", lambda timeout=0.8: {"running": False, "installed": True, "path": ""})
    res = deploy.start_ollama(timeout=0.5)
    assert res["ok"] is False and "未找到" in res["message"]

    monkeypatch.setattr(deploy, "detect_ollama", lambda timeout=0.8: {"running": True, "installed": True, "path": str(exe)})
    res = deploy.start_ollama(timeout=0.5)
    assert res["ok"] is True and "已在运行" in res["message"]


def test_install_command_text_and_diagnostic() -> None:
    txt = deploy.install_commands_text("qwen3:4b")
    assert "ollama serve" in txt and "ollama pull qwen3:4b" in txt and "安装包" not in txt
    assert deploy.pull_command("qwen3:4b") == "ollama pull qwen3:4b"
    with pytest.raises(ValueError):
        deploy.pull_command("")
    prof = {"detected": "NVIDIA RTX 4050 Laptop GPU", "name": "RTX 4050", "vram_gb": 6.0, "vram_tier": "v6", "cuda": True}
    statuses = [
        {"id": "ollama", "name": "Ollama", "installed": True, "running": True, "state_label": "就绪", "models": ["qwen3:4b"], "detail": "运行中 · 1 个本地模型"},
        {"id": "sd_cpp", "name": "stable-diffusion.cpp", "installed": False, "running": False, "detail": "未配置"},
    ]
    diag = deploy.diagnostic_summary(prof, statuses)
    assert "RTX 4050" in diag and "qwen3:4b" in diag and "stable-diffusion.cpp" in diag


# ---------------- 部署页 ----------------
def _fake_statuses(*, running=True, models=None, installed=True):
    models = list(models or [])
    state = "ready" if running and models else "running_no_models" if running else "installed_not_running" if installed else "not_installed"
    return [
        {
            "id": "ollama", "name": "Ollama", "installed": installed or running, "running": running,
            "path": "C:/fake/ollama.exe" if installed else "", "url": "http://127.0.0.1:11434",
            "models": models, "state": state, "state_label": deploy.OLLAMA_STATE_LABELS[state],
            "detail": "运行中 · 1 个本地模型" if running and models else "未检测到 Ollama",
            "checked_at": "2026-12-31 20:00:00", "error": "" if running else "refused",
        },
        {"id": "sd_cpp", "name": "stable-diffusion.cpp", "installed": False, "path": "", "detail": "未配置 stable-diffusion.cpp 路径"},
        {"id": "comfyui", "name": "ComfyUI", "installed": False, "running": False, "path": "", "url": "http://127.0.0.1:8188", "detail": "未配置 ComfyUI"},
    ]


def test_deploy_page_checklist_and_pull_flow(qtbot, monkeypatch) -> None:
    monkeypatch.setenv("JINGYING_OLLAMA_URL", "http://127.0.0.1:9")
    monkeypatch.setattr(deploy, "backend_status_all", lambda timeout=0.8: _fake_statuses(running=True, models=["qwen3:4b"]))
    monkeypatch.setattr(deploy.model_catalog, "recommendations", lambda prof: {
        "image": [], "video": [], "upscale": [], "restore": [],
        "chat": [deploy.model_catalog.model_by_id("qwen3-4b")],
    })
    from app.ui.pages.deploy_page import DeployPage

    dp = DeployPage()
    qtbot.addWidget(dp)
    assert "部署就绪清单" in dp.checklist_label.text()
    assert "✅ 2. 安装 Ollama" in dp.checklist_label.text()
    assert "已安装 qwen3:4b" in dp.checklist_label.text()
    assert "✓ 已安装" in dp.ollama_recommend_label.text()
    assert dp.pull_btn.isEnabled()
    assert "qwen3:4b" in [dp.pull_tag_combo.itemText(i) for i in range(dp.pull_tag_combo.count())]
    assert "不会自动下载" in dp.steps_label.text()

    captured = {}

    def fake_pull(tag, progress_cb=None, cancel_event=None, timeout=1800.0):
        captured["tag"] = tag
        if progress_cb:
            progress_cb(50, "pulling")
            progress_cb(100, "success")
        return {"ok": True, "tag": tag, "status": "success"}

    monkeypatch.setattr(deploy, "pull_model", fake_pull)
    assert dp.pull_model_tag("qwen3:4b", confirm=False) is True
    qtbot.waitUntil(lambda: not dp._busy, timeout=5000)
    assert captured["tag"] == "qwen3:4b"
    assert "拉取完成" in dp.status_label.text()


def test_deploy_page_confirm_no_does_not_pull(qtbot, monkeypatch) -> None:
    from PySide6.QtWidgets import QMessageBox

    monkeypatch.setenv("JINGYING_OLLAMA_URL", "http://127.0.0.1:9")
    monkeypatch.setattr(deploy, "backend_status_all", lambda timeout=0.8: _fake_statuses(running=True, models=[]))
    from app.ui.pages.deploy_page import DeployPage

    dp = DeployPage()
    qtbot.addWidget(dp)
    called = {"n": 0}
    monkeypatch.setattr(deploy, "pull_model", lambda *a, **k: called.__setitem__("n", called["n"] + 1))
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.No)
    assert dp.pull_model_tag("qwen3:4b", confirm=True) is False
    qtbot.wait(50)
    assert called["n"] == 0 and "已取消拉取" in dp.status_label.text()
    # 运行中但无模型：清单第 4 项未完成
    assert "⬜ 4. 拉取对话模型" in dp.checklist_label.text()


def test_deploy_page_not_running_disables_pull_and_start_enabled(qtbot, monkeypatch) -> None:
    monkeypatch.setenv("JINGYING_OLLAMA_URL", "http://127.0.0.1:9")
    monkeypatch.setattr(deploy, "backend_status_all", lambda timeout=0.8: _fake_statuses(running=False, installed=True, models=[]))
    from app.ui.pages.deploy_page import DeployPage

    dp = DeployPage()
    qtbot.addWidget(dp)
    assert dp.pull_btn.isEnabled() is False
    assert dp.ollama_start_btn is not None and dp.ollama_start_btn.isEnabled() is True
    assert "已安装未运行" in dp.backend_status_labels["ollama"].text()
    assert "⬜ 3. 启动 Ollama 服务" in dp.checklist_label.text()
    assert dp.pull_model_tag("qwen3:4b", confirm=False) is False
    assert "服务未运行" in dp.status_label.text()


# ---------------- 对话助手页 ----------------
def _fake_provider_cfg(monkeypatch, model="qwen3:4b"):
    monkeypatch.setattr(chat, "load_chat_settings", lambda provider: {"provider": provider, "base_url": "http://127.0.0.1:11434/v1", "model": model})
    monkeypatch.setattr(chat, "save_chat_settings", lambda *a, **k: {"provider": "local"})


def test_chat_page_banner_replaces_messagebox(qtbot, monkeypatch) -> None:
    from PySide6.QtWidgets import QMessageBox

    monkeypatch.setenv("JINGYING_OLLAMA_URL", "http://127.0.0.1:9")
    _fake_provider_cfg(monkeypatch)
    monkeypatch.setattr(chat, "ollama_status", lambda timeout=0.25: {
        "installed": False, "running": False, "models": [], "state": "not_installed", "state_label": "未安装",
        "detail": "未检测到 Ollama",
    })
    from app.ui.pages.chat_page import ChatPage

    cp = ChatPage()
    qtbot.addWidget(cp)
    assert cp.error_banner.isVisible() is False  # 未 show 时 isVisible 为 False，改看隐藏状态
    assert cp.error_banner.isHidden() is False
    assert "未检测到 Ollama" in cp.error_label.text()
    assert cp.go_deploy_btn.isHidden() is False and cp.use_online_btn.isHidden() is False

    # 失败时不弹阻塞 QMessageBox，只显示提示条 + 重试按钮
    def boom(*a, **k):
        raise AssertionError("不应弹出阻塞对话框")

    monkeypatch.setattr(QMessageBox, "warning", boom)
    monkeypatch.setattr(QMessageBox, "critical", boom)
    cp._on_worker_failed("[WinError 10061] 由于目标计算机积极拒绝，无法连接。")
    assert cp.error_banner.isHidden() is False
    assert cp.retry_btn.isHidden() is False
    assert "无法连接本地 Ollama 服务" in cp.error_label.text()
    assert "对话失败" in cp.status_label.text()

    # 改用在线 API 隐藏提示条
    from app.engines import api_settings

    monkeypatch.setattr(api_settings, "get_api_key", lambda: "")
    cp._apply_provider("online")
    assert cp.provider == "online" and cp.error_banner.isHidden() is True


def test_chat_page_model_combo_populated_when_ready(qtbot, monkeypatch) -> None:
    monkeypatch.setenv("JINGYING_OLLAMA_URL", "http://127.0.0.1:9")
    _fake_provider_cfg(monkeypatch, model="qwen3:4b")
    monkeypatch.setattr(chat, "ollama_status", lambda timeout=0.25: {
        "installed": True, "running": True, "models": ["qwen3:4b", "qwen3.5:9b"],
        "state": "ready", "state_label": "就绪", "detail": "运行中 · 2 个本地模型",
    })
    from app.ui.pages.chat_page import ChatPage

    cp = ChatPage()
    qtbot.addWidget(cp)
    items = [cp.model_combo.itemText(i) for i in range(cp.model_combo.count())]
    assert items == ["qwen3:4b", "qwen3.5:9b"]
    assert cp.model_combo.currentText() == "qwen3:4b"
    assert cp.error_banner.isHidden() is True
    assert "就绪" in cp.provider_status_label.text()

    # 保存的模型不在已装列表 → 自动选中第一个已安装模型
    _fake_provider_cfg(monkeypatch, model="not-installed:1b")
    cp._apply_provider("local")
    assert cp.model_combo.currentText() == "qwen3:4b"


def test_chat_page_running_without_models_shows_banner(qtbot, monkeypatch) -> None:
    monkeypatch.setenv("JINGYING_OLLAMA_URL", "http://127.0.0.1:9")
    _fake_provider_cfg(monkeypatch)
    monkeypatch.setattr(chat, "ollama_status", lambda timeout=0.25: {
        "installed": True, "running": True, "models": [], "state": "running_no_models",
        "state_label": "运行中（暂无模型）", "detail": "运行中 · 0 个本地模型",
    })
    from app.ui.pages.chat_page import ChatPage

    cp = ChatPage()
    qtbot.addWidget(cp)
    assert cp.error_banner.isHidden() is False
    assert "尚未拉取任何模型" in cp.error_label.text()
    assert cp.retry_btn.isHidden() is True  # 正常状态提示不显示重试，避免误解


def test_chat_page_send_preflight_blocks_without_ollama(qtbot, monkeypatch) -> None:
    monkeypatch.setenv("JINGYING_OLLAMA_URL", "http://127.0.0.1:9")
    _fake_provider_cfg(monkeypatch)
    monkeypatch.setattr(chat, "ollama_status", lambda timeout=0.25: {
        "installed": False, "running": False, "models": [], "state": "not_installed", "state_label": "未安装", "detail": "",
    })
    sent = {"n": 0}
    monkeypatch.setattr(chat, "send_chat_stream", lambda *a, **k: sent.__setitem__("n", sent["n"] + 1))

    from app.ui.pages.chat_page import ChatPage

    cp = ChatPage()
    qtbot.addWidget(cp)
    cp.input_edit.setPlainText("你好")
    cp._on_send()
    qtbot.wait(50)
    assert sent["n"] == 0
    assert cp.history == []
    assert cp.input_edit.toPlainText() == "你好"
    assert cp.error_banner.isHidden() is False
    assert "无法发送本地对话" in cp.error_label.text()


def test_chat_page_send_local_success_and_go_deploy(qtbot, monkeypatch) -> None:
    monkeypatch.setenv("JINGYING_OLLAMA_URL", "http://127.0.0.1:9")
    _fake_provider_cfg(monkeypatch)
    monkeypatch.setattr(chat, "ollama_status", lambda timeout=0.25: {
        "installed": True, "running": True, "models": ["qwen3:4b"],
        "state": "ready", "state_label": "就绪", "detail": "运行中 · 1 个本地模型",
    })
    monkeypatch.setattr(chat, "send_chat_stream", lambda *a, **k: "你好，我是本地模型。")
    from PySide6.QtWidgets import QWidget
    from app.ui.pages.chat_page import ChatPage

    class FakeWindow(QWidget):
        def __init__(self):
            super().__init__()
            self.goto = []

        def go_to_page(self, title):
            self.goto.append(title)
            return True

    win = FakeWindow()
    cp = ChatPage(win)
    qtbot.addWidget(cp)
    cp.input_edit.setPlainText("你好")
    cp._on_send()
    qtbot.waitUntil(lambda: len(cp.history) == 2, timeout=5000)
    assert cp.history[-1]["role"] == "assistant" and "本地模型" in cp.history[-1]["content"]

    monkeypatch.setattr(chat, "ollama_status", lambda timeout=0.25: {
        "installed": False, "running": False, "models": [], "state": "not_installed", "state_label": "未安装", "detail": "",
    })
    cp._apply_provider("local")
    cp._on_go_deploy()
    assert win.goto == ["模型部署"]
