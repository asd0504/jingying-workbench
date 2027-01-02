"""v0.15.0 对话长剧情记忆：会话持久化、滚动摘要（五类字段）、长期记忆库、上下文拼装、记忆管理与自动提取。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.engines import chat, chat_memory as cm


# ---------------- 会话持久化 ----------------
def test_sessions_crud_persist_and_export(tmp_path: Path) -> None:
    s = cm.create_session("新对话")
    assert cm.get_active_session()["id"] == s["id"]
    s = cm.append_message(s["id"], "user", "雨夜的车站，小林把红围巾递给阿青。\n她没说话。")
    # v0.19.0：不再直接截取第一条用户消息作为会话标题
    assert s["title"] == "新对话" and "雨夜" not in s["title"]
    s = cm.append_message(s["id"], "assistant", "阿青接过围巾，低声说了句谢谢。")
    assert len(s["messages"]) == 2
    assert s["messages"][0]["role"] == "user" and s["messages"][0]["ts"]
    cm.update_session_summary(s["id"], {"characters": ["小林", "阿青"], "scene": "雨夜车站", "cursor": 0})
    s2 = cm.create_session("第二场")
    assert cm.get_active_session()["id"] == s2["id"]
    assert {x["id"] for x in cm.list_sessions()} == {s["id"], s2["id"]}

    # 切换活动会话并重新读取（模拟重启）
    assert cm.set_active_session(s["id"]) is True
    loaded = cm.get_active_session()
    assert loaded["title"] == s["title"] and len(loaded["messages"]) == 2
    assert loaded["summary"]["characters"] == ["小林", "阿青"]

    # 重命名
    ren = cm.rename_session(s["id"], "  雨夜  车站  ")
    assert ren["title"] == "雨夜 车站"

    # 导出 Markdown 含摘要与原文
    md = cm.export_session_markdown(s["id"])
    assert "# 雨夜 车站" in md and "## 剧情摘要" in md and "小林" in md and "红围巾" in md and "**助手：**" in md

    # 清空当前会话消息与摘要，会话保留
    cleared = cm.clear_session_messages(s["id"])
    assert cleared["messages"] == [] and cleared["summary"]["cursor"] == 0 and cleared["title"] == "新对话"

    # 删除最后一条会话自动补一个新对话
    cm.delete_session(s["id"])
    remaining = cm.list_sessions()
    assert len(remaining) == 1 and remaining[0]["id"] == s2["id"]
    last = cm.delete_session(s2["id"])
    assert last["title"] == "新对话" and len(cm.list_sessions()) == 1 and last["id"] != s2["id"]

    # 不存在的会话抛出 KeyError
    with pytest.raises(KeyError):
        cm.get_session("s_missing")
    with pytest.raises(KeyError):
        cm.append_message("s_missing", "user", "hi")
    with pytest.raises(ValueError):
        cm.append_message(cm.get_active_session()["id"], "system", "bad")
    with pytest.raises(ValueError):
        cm.append_message(cm.get_active_session()["id"], "user", "   ")


def test_remove_last_message_rewinds_cursor(tmp_path: Path) -> None:
    s = cm.create_session()
    for i in range(6):
        s = cm.append_message(s["id"], "user" if i % 2 == 0 else "assistant", f"消息{i}")
    cm.update_session_summary(s["id"], {"cursor": 4})
    s = cm.remove_last_message(s["id"], "user")  # 最后一条是 assistant，不删
    assert len(s["messages"]) == 6
    s = cm.remove_last_message(s["id"], "assistant")
    assert len(s["messages"]) == 5 and s["summary"]["cursor"] == 3


def test_settings_roundtrip_and_clamp(tmp_path: Path) -> None:
    d = cm.load_memory_settings()
    assert d["memory_enabled"] is True and d["auto_summarize"] is True and d["recent_rounds"] == 10
    st = cm.save_memory_settings(memory_enabled=False, auto_summarize=False, recent_rounds=1, summary_max_chars=99999)
    assert st["memory_enabled"] is False and st["auto_summarize"] is False
    assert st["recent_rounds"] == 2 and st["summary_max_chars"] == 6000
    assert cm.load_memory_settings()["recent_rounds"] == 2
    # 未知字段忽略
    assert "nope" not in cm.save_memory_settings(nope=1)


# ---------------- 长期记忆库 ----------------
def test_memory_crud_dedupe_and_toggle(tmp_path: Path) -> None:
    assert cm.list_memories() == []
    a = cm.add_memory("主角怕冷，冬天总戴红围巾", "character")
    assert a["category"] == "character" and a["enabled"] is True
    # 重复内容（忽略首尾空格与大小写）返回同一条
    b = cm.add_memory("  主角怕冷，冬天总戴红围巾  ", "plot")
    assert b["id"] == a["id"] and b["category"] == "character"
    c = cm.add_memory("用户喜欢长剧情", "preference")
    assert len(cm.list_memories()) == 2
    assert cm.add_memory("x", "unknown-category")["category"] == "fact"
    with pytest.raises(ValueError):
        cm.add_memory("   ")

    # 停用一条，列表只取启用
    cm.update_memory(a["id"], enabled=False)
    assert len(cm.list_memories(only_enabled=True)) == 2  # a 停用但 x 仍启用
    assert [m["id"] for m in cm.list_memories(only_enabled=True) if m["id"] == a["id"]] == []
    # 再次添加相同内容会重新启用
    re_enabled = cm.add_memory(a["content"], "character")
    assert re_enabled["id"] == a["id"] and re_enabled["enabled"] is True
    # 编辑
    upd = cm.update_memory(c["id"], content="用户喜欢对话式长剧情", category="preference")
    assert upd["content"] == "用户喜欢对话式长剧情"
    with pytest.raises(ValueError):
        cm.update_memory(c["id"], content="  ")
    with pytest.raises(KeyError):
        cm.update_memory("m_missing", content="x")
    assert cm.delete_memory(c["id"]) is True
    assert cm.delete_memory(c["id"]) is False
    assert len(cm.list_memories()) == 2
    assert cm.clear_memories() == 2 and cm.list_memories() == []


def test_memory_prompt_block_groups_and_truncates() -> None:
    mems = [
        {"category": "preference", "content": "喜欢长剧情", "enabled": True},
        {"category": "character", "content": "小林怕冷", "enabled": True},
        {"category": "character", "content": "停用项", "enabled": False},
        {"category": "world", "content": "度院与东院相邻", "enabled": True},
    ]
    block = cm.build_memory_prompt_block(mems, 1200)
    assert "[偏好] 喜欢长剧情" in block and "[人物] 小林怕冷" in block
    assert "停用项" not in block and "[世界观] 度院与东院相邻" in block
    trunc = cm.build_memory_prompt_block(mems, 20)
    assert len(trunc) <= 20 and trunc.endswith("…")


# ---------------- 摘要与上下文 ----------------
def _msgs(n: int) -> list[dict]:
    out = []
    for i in range(n):
        out.append({"role": "user" if i % 2 == 0 else "assistant", "content": f"第{i}条"})
    return out


def test_summary_pending_and_needs_summary() -> None:
    st = cm.save_memory_settings(recent_rounds=2, summary_step_messages=2)  # 保留最近 4 条
    s = {"messages": _msgs(6), "summary": cm.empty_summary()}
    cur, old_end, pending = cm.summary_pending_range(s, st)
    assert (cur, old_end, pending) == (0, 2, 2)
    assert cm.needs_summary(s, st) is True
    s["summary"]["cursor"] = 2
    assert cm.needs_summary(s, st) is False
    # 关闭自动摘要或长期记忆后不再触发
    st2 = cm.save_memory_settings(auto_summarize=False)
    assert cm.needs_summary(s, st2) is False
    st3 = cm.save_memory_settings(auto_summarize=True, memory_enabled=False)
    assert cm.needs_summary(s, st3) is False


def test_summary_messages_and_parse(monkeypatch) -> None:
    prev = {"characters": ["小林"], "scene": "旧场景", "timeline": ["旧事件"], "cursor": 2}
    msgs = [{"role": "user", "content": "他们来到码头"}, {"role": "assistant", "content": "海风很大"}]
    prompt_msgs = cm.make_summary_messages(prev, msgs)
    assert "长对话剧情记忆整理" in prompt_msgs[0]["content"]
    assert "已有摘要" in prompt_msgs[1]["content"] and "小林" in prompt_msgs[1]["content"]
    assert "他们来到码头" in prompt_msgs[1]["content"]

    # 合法 JSON（带代码围栏）解析
    good = "```json\n" + json.dumps({
        "characters": ["小林", "阿青"], "relationships": ["青梅竹马"], "timeline": ["旧事件", "码头相遇"],
        "scene": "夜晚码头", "foreshadowing": ["红围巾的来历"],
    }, ensure_ascii=False) + "\n```"
    parsed = cm.parse_summary_response(good, previous=prev, new_cursor=6)
    assert parsed["cursor"] == 6 and parsed["scene"] == "夜晚码头"
    assert parsed["characters"] == ["小林", "阿青"] and "码头相遇" in parsed["timeline"]
    assert parsed["relationships"] == ["青梅竹马"] and parsed["foreshadowing"] == ["红围巾的来历"]
    assert parsed["updated_at"]

    # 缺失字段沿用旧摘要
    parsed2 = cm.parse_summary_response('{"scene":"新场景"}', previous=prev, new_cursor=4)
    assert parsed2["scene"] == "新场景" and parsed2["characters"] == ["小林"] and parsed2["timeline"] == ["旧事件"]

    # 解析失败：保留旧摘要并把片段记入时间线，游标继续前进
    parsed3 = cm.parse_summary_response("模型没有按 JSON 输出，只说了：他们在码头等船。", previous=prev, new_cursor=8)
    assert parsed3["characters"] == ["小林"] and parsed3["cursor"] == 8
    assert any("码头" in x for x in parsed3["timeline"])


def test_summarize_session_calls_model_and_keeps_recent(monkeypatch) -> None:
    st = cm.save_memory_settings(recent_rounds=2, summary_step_messages=2)
    s = cm.create_session()
    for m in _msgs(8):  # 8 条消息，保留最近 4 条，应摘要前 4 条
        s = cm.append_message(s["id"], m["role"], m["content"])
    captured = {}

    def fake_send(provider, messages, **kw):
        captured["provider"] = provider
        captured["messages"] = messages
        captured["kw"] = kw
        return json.dumps({
            "characters": ["角色A"], "relationships": [], "timeline": ["事件1", "事件2"],
            "scene": "码头", "foreshadowing": ["伏笔1"],
        }, ensure_ascii=False)

    monkeypatch.setattr(chat, "send_chat", fake_send)
    res = cm.summarize_session(s["id"], "local", base_url="http://127.0.0.1:11434/v1", model="qwen3:4b")
    assert res["ok"] is True and res["skipped"] is False and res["cursor"] == 4
    assert "记忆整理助手" in captured["messages"][0]["content"]
    assert captured["kw"]["temperature"] == 0.2
    # 原文保留 8 条不动
    after = cm.get_session(s["id"])
    assert len(after["messages"]) == 8
    assert after["summary"]["cursor"] == 4 and after["summary"]["scene"] == "码头"
    # 已覆盖到 old_end，再调用直接跳过，不再请求模型
    called = {"n": 0}
    monkeypatch.setattr(chat, "send_chat", lambda *a, **k: called.__setitem__("n", called["n"] + 1))
    res2 = cm.summarize_session(s["id"], "local")
    assert res2["skipped"] is True and called["n"] == 0


def test_build_context_injects_memory_summary_and_limits_history() -> None:
    cm.add_memory("用户喜欢对话式长剧情", "preference")
    cm.add_memory("小林怕冷，总戴红围巾", "character")
    st = cm.save_memory_settings(recent_rounds=2)
    session = {
        "summary": {
            "characters": ["小林", "阿青"], "relationships": ["青梅竹马"], "timeline": ["车站相遇"],
            "scene": "雨夜车站", "foreshadowing": ["红围巾来历"], "cursor": 10,
        },
        "messages": [],
    }
    history = _msgs(12)  # 只应保留最近 4 条
    msgs = cm.build_context_messages(history, "现在呢？", session=session, settings=st)
    assert msgs[0]["role"] == "system"
    sys_text = msgs[0]["content"]
    assert "【长期记忆" in sys_text and "[偏好] 用户喜欢对话式长剧情" in sys_text
    assert "[人物] 小林怕冷，总戴红围巾" in sys_text
    assert "【长对话剧情摘要" in sys_text
    assert "人物：小林；阿青" in sys_text and "关系：青梅竹马" in sys_text
    assert "时间线：车站相遇" in sys_text and "当前场景：雨夜车站" in sys_text and "伏笔：红围巾来历" in sys_text
    assert [m["content"] for m in msgs[1:-1]] == ["第8条", "第9条", "第10条", "第11条"]
    assert msgs[-1] == {"role": "user", "content": "现在呢？"}

    # 关闭长期记忆：不注入记忆与摘要
    st_off = cm.save_memory_settings(memory_enabled=False)
    msgs_off = cm.build_context_messages(history, "现在呢？", session=session, settings=st_off)
    assert "【长期记忆" not in msgs_off[0]["content"] and "【长对话剧情摘要" not in msgs_off[0]["content"]
    assert msgs_off[0]["content"] == chat.SYSTEM_PROMPT
    assert msgs_off[-1] == {"role": "user", "content": "现在呢？"}


# ---------------- 记忆提取 ----------------
def test_extract_parse_and_candidates(monkeypatch) -> None:
    existing = [{"content": "用户喜欢长剧情", "category": "preference"}]
    parsed = cm.parse_extract_response(
        '```json\n[{"category":"character","content":"小林怕冷"},{"category":"preference","content":"用户喜欢长剧情"},'
        '{"category":"bad","content":"世界规则：夜晚禁灯"},{"category":"plot","content":"  "}, "阿青是医生"]\n```',
        existing=existing,
    )
    assert parsed == [
        {"category": "character", "content": "小林怕冷"},
        {"category": "fact", "content": "世界规则：夜晚禁灯"},
        {"category": "fact", "content": "阿青是医生"},
    ]
    assert cm.parse_extract_response("不是 JSON", existing=existing) == []

    prompt_msgs = cm.make_extract_messages(_msgs(20))
    assert "长期记忆提取助手" in prompt_msgs[0]["content"] and "最多 6 条" in prompt_msgs[0]["content"]

    cm.add_memory("已有记忆", "fact")
    captured = {}

    def fake_send(provider, messages, **kw):
        captured["messages"] = messages
        return json.dumps([
            {"category": "character", "content": "阿青是医生"},
            {"category": "fact", "content": "已有记忆"},
            {"category": "plot", "content": "红围巾是信物"},
        ], ensure_ascii=False)

    monkeypatch.setattr(chat, "send_chat", fake_send)
    cands = cm.extract_memory_candidates("local", _msgs(6), base_url="http://127.0.0.1:11434/v1", model="qwen3:4b")
    assert {c["content"] for c in cands} == {"阿青是医生", "红围巾是信物"}
    assert "长期记忆提取助手" in captured["messages"][0]["content"]


# ---------------- 界面 ----------------
def _ready_ollama(monkeypatch):
    monkeypatch.setattr(chat, "ollama_status", lambda timeout=0.25: {
        "installed": True, "running": True, "models": ["qwen3:4b"],
        "state": "ready", "state_label": "就绪", "detail": "运行中 · 1 个本地模型",
    })
    monkeypatch.setattr(chat, "load_chat_settings", lambda provider: {
        "provider": provider, "base_url": "http://127.0.0.1:11434/v1", "model": "qwen3:4b",
    })
    monkeypatch.setattr(chat, "save_chat_settings", lambda *a, **k: {"provider": "local"})


def test_chat_page_render_scrolls_to_bottom(qtbot, monkeypatch) -> None:
    _ready_ollama(monkeypatch)
    from app.ui.pages.chat_page import ChatPage

    cp = ChatPage()
    qtbot.addWidget(cp)
    cp.resize(900, 700)
    cp.show()
    cp.history = []
    for i in range(12):
        cp.history.append({"role": "user", "content": f"第 {i} 轮：\n" + "\n".join(f"剧情行 {j}" for j in range(8))})
        cp.history.append({"role": "assistant", "content": f"第 {i} 轮回复：\n" + "\n".join(f"回复行 {j}" for j in range(8))})
    cp._render()
    qtbot.wait(50)
    bar = cp.display.verticalScrollBar()
    assert bar.maximum() > 0
    assert bar.value() == bar.maximum()

    # 再次渲染（模拟发送/回复完成后重绘）也不回到顶部
    bar.setValue(0)
    cp._render()
    qtbot.wait(50)
    assert bar.value() == bar.maximum()


def test_chat_page_restores_persisted_session(qtbot, monkeypatch) -> None:
    _ready_ollama(monkeypatch)
    s = cm.create_session()
    cm.append_message(s["id"], "user", "我们继续雨夜车站的剧情")
    cm.append_message(s["id"], "assistant", "阿青抬起头，看着站台的钟。")
    cm.update_session_summary(s["id"], {"characters": ["阿青"], "scene": "雨夜车站", "cursor": 0})

    from app.ui.pages.chat_page import ChatPage

    cp = ChatPage()
    qtbot.addWidget(cp)
    assert len(cp.history) == 2 and "雨夜车站" in cp.history[0]["content"]
    assert "阿青抬起头" in cp.display.toPlainText()
    assert cp.session_combo.count() == 1 and cp.session_combo.currentText() == cm.get_session(s["id"])["title"]
    assert "当前会话：2 条消息" in cp.memory_status_label.text()
    assert "摘要已覆盖 0 条" in cp.memory_status_label.text()


def test_chat_page_session_switch_new_rename_delete_export(qtbot, monkeypatch, tmp_path: Path) -> None:
    _ready_ollama(monkeypatch)
    s1 = cm.create_session()
    cm.append_message(s1["id"], "user", "第一场戏")
    s2 = cm.create_session("第二场")
    cm.append_message(s2["id"], "assistant", "第二场的台词")
    cm.set_active_session(s1["id"])

    from app.ui.pages.chat_page import ChatPage

    cp = ChatPage()
    qtbot.addWidget(cp)
    assert len(cp.history) == 1 and cp.history[0]["content"] == "第一场戏"
    assert cp.session_combo.count() == 2

    # 切换到第二场
    idx = cp.session_combo.findData(s2["id"])
    assert idx >= 0
    cp.switch_to_session(s2["id"])
    assert cp.history == [{"role": "assistant", "content": "第二场的台词"}]
    assert "第二场的台词" in cp.display.toPlainText()

    # 新建
    cp._on_new_session()
    assert cp.history == [] and cp.session_combo.count() == 3 and cp._session["title"] == "新对话"
    cm.append_message(cp._session["id"], "user", "新会话内容")
    # 重命名
    assert cp.rename_current_session("第三场") is True
    assert "第三场" in cp.session_combo.currentText()

    # 导出
    out = tmp_path / "export.md"
    assert cp.export_current_session(str(out)) is True
    txt = out.read_text(encoding="utf-8")
    assert "# 第三场" in txt and "新会话内容" in txt

    # 删除（不确认）
    cur_id = cp._session["id"]
    assert cp.delete_current_session(confirm=False) is True
    assert cp._session["id"] != cur_id and cp.session_combo.count() == 2

    # 清空对话会同步清空持久化会话
    cp.history = [{"role": "user", "content": "临时"}]
    cp._session = cm.append_message(cp._session["id"], "user", "临时")
    cp._on_clear()
    assert cp.history == [] and cm.get_session(cp._session["id"])["messages"] == []


def test_chat_page_remember_toggle_and_memory_dialog(qtbot, monkeypatch) -> None:
    _ready_ollama(monkeypatch)
    cm.create_session()
    from app.ui.chat_memory_dialog import MemoryDialog
    from app.ui.pages.chat_page import ChatPage

    cp = ChatPage()
    qtbot.addWidget(cp)
    assert cp.memory_toggle.isChecked() and cp.summary_toggle.isChecked()

    # 记住当前消息 → 写入长期记忆
    cp.history = [{"role": "assistant", "content": "阿青是码头医生，右手有旧伤。"}]
    cp._render()
    cp._on_remember_current()
    mems = cm.list_memories()
    assert len(mems) == 1 and "阿青是码头医生" in mems[0]["content"]
    assert "长期记忆：1 条" in cp.memory_status_label.text()

    # 关闭长期记忆 / 自动摘要，配置落盘
    cp.memory_toggle.setChecked(False)
    cp.summary_toggle.setChecked(False)
    st = cm.load_memory_settings()
    assert st["memory_enabled"] is False and st["auto_summarize"] is False
    assert "启用 0 条" not in cp.memory_status_label.text()

    # 记忆管理对话框
    dlg = MemoryDialog(cp)
    qtbot.addWidget(dlg)
    assert dlg.list_widget.count() == 1
    assert dlg.add_memory_text("用户喜欢长对话", "preference") is True
    assert dlg.list_widget.count() == 2
    assert cm.delete_memory(mems[0]["id"]) is True
    dlg.refresh()
    assert dlg.list_widget.count() == 1


def test_chat_page_manual_and_auto_memory_extract_confirm(qtbot, monkeypatch) -> None:
    from PySide6.QtWidgets import QMessageBox

    _ready_ollama(monkeypatch)
    cm.create_session()
    from app.ui.pages.chat_page import ChatPage

    cp = ChatPage()
    qtbot.addWidget(cp)
    cands = [{"category": "character", "content": "小林怕冷"}, {"category": "plot", "content": "红围巾是信物"}]

    # 拒绝确认 → 不写入
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.No)
    assert cp._handle_memory_candidates(cands, confirm=True) == 0
    assert cm.list_memories() == []
    # 确认 → 写入并去重
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    assert cp._handle_memory_candidates(cands, confirm=True) == 2
    assert len(cm.list_memories()) == 2
    assert cp._handle_memory_candidates(cands, confirm=False) == 0  # 已存在不重复
    assert "已写入" in cp.status_label.text() or "没有提取" in cp.status_label.text()

    # 手动提取：mock 模型返回候选，走后台 Worker 并确认写入
    monkeypatch.setattr(chat_memory_extract := cm, "extract_memory_candidates", lambda *a, **k: [
        {"category": "world", "content": "度院与东院相邻"}
    ])
    cp.history = [{"role": "user", "content": "补充设定：度院与东院相邻"}]
    assert cp.extract_memories_async(confirm=True) is True
    qtbot.waitUntil(lambda: not cp._busy, timeout=5000)
    assert any(m["content"] == "度院与东院相邻" for m in cm.list_memories())


def test_chat_page_send_injects_memory_summary_and_auto_summarizes(qtbot, monkeypatch) -> None:
    _ready_ollama(monkeypatch)
    st = cm.save_memory_settings(recent_rounds=2, summary_step_messages=2, auto_extract=False)
    cm.add_memory("用户喜欢对话式长剧情", "preference")
    s = cm.create_session("长剧情")
    for i in range(6):
        s = cm.append_message(s["id"], "user" if i % 2 == 0 else "assistant", f"第{i}条")
    cm.update_session_summary(s["id"], {"characters": ["小林"], "scene": "旧场景", "timeline": ["旧事件"], "cursor": 0})
    captured = {"chat": [], "summary": []}

    def fake_send(provider, messages, **kw):
        sys_text = messages[0]["content"]
        if "记忆整理助手" in sys_text:
            captured["summary"].append(messages)
            return json.dumps({
                "characters": ["小林", "阿青"], "relationships": ["同伴"], "timeline": ["旧事件", "来到码头"],
                "scene": "夜晚码头", "foreshadowing": ["红围巾来历"],
            }, ensure_ascii=False)
        raise AssertionError("对话请求应走流式接口")

    def fake_stream(provider, messages, **kw):
        captured["chat"].append(messages)
        on_delta = kw.get("on_delta")
        if callable(on_delta):
            on_delta("阿青把红围巾")
            on_delta("系紧了一些。")
        return "阿青把红围巾系紧了一些。"

    monkeypatch.setattr(chat, "send_chat", fake_send)
    monkeypatch.setattr(chat, "send_chat_stream", fake_stream)
    from app.ui.pages.chat_page import ChatPage

    cp = ChatPage()
    qtbot.addWidget(cp)
    cp.input_edit.setPlainText("他们接下来去哪？")
    cp._on_send()
    qtbot.waitUntil(lambda: len(cp.history) == 8 and any("characters" in json.dumps(x) for x in captured["summary"]), timeout=8000)
    # 发给对话模型的消息里系统提示带长期记忆 + 旧摘要，历史只带最近 4 条（第2..5条）+ 当前提问
    chat_msgs = captured["chat"][0]
    assert "【长期记忆" in chat_msgs[0]["content"] and "用户喜欢对话式长剧情" in chat_msgs[0]["content"]
    assert "【长对话剧情摘要" in chat_msgs[0]["content"] and "人物：小林" in chat_msgs[0]["content"]
    contents = [m["content"] for m in chat_msgs[1:]]
    assert contents == ["第2条", "第3条", "第4条", "第5条", "他们接下来去哪？"]
    # 摘要已自动运行并写回会话
    qtbot.waitUntil(lambda: cm.get_session(s["id"])["summary"]["cursor"] >= 4, timeout=8000)
    qtbot.waitUntil(lambda: not cp._busy, timeout=8000)
    after = cm.get_session(s["id"])
    assert after["summary"]["scene"] == "夜晚码头"
    assert after["summary"]["foreshadowing"] == ["红围巾来历"]
    assert len(after["messages"]) == 8  # 原文完整保留
    assert "摘要已覆盖 4 条" in cp.memory_status_label.text()
    assert "摘要" in cp.status_label.text() or "回复完成" in cp.status_label.text()


def test_chat_page_auto_extract_after_six_messages(qtbot, monkeypatch) -> None:
    from PySide6.QtWidgets import QMessageBox

    _ready_ollama(monkeypatch)
    cm.save_memory_settings(recent_rounds=10, auto_summarize=False, auto_extract=True, auto_extract_confirm=True)
    s = cm.create_session()
    for i in range(4):
        s = cm.append_message(s["id"], "user" if i % 2 == 0 else "assistant", f"旧消息{i}")
    calls = {"n": 0}

    def fake_send(provider, messages, **kw):
        if "长期记忆提取助手" in messages[0]["content"]:
            calls["n"] += 1
            return json.dumps([{"category": "character", "content": "阿青右手有旧伤"}], ensure_ascii=False)
        return "好的。"

    def fake_stream(provider, messages, **kw):
        on_delta = kw.get("on_delta")
        if callable(on_delta):
            on_delta("好的。")
        return "好的。"

    monkeypatch.setattr(chat, "send_chat", fake_send)
    monkeypatch.setattr(chat, "send_chat_stream", fake_stream)
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    from app.ui.pages.chat_page import ChatPage

    cp = ChatPage()
    qtbot.addWidget(cp)
    qtbot.waitUntil(lambda: len(cp.history) == 4, timeout=2000)
    cp.input_edit.setPlainText("阿青的右手怎么了？")
    cp._on_send()
    qtbot.waitUntil(lambda: len(cp.history) == 6, timeout=5000)
    qtbot.waitUntil(lambda: any(m["content"] == "阿青右手有旧伤" for m in cm.list_memories()), timeout=8000)
    assert calls["n"] == 1
    assert "长期记忆：1 条" in cp.memory_status_label.text()
