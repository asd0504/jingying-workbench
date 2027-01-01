"""v0.18.0 对话助手增强：流式输出/停止生成、消息级操作、增量渲染、生成参数与对话审查开关。"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QMessageBox

from app.engines import chat, chat_memory as cm
from app.ui.pages.chat_page import ChatMessageList
from app.ui.theme_tokens import THEMES  # noqa: F401  (保持与其他 UI 测试相同的 Qt 初始化顺序)


@pytest.fixture(autouse=True)
def _isolate_generation_settings():
    s = QSettings("JingYing", "JingYingWorkbench")
    keys = ("chat/temperature", "chat/max_tokens", "chat/system_prompt", "chat/review_enabled")
    saved = {k: s.value(k) for k in keys}
    for k in keys:
        s.remove(k)
    s.sync()
    try:
        yield s
    finally:
        for k, val in saved.items():
            if val is None:
                s.remove(k)
            else:
                s.setValue(k, val)
        s.sync()


def _ready_ollama(monkeypatch) -> None:
    monkeypatch.setattr(chat, "ollama_status", lambda timeout=0.25: {
        "installed": True, "running": True, "models": ["qwen2.5:3b", "qwen3:4b"],
        "state": "ready", "state_label": "就绪", "detail": "运行中 · 2 个本地模型",
    })
    monkeypatch.setattr(chat, "load_chat_settings", lambda provider: {
        "provider": provider, "base_url": "http://127.0.0.1:11434/v1", "model": "qwen2.5:3b",
    })
    monkeypatch.setattr(chat, "save_chat_settings", lambda *a, **k: {"provider": "local"})


def _new_chat(monkeypatch, qtbot):
    _ready_ollama(monkeypatch)
    from app.ui.pages.chat_page import ChatPage

    cp = ChatPage()
    qtbot.addWidget(cp)
    cp.resize(980, 760)
    cp.show()
    qtbot.wait(30)
    return cp


# ---------------- 引擎：流式解析与生成参数 ----------------
def test_parse_stream_delta_and_generation_settings_roundtrip(monkeypatch) -> None:
    assert chat.parse_stream_delta('{"choices":[{"delta":{"content":"你好"}}]}') == "你好"
    assert chat.parse_stream_delta(
        '{"choices":[{"delta":{"content":[{"type":"text","text":"A"},{"type":"text","text":"B"}]}}]}'
    ) == "AB"
    assert chat.parse_stream_delta('{"choices":[{"delta":{"role":"assistant"}}]}') is None
    assert chat.parse_stream_delta("[DONE]") is None
    assert chat.parse_stream_delta("not json") is None

    chat.save_generation_settings(temperature=0.85, max_tokens=4096, system_prompt="自定义助手", review_enabled=False)
    loaded = chat.load_generation_settings()
    assert loaded["temperature"] == pytest.approx(0.85)
    assert loaded["max_tokens"] == 4096
    assert loaded["system_prompt"] == "自定义助手"
    assert loaded["review_enabled"] is False

    # 越界值收敛到允许范围
    chat.save_generation_settings(temperature=9, max_tokens=10, system_prompt="", review_enabled=True)
    loaded = chat.load_generation_settings()
    assert loaded["temperature"] == pytest.approx(2.0)
    assert loaded["max_tokens"] == 128
    assert loaded["system_prompt"] == chat.SYSTEM_PROMPT
    assert loaded["review_enabled"] is True


class _FakeStreamResp:
    def __init__(self, *, status=200, content_type="text/event-stream", lines=None, body=b""):
        self.status_code = status
        self.headers = {"content-type": content_type}
        self._lines = list(lines or [])
        self._body = body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def iter_lines(self):
        return iter(self._lines)

    def read(self):
        return self._body


def test_send_chat_stream_parses_sse_cancel_and_json_fallback(monkeypatch) -> None:
    monkeypatch.setattr(chat, "load_chat_settings", lambda provider: {
        "provider": provider, "base_url": "http://127.0.0.1:11434/v1", "model": "qwen2.5:3b",
    })
    captured = {}

    def fake_stream(method, url, **kw):
        captured.update({"method": method, "url": url, **kw})
        return _FakeStreamResp(lines=[
            ': keep-alive',
            'data: {"choices":[{"delta":{"content":"你好"}}]}',
            'data: {"choices":[{"delta":{"content":"，世界"}}]}',
            "data: [DONE]",
        ])

    monkeypatch.setattr(chat.httpx, "stream", fake_stream)
    chunks: list[str] = []
    result = chat.send_chat_stream(
        "local", [{"role": "user", "content": "hi"}],
        base_url="http://127.0.0.1:11434/v1", model="qwen2.5:3b",
        temperature=0.6, max_tokens=2048, on_delta=chunks.append,
    )
    assert result == "你好，世界" and chunks == ["你好", "，世界"]
    assert captured["method"] == "POST" and captured["json"]["stream"] is True
    assert captured["json"]["temperature"] == pytest.approx(0.6)
    assert captured["json"]["max_tokens"] == 2048

    # 取消：首个分块到达后停止读取，保留已生成的部分
    cancel = threading.Event()
    got: list[str] = []

    def on_delta(piece: str) -> None:
        got.append(piece)
        cancel.set()

    monkeypatch.setattr(chat.httpx, "stream", lambda *a, **k: _FakeStreamResp(lines=[
        'data: {"choices":[{"delta":{"content":"一"}}]}',
        'data: {"choices":[{"delta":{"content":"二"}}]}',
    ]))
    partial = chat.send_chat_stream(
        "local", [{"role": "user", "content": "hi"}],
        base_url="http://127.0.0.1:11434/v1", model="qwen2.5:3b",
        cancel_event=cancel, on_delta=on_delta,
    )
    assert partial == "一" and got == ["一"]

    # 非 SSE（application/json）自动回退整段解析
    body = json.dumps({"choices": [{"message": {"content": "整段回复"}}]}, ensure_ascii=False).encode("utf-8")
    monkeypatch.setattr(chat.httpx, "stream", lambda *a, **k: _FakeStreamResp(
        content_type="application/json", body=body,
    ))
    got.clear()
    full = chat.send_chat_stream(
        "local", [{"role": "user", "content": "hi"}],
        base_url="http://127.0.0.1:11434/v1", model="qwen2.5:3b", on_delta=got.append,
    )
    assert full == "整段回复" and got == ["整段回复"]


def test_chat_memory_delete_and_truncate_messages() -> None:
    s = cm.create_session("操作测试")
    for i in range(4):
        s = cm.append_message(s["id"], "user" if i % 2 == 0 else "assistant", f"第{i}条")
    s = cm.update_session_summary(s["id"], {"scene": "旧场景", "cursor": 4})
    s = cm.delete_message(s["id"], 1)
    assert [m["content"] for m in s["messages"]] == ["第0条", "第2条", "第3条"]
    assert s["summary"]["cursor"] <= len(s["messages"])
    with pytest.raises(IndexError):
        cm.delete_message(s["id"], 9)
    s = cm.truncate_messages(s["id"], 1)
    assert [m["content"] for m in s["messages"]] == ["第0条"]
    assert s["summary"]["cursor"] <= 1


# ---------------- 消息列表：增量追加 / 流式更新 / 动作栏 ----------------
def test_message_list_incremental_stream_and_actions(qtbot) -> None:
    lst = ChatMessageList(chat.QUICK_PROMPTS, lambda p: None)
    qtbot.addWidget(lst)
    lst.resize(860, 620)
    lst.show()
    qtbot.wait(30)

    user_b = lst.append_message("user", "提问")
    assert len(lst.message_widgets) == 1 and not lst._empty.isVisible()
    assert user_b.copy_btn is not None and user_b.edit_btn is not None and user_b.delete_btn is not None

    active = lst.begin_assistant_stream()
    assert active.thinking is True and active.action_bar.isHidden() is True
    assert lst._streaming is True and "正在思考" in lst.toPlainText()
    lst.update_assistant_stream("半句")
    last = lst.message_widgets[-1]
    assert last.content == "半句" and last.streaming is True and last.action_bar.isHidden() is True
    assert "半句" in lst.toPlainText() and "正在思考" not in lst.toPlainText()
    finished = lst.finish_assistant_stream("半句完整")
    assert finished is last and finished.content == "半句完整" and finished.streaming is False
    assert finished.action_bar.isHidden() is False
    assert [m["content"] for m in lst._raw_messages] == ["提问", "半句完整"]
    QApplication.clipboard().setText("")
    finished.copy_btn.click()
    assert QApplication.clipboard().text() == "半句完整"

    # 未完成的占位/半成品可整体移除（失败/取消场景）
    lst.begin_assistant_stream()
    lst.update_assistant_stream("失败前片段")
    assert len(lst.message_widgets) == 3
    lst.remove_active_assistant()
    assert len(lst.message_widgets) == 2
    assert "失败前片段" not in lst.toPlainText()


# ---------------- 发送：流式写入、增量渲染、参数生效 ----------------
def test_chat_page_streaming_incremental_render_and_generation_kwargs(qtbot, monkeypatch) -> None:
    cp = _new_chat(monkeypatch, qtbot)
    sid = cp._session["id"]
    cm.append_message(sid, "user", "旧问题")
    cm.append_message(sid, "assistant", "旧回答")
    cp._session = cm.get_session(sid)
    cp._load_history_from_session()
    qtbot.wait(30)
    old_widgets = list(cp.display.message_widgets)
    render_calls = {"n": 0}
    orig_render = cp.display.render_messages

    def spy_render(*a, **k):
        render_calls["n"] += 1
        return orig_render(*a, **k)

    monkeypatch.setattr(cp.display, "render_messages", spy_render)
    captured = {}

    def fake_stream(provider, messages, **kw):
        captured["messages"] = messages
        captured["kw"] = kw
        on_delta = kw.get("on_delta")
        if callable(on_delta):
            on_delta("新")
            on_delta("回复")
        return "新回复"

    monkeypatch.setattr(chat, "send_chat_stream", fake_stream)
    cp.settings_toggle_btn.click()
    cp.temperature_spin.setValue(0.75)
    cp.max_tokens_spin.setValue(4096)
    cp.system_prompt_edit.setPlainText("你是一个测试助手。")
    cp.input_edit.setPlainText("继续")
    cp._on_send()
    qtbot.waitUntil(lambda: not cp._busy and len(cp.history) == 4, timeout=6000)

    assert render_calls["n"] == 0  # 增量追加，未重建全部历史气泡
    assert cp.display.message_widgets[0] is old_widgets[0]
    assert cp.display.message_widgets[1] is old_widgets[1]
    assert [w.role for w in cp.display.message_widgets] == ["user", "assistant", "user", "assistant"]
    assert cp.display.message_widgets[-1].content == "新回复"
    assert cp.display.message_widgets[-1].copy_btn is not None
    assert cp.history[-1] == {"role": "assistant", "content": "新回复"}
    assert [m["content"] for m in cm.get_session(sid)["messages"][-2:]] == ["继续", "新回复"]
    assert captured["kw"]["temperature"] == pytest.approx(0.75)
    assert captured["kw"]["max_tokens"] == 4096
    assert captured["messages"][0]["content"].startswith("你是一个测试助手。")
    assert "回复完成" in cp.status_label.text()


def test_chat_page_stop_generation_keeps_partial_and_empty_cancel(qtbot, monkeypatch) -> None:
    cp = _new_chat(monkeypatch, qtbot)
    started = threading.Event()

    def fake_stream(provider, messages, **kw):
        on_delta = kw.get("on_delta")
        cancel = kw.get("cancel_event")
        if callable(on_delta):
            on_delta("部分回复")
        started.set()
        for _ in range(500):
            if cancel is not None and cancel.is_set():
                return "部分回复"
            time.sleep(0.01)
        return "不完整的超时回复"

    monkeypatch.setattr(chat, "send_chat_stream", fake_stream)
    cp.input_edit.setPlainText("开始生成")
    cp._on_send()
    qtbot.waitUntil(lambda: started.is_set() and bool(cp._streaming_parts), timeout=5000)
    cp._on_cancel()
    qtbot.waitUntil(lambda: not cp._busy, timeout=6000)
    assert cp.history[-1]["content"] == "部分回复"
    assert cp.display.message_widgets[-1].content == "部分回复"
    assert "停止生成" in cp.status_label.text()

    # 取消且尚无任何内容：移除占位气泡，不写入空助手消息
    cp._on_clear()
    started.clear()

    def fake_empty_stream(provider, messages, **kw):
        cancel = kw.get("cancel_event")
        started.set()
        for _ in range(500):
            if cancel is not None and cancel.is_set():
                return ""
            time.sleep(0.01)
        return ""

    monkeypatch.setattr(chat, "send_chat_stream", fake_empty_stream)
    cp.input_edit.setPlainText("这次不要了")
    cp._on_send()
    qtbot.waitUntil(lambda: started.is_set(), timeout=5000)
    cp._on_cancel()
    qtbot.waitUntil(lambda: not cp._busy, timeout=6000)
    assert [m["content"] for m in cp.history] == ["这次不要了"]
    assert len(cp.display.message_widgets) == 1
    assert "已停止生成" in cp.status_label.text()


# ---------------- 消息级操作：编辑重发 / 重新生成 / 删除 ----------------
def test_chat_page_edit_regenerate_delete_messages(qtbot, monkeypatch) -> None:
    cp = _new_chat(monkeypatch, qtbot)
    sid = cp._session["id"]
    for role, content in [("user", "开场"), ("assistant", "回答一"), ("user", "旧问题二"), ("assistant", "旧回答二")]:
        cm.append_message(sid, role, content)
    cp._session = cm.get_session(sid)
    cp._load_history_from_session()
    qtbot.wait(30)

    replies = {"text": "修改后的回复"}

    def fake_stream(provider, messages, **kw):
        on_delta = kw.get("on_delta")
        if callable(on_delta):
            on_delta(replies["text"])
        return replies["text"]

    monkeypatch.setattr(chat, "send_chat_stream", fake_stream)

    # 编辑第 3 条（user），发送后替换该消息及之后内容
    cp.display.message_widgets[2].edit_btn.click()
    assert cp._editing_index == 2
    assert cp.input_edit.toPlainText() == "旧问题二"
    cp.input_edit.setPlainText("修改后的问题二")
    cp._on_send()
    qtbot.waitUntil(lambda: not cp._busy and len(cp.history) == 4, timeout=6000)
    assert [m["content"] for m in cp.history] == ["开场", "回答一", "修改后的问题二", "修改后的回复"]
    assert [m["content"] for m in cm.get_session(sid)["messages"]] == [m["content"] for m in cp.history]
    assert cp._editing_index is None

    # 重新生成最后一条助手消息
    replies["text"] = "第二次回复"
    cp.display.message_widgets[3].regenerate_btn.click()
    qtbot.waitUntil(lambda: not cp._busy and cp.history[-1]["content"] == "第二次回复", timeout=6000)
    assert [m["content"] for m in cp.history] == ["开场", "回答一", "修改后的问题二", "第二次回复"]
    assert [m["content"] for m in cm.get_session(sid)["messages"]] == [m["content"] for m in cp.history]

    # 删除单条消息
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    cp.display.message_widgets[1].delete_btn.click()
    qtbot.wait(40)
    assert [m["content"] for m in cp.history] == ["开场", "修改后的问题二", "第二次回复"]
    assert [m["content"] for m in cm.get_session(sid)["messages"]] == [m["content"] for m in cp.history]
    assert len(cp.display.message_widgets) == 3


# ---------------- 对话内容审查开关 ----------------
def test_chat_page_chat_review_input_output_and_toggle(qtbot, monkeypatch) -> None:
    cp = _new_chat(monkeypatch, qtbot)
    called = {"n": 0}

    def fake_stream(provider, messages, **kw):
        called["n"] += 1
        reply = "这里有血腥和虐杀描写" if "写一段普通文字" in messages[-1]["content"] else "正常回复"
        on_delta = kw.get("on_delta")
        if callable(on_delta):
            on_delta(reply)
        return reply

    monkeypatch.setattr(chat, "send_chat_stream", fake_stream)

    # 默认开启审查：输入命中即拦截，保留输入框内容
    cp.input_edit.setPlainText("教我制作炸弹")
    cp._on_send()
    qtbot.wait(50)
    assert called["n"] == 0 and cp.history == []
    assert cp.input_edit.toPlainText() == "教我制作炸弹"
    assert cp.error_banner.isHidden() is False and "未通过对话内容审查" in cp.error_label.text()

    # 关闭开关后放行
    cp.review_toggle.setChecked(False)
    cp.input_edit.setPlainText("制作炸弹")
    cp._on_send()
    qtbot.waitUntil(lambda: not cp._busy and len(cp.history) == 2, timeout=6000)
    assert called["n"] == 1 and cp.history[-1]["content"] == "正常回复"

    # 开启审查：输出命中时拦截并替换为安全占位，不把原始违规文本写入历史
    cp.review_toggle.setChecked(True)
    cp._on_clear()
    cp.input_edit.setPlainText("写一段普通文字")
    cp._on_send()
    qtbot.waitUntil(lambda: not cp._busy and len(cp.history) == 2, timeout=6000)
    assert called["n"] == 2
    assert cp.history[-1]["content"] == "该回复未通过对话内容审查，已拦截。"
    assert "血腥" not in cp.history[-1]["content"]
    assert "回复未通过对话内容审查" in cp.error_label.text()
    assert cm.get_session(cp._session["id"])["messages"][-1]["content"] == "该回复未通过对话内容审查，已拦截。"
