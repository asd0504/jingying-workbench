"""v0.20.0：手机网页版语言助手（局域网 HTTP 服务 / SSE 流式对话 / 口令认证）。"""

from __future__ import annotations

import json
import queue
import socket
import threading
import time

import httpx
import pytest

from app.engines import api_settings, chat, chat_memory as cm, content_safety, mobile_server

TOKEN = "12345678"
HEADERS = {"X-Auth-Token": TOKEN}


def _client() -> httpx.Client:
    return httpx.Client(trust_env=False, timeout=15.0)


def _make_server(callback=None) -> mobile_server.MobileChatServer:
    server = mobile_server.MobileChatServer(on_session_changed=callback)
    server.set_token(TOKEN)
    server.start_post_reply = lambda *a, **k: None  # 测试中不启动后台自动命名/摘要线程
    return server


@pytest.fixture()
def mobile_env():
    events: list[str] = []
    server = _make_server(events.append)
    info = server.start(0)
    base = f"http://127.0.0.1:{info['port']}"
    try:
        yield server, base, events
    finally:
        server.stop()


def _sse_events(text: str) -> list[dict]:
    out = []
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("data:"):
            raw = line[5:].strip()
            if raw:
                out.append(json.loads(raw))
    return out


def test_mobile_auth_html_and_status(mobile_env) -> None:
    server, base, _events = mobile_env
    with _client() as client:
        r = client.get(base + "/")
        assert r.status_code == 200
        assert "text/html" in r.headers.get("content-type", "")
        assert "净影" in r.text and "手机访问对话助手" in r.text
        assert "viewport" in r.text
        assert r.headers.get("x-content-type-options") == "nosniff"

        r = client.get(base + "/api/sessions")
        assert r.status_code == 401
        r = client.get(base + "/api/sessions", headers={"X-Auth-Token": "bad-token"})
        assert r.status_code == 401
        r = client.post(base + "/api/auth", headers={"X-Auth-Token": "bad-token"})
        assert r.status_code == 401

        r = client.post(base + "/api/auth", headers=HEADERS)
        assert r.status_code == 200 and r.json() == {"ok": True}
        r = client.get(base + "/api/status", headers=HEADERS)
        assert r.status_code == 200
        data = r.json()
        assert data["ok"] is True
        assert isinstance(data["review_enabled"], bool)
        assert isinstance(data["memory_enabled"], bool)
    assert server.is_running
    info = server.info()
    assert info["port"] == int(base.rsplit(":", 1)[1])
    assert info["token"] == TOKEN


def test_mobile_sessions_crud_and_callback(mobile_env) -> None:
    _server, base, events = mobile_env
    with _client() as client:
        r = client.post(base + "/api/sessions", headers={**HEADERS, "Content-Type": "application/json"}, json={"title": "新对话"})
        assert r.status_code == 200
        sid = r.json()["session"]["id"]
        assert sid in events

        r = client.get(base + "/api/sessions", headers=HEADERS)
        data = r.json()
        assert data["active_id"] == sid
        assert any(s["id"] == sid for s in data["sessions"])

        r = client.get(base + f"/api/sessions/{sid}", headers=HEADERS)
        assert r.status_code == 200 and r.json()["title"] == "新对话"

        r = client.post(base + f"/api/sessions/{sid}/rename", headers={**HEADERS, "Content-Type": "application/json"}, json={"title": "手机端改名"})
        assert r.status_code == 200 and r.json()["session"]["title"] == "手机端改名"
        assert cm.get_session(sid)["title"] == "手机端改名"

        r = client.post(base + f"/api/sessions/{sid}/activate", headers=HEADERS)
        assert r.status_code == 200 and r.json()["ok"] is True

        r = client.post(base + f"/api/sessions/{sid}/clear", headers=HEADERS)
        assert r.status_code == 200 and r.json()["session"]["messages"] == []

        r = client.delete(base + f"/api/sessions/{sid}", headers=HEADERS)
        assert r.status_code == 200
        active = r.json()["active"]["id"]
        assert active != sid or active  # 删除后至少保留一个会话
        assert cm.get_session(active)["id"] == active

        r = client.get(base + "/api/sessions/not-exists", headers=HEADERS)
        assert r.status_code == 404


def test_mobile_models_never_leak_api_key(mobile_env, monkeypatch) -> None:
    _server, base, _events = mobile_env
    monkeypatch.setattr(
        chat,
        "ollama_status",
        lambda timeout=0.8: {
            "running": True,
            "installed": True,
            "models": ["qwen3:4b", "huihui_ai/qwen3.5-abliterated:4B"],
            "state_label": "就绪",
        },
    )
    monkeypatch.setattr(
        chat,
        "load_chat_settings",
        lambda provider="local": {
            "provider": provider,
            "base_url": "http://127.0.0.1:11434/v1" if provider == "local" else "https://api.example.com/v1",
            "model": "qwen3:4b" if provider == "local" else "test-online",
        },
    )
    with _client() as client:
        r = client.get(base + "/api/models?provider=local", headers=HEADERS)
        assert r.status_code == 200
        data = r.json()
        assert data["running"] is True
        assert data["models"] == ["qwen3:4b", "huihui_ai/qwen3.5-abliterated:4B"]
        assert data["default_model"] == "qwen3:4b"

        secret = "sk-super-secret-key"
        monkeypatch.setattr(api_settings, "get_api_key", lambda: secret)
        monkeypatch.setattr(api_settings, "load_api_config", lambda: {"base_url": "https://api.example.com", "model": "test-online"})
        monkeypatch.setattr(chat, "list_models", lambda provider, **kw: ["test-online", "gpt-4o-mini"])
        r = client.get(base + "/api/models?provider=online", headers=HEADERS)
        assert r.status_code == 200
        raw = r.text
        assert secret not in raw
        data = r.json()
        assert data["configured"] is True
        assert data["models"] == ["test-online", "gpt-4o-mini"]
        assert data["default_model"] == "test-online"

        r = client.get(base + "/api/models?provider=bad", headers=HEADERS)
        assert r.status_code == 400


def _mock_local_generation(monkeypatch, *, review_enabled: bool = False):
    monkeypatch.setattr(
        chat,
        "ollama_status",
        lambda timeout=0.8: {"running": True, "installed": True, "models": ["test-model"], "state_label": "就绪"},
    )
    monkeypatch.setattr(
        chat,
        "load_chat_settings",
        lambda provider="local": {"provider": provider, "base_url": "http://127.0.0.1:11434/v1", "model": "test-model"},
    )
    monkeypatch.setattr(
        chat,
        "load_generation_settings",
        lambda: {
            "temperature": 0.3,
            "max_tokens": 512,
            "system_prompt": chat.SYSTEM_PROMPT,
            "review_enabled": review_enabled,
        },
    )


def test_mobile_chat_streams_and_persists(mobile_env, monkeypatch) -> None:
    _server, base, events = mobile_env
    _mock_local_generation(monkeypatch, review_enabled=False)
    captured: dict = {}

    def fake_stream(provider, messages, **kw):
        captured["provider"] = provider
        captured["messages"] = messages
        captured["model"] = kw.get("model")
        on_delta = kw.get("on_delta")
        if on_delta:
            on_delta("你好")
            on_delta("，世界")
        return "你好，世界"

    monkeypatch.setattr(chat, "send_chat_stream", fake_stream)
    with _client() as client:
        r = client.post(base + "/api/sessions", headers={**HEADERS, "Content-Type": "application/json"}, json={"title": "新对话"})
        sid = r.json()["session"]["id"]
        r = client.post(
            base + "/api/chat",
            headers={**HEADERS, "Content-Type": "application/json"},
            json={"session_id": sid, "text": "测试一下", "provider": "local", "model": "test-model"},
        )
        assert r.status_code == 200
        assert "text/event-stream" in r.headers.get("content-type", "")
        evs = _sse_events(r.text)
    types = [e.get("type") for e in evs]
    assert types[0] == "start" and types[-1] == "done"
    deltas = "".join(e.get("text", "") for e in evs if e.get("type") == "delta")
    assert deltas == "你好，世界"
    done = evs[-1]
    assert done["content"] == "你好，世界" and done["stopped"] is False and done["blocked"] is False
    assert done["request_id"].startswith("r_")
    assert captured["provider"] == "local" and captured["model"] == "test-model"
    assert captured["messages"][-1]["content"] == "测试一下"
    saved = cm.get_session(sid)
    assert [m["role"] for m in saved["messages"]] == ["user", "assistant"]
    assert saved["messages"][1]["content"] == "你好，世界"
    assert sid in events


def test_mobile_chat_input_and_output_review(mobile_env, monkeypatch) -> None:
    _server, base, _events = mobile_env
    _mock_local_generation(monkeypatch, review_enabled=True)
    called = {"stream": False}

    def fake_stream(provider, messages, **kw):
        called["stream"] = True
        on_delta = kw.get("on_delta")
        if on_delta:
            on_delta("敏感回复")
        return "敏感回复"

    monkeypatch.setattr(chat, "send_chat_stream", fake_stream)
    monkeypatch.setattr(
        content_safety,
        "review_prompt",
        lambda text: {"allowed": False, "reason": "测试拦截"} if ("违规" in text or "敏感" in text) else {"allowed": True},
    )
    with _client() as client:
        r = client.post(base + "/api/sessions", headers={**HEADERS, "Content-Type": "application/json"}, json={"title": "新对话"})
        sid = r.json()["session"]["id"]
        # 输入审查拦截：不调用模型、不落库
        r = client.post(
            base + "/api/chat",
            headers={**HEADERS, "Content-Type": "application/json"},
            json={"session_id": sid, "text": "包含违规内容", "provider": "local", "model": "test-model"},
        )
        assert r.status_code == 400
        assert "消息未通过对话内容审查" in r.json()["error"]
        assert called["stream"] is False
        assert cm.get_session(sid)["messages"] == []
        # 输出审查拦截：替换为固定提示并落库
        r = client.post(
            base + "/api/chat",
            headers={**HEADERS, "Content-Type": "application/json"},
            json={"session_id": sid, "text": "正常问题", "provider": "local", "model": "test-model"},
        )
        assert r.status_code == 200
        done = _sse_events(r.text)[-1]
        assert done["type"] == "done" and done["blocked"] is True
        assert done["content"] == "该回复未通过对话内容审查，已拦截。"
        saved = cm.get_session(sid)
        assert [m["role"] for m in saved["messages"]] == ["user", "assistant"]
        assert saved["messages"][1]["content"] == "该回复未通过对话内容审查，已拦截。"


def test_mobile_chat_stop_keeps_partial(mobile_env, monkeypatch) -> None:
    _server, base, _events = mobile_env
    _mock_local_generation(monkeypatch, review_enabled=False)

    def slow_stream(provider, messages, **kw):
        cancel = kw.get("cancel_event")
        on_delta = kw.get("on_delta")
        if on_delta:
            on_delta("第一段")
        cancel.wait(3.0)
        return "第一段"

    monkeypatch.setattr(chat, "send_chat_stream", slow_stream)
    with _client() as client:
        r = client.post(base + "/api/sessions", headers={**HEADERS, "Content-Type": "application/json"}, json={"title": "新对话"})
        sid = r.json()["session"]["id"]
    evq: queue.Queue = queue.Queue()

    def worker() -> None:
        try:
            with httpx.Client(trust_env=False, timeout=15.0).stream(
                "POST",
                base + "/api/chat",
                headers={**HEADERS, "Content-Type": "application/json"},
                json={"session_id": sid, "text": "停一下", "provider": "local", "model": "test-model"},
            ) as resp:
                for line in resp.iter_lines():
                    if line.startswith("data:"):
                        evq.put(json.loads(line[5:].strip()))
        except Exception as exc:  # noqa: BLE001
            evq.put({"type": "exception", "error": str(exc)})

    t = threading.Thread(target=worker, daemon=True)
    t.start()
    start = evq.get(timeout=5)
    assert start["type"] == "start"
    rid = start["request_id"]
    delta = evq.get(timeout=5)
    assert delta["type"] == "delta" and delta["text"] == "第一段"
    with _client() as client:
        r = client.post(base + "/api/chat/stop", headers={**HEADERS, "Content-Type": "application/json"}, json={"request_id": rid})
        assert r.status_code == 200 and r.json()["stopped"] is True
    done = evq.get(timeout=5)
    assert done["type"] == "done" and done["stopped"] is True and done["content"] == "第一段"
    t.join(5)
    saved = cm.get_session(sid)
    assert [m["role"] for m in saved["messages"]] == ["user", "assistant"]
    assert saved["messages"][1]["content"] == "第一段"


def test_mobile_single_active_request_limit(mobile_env, monkeypatch) -> None:
    _server, base, _events = mobile_env
    _mock_local_generation(monkeypatch, review_enabled=False)
    entered = threading.Event()
    release = threading.Event()

    def blocking_stream(provider, messages, **kw):
        entered.set()
        release.wait(4.0)
        return "好了"

    monkeypatch.setattr(chat, "send_chat_stream", blocking_stream)
    with _client() as client:
        r = client.post(base + "/api/sessions", headers={**HEADERS, "Content-Type": "application/json"}, json={"title": "新对话"})
        sid = r.json()["session"]["id"]
        result: dict = {}

        def first() -> None:
            try:
                with httpx.Client(trust_env=False, timeout=15.0) as c:
                    r1 = c.post(
                        base + "/api/chat",
                        headers={**HEADERS, "Content-Type": "application/json"},
                        json={"session_id": sid, "text": "第一条", "provider": "local", "model": "test-model"},
                    )
                    result["status"] = r1.status_code
            except Exception as exc:  # noqa: BLE001
                result["error"] = str(exc)

        t = threading.Thread(target=first, daemon=True)
        t.start()
        assert entered.wait(3.0), "第一次请求没有进入模型"
        r2 = client.post(
            base + "/api/chat",
            headers={**HEADERS, "Content-Type": "application/json"},
            json={"session_id": sid, "text": "第二条", "provider": "local", "model": "test-model"},
        )
        assert r2.status_code == 429
        assert "已有回复正在生成" in r2.json()["error"]
        release.set()
        t.join(6.0)
        assert result.get("status") == 200


def test_mobile_port_validation_and_occupied() -> None:
    with pytest.raises(ValueError):
        _make_server().start(80)
    server1 = _make_server()
    info = server1.start(0)
    port = info["port"]
    server2 = _make_server()
    try:
        with pytest.raises(RuntimeError, match="端口"):
            server2.start(port)
        assert server2.is_running is False
    finally:
        server2.stop()
        server1.stop()


def test_mobile_config_persists_port_and_token() -> None:
    s1 = _make_server()
    assert s1.token == TOKEN
    s1._port = 8877  # noqa: SLF001
    s1._save_config()  # noqa: SLF001
    s2 = mobile_server.MobileChatServer()
    assert s2.token == TOKEN
    assert s2.configured_port == 8877


def test_mainwindow_mobile_bridge_syncs_desktop_chat(qtbot, monkeypatch) -> None:
    from app.ui.main_window import MainWindow

    monkeypatch.setattr(chat, "ollama_status", lambda timeout=0.25: {"running": False, "installed": False, "models": []})
    w = MainWindow()
    qtbot.addWidget(w)
    w.show()
    qtbot.wait(40)
    page = w.chat_page
    server = w.get_mobile_server()
    server.start_post_reply = lambda *a, **k: None
    server.set_token(TOKEN)
    info = server.start(0)
    base = f"http://127.0.0.1:{info['port']}"
    try:
        _mock_local_generation(monkeypatch, review_enabled=False)

        def fake_stream(provider, messages, **kw):
            on_delta = kw.get("on_delta")
            if on_delta:
                on_delta("收到")
            return "收到"

        monkeypatch.setattr(chat, "send_chat_stream", fake_stream)
        cur_sid = page._session["id"]
        with _client() as client:
            r = client.post(
                base + "/api/chat",
                headers={**HEADERS, "Content-Type": "application/json"},
                json={"session_id": cur_sid, "text": "手机发来的消息", "provider": "local", "model": "test-model"},
            )
            assert r.status_code == 200
            assert _sse_events(r.text)[-1]["type"] == "done"
        qtbot.waitUntil(
            lambda: any(m.get("content") == "收到" for m in page.history),
            timeout=3000,
        )
        assert any(m.get("content") == "手机发来的消息" for m in page.history)
    finally:
        server.stop()
        w.close()


def test_mobile_dialog_and_chat_button(qtbot, monkeypatch) -> None:
    from app.ui.mobile_access_dialog import MobileAccessDialog
    from app.ui.pages.chat_page import ChatPage
    from app.ui.theme import apply_theme

    apply_theme("静夜黑")
    server = _make_server()
    dlg = MobileAccessDialog(server)
    qtbot.addWidget(dlg)
    dlg.show()
    qtbot.wait(30)
    assert "手机网页版语言助手" in dlg.windowTitle() or dlg.windowTitle() == "手机访问语言助手"
    assert dlg.token_edit.text() == TOKEN
    assert dlg.start_stop_btn.text() == "启动服务"
    assert "未启动" in dlg.status_label.text()
    dlg.close()

    page = ChatPage()
    qtbot.addWidget(page)
    assert hasattr(page, "mobile_access_btn")
    assert page.mobile_access_btn.text() == "手机访问"
    page._open_mobile_access()  # noqa: SLF001
    qtbot.wait(30)
    dlg2 = getattr(page, "_mobile_dialog", None)
    assert dlg2 is not None
    assert dlg2.token_edit.text()
    dlg2.close()
    fallback = getattr(page, "_fallback_mobile_server", None)
    if fallback is not None:
        fallback.stop()
