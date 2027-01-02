"""对话长剧情记忆：会话持久化、滚动摘要（人物/关系/时间线/当前场景/伏笔）与长期记忆库。

存储位置：`JINGYING_CHAT_DIR`（测试隔离用）> 应用数据目录 `chat/`。
- sessions.json：多会话及完整消息（磁盘保留原文，不删除旧消息）
- memories.json：长期记忆条目（可启停、编辑、删除）
- settings.json：记忆开关、最近保留轮数、摘要/记忆字数预算
所有数据仅保存在本机，不随请求发送；发送给模型的只有按预算拼装后的记忆与上下文。
"""

from __future__ import annotations

import copy
import json
import os
import re
import threading
import uuid
from datetime import datetime
from pathlib import Path

from app.engines import chat
from app.runtime.paths import local_appdata_dir

_LOCK = threading.RLock()

MEMORY_CATEGORIES: dict[str, str] = {
    "preference": "偏好",
    "character": "人物",
    "world": "世界观",
    "relationship": "关系",
    "plot": "剧情",
    "fact": "事实",
}

SUMMARY_LIST_KEYS = ("characters", "relationships", "timeline", "foreshadowing")
SUMMARY_KEYS = ("characters", "relationships", "timeline", "scene", "foreshadowing")

DEFAULT_SETTINGS: dict = {
    "memory_enabled": True,
    "auto_summarize": True,
    "auto_extract": True,
    "auto_extract_confirm": True,
    "recent_rounds": 10,
    "summary_step_messages": 4,
    "summary_max_chars": 1200,
    "memory_max_chars": 1200,
}


# ---------------- 存储基础 ----------------
def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def chat_data_dir() -> Path:
    env = os.environ.get("JINGYING_CHAT_DIR", "").strip()
    d = Path(env) if env else (local_appdata_dir() / "chat")
    d.mkdir(parents=True, exist_ok=True)
    return d


def _path(name: str) -> Path:
    return chat_data_dir() / name


def _read_json(name: str, default):
    p = _path(name)
    if not p.exists():
        return copy.deepcopy(default)
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, type(default)) else copy.deepcopy(default)
    except Exception:  # noqa: BLE001
        return copy.deepcopy(default)


def _write_json(name: str, data) -> None:
    p = _path(name)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + f".{uuid.uuid4().hex[:6]}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, p)


def _new_id(prefix: str) -> str:
    return prefix + uuid.uuid4().hex[:10]


# ---------------- 摘要结构 ----------------
def empty_summary(cursor: int = 0) -> dict:
    return {
        "characters": [],
        "relationships": [],
        "timeline": [],
        "scene": "",
        "foreshadowing": [],
        "cursor": int(max(0, cursor)),
        "updated_at": "",
    }


def _clean_list(val) -> list[str]:
    if val is None:
        return []
    if isinstance(val, str):
        val = [val]
    if not isinstance(val, (list, tuple)):
        return []
    out: list[str] = []
    for item in val:
        text = re.sub(r"\s+", " ", str(item or "")).strip()
        if text and text not in out:
            out.append(text[:400])
    return out[:80]


def normalize_summary(raw) -> dict:
    out = empty_summary()
    if not isinstance(raw, dict):
        return out
    for key in SUMMARY_LIST_KEYS:
        out[key] = _clean_list(raw.get(key))
    out["scene"] = re.sub(r"\s+", " ", str(raw.get("scene") or "")).strip()[:800]
    try:
        out["cursor"] = max(0, int(raw.get("cursor") or 0))
    except Exception:  # noqa: BLE001
        out["cursor"] = 0
    out["updated_at"] = str(raw.get("updated_at") or "")
    return out


def summary_has_content(summary: dict | None) -> bool:
    s = normalize_summary(summary)
    return bool(s["characters"] or s["relationships"] or s["timeline"] or s["scene"] or s["foreshadowing"])


def build_summary_block(summary: dict | None) -> str:
    s = normalize_summary(summary)
    lines: list[str] = []
    if s["characters"]:
        lines.append("人物：" + "；".join(s["characters"]))
    if s["relationships"]:
        lines.append("关系：" + "；".join(s["relationships"]))
    if s["timeline"]:
        lines.append("时间线：" + "；".join(s["timeline"]))
    if s["scene"]:
        lines.append("当前场景：" + s["scene"])
    if s["foreshadowing"]:
        lines.append("伏笔：" + "；".join(s["foreshadowing"]))
    return "\n".join(lines)


def _truncate(text: str, max_chars: int) -> str:
    text = str(text or "").strip()
    if max_chars <= 0 or len(text) <= max_chars:
        return text
    return text[: max(0, max_chars - 1)].rstrip() + "…"


# ---------------- 会话存储 ----------------
def _default_sessions() -> dict:
    return {"schema": 1, "active_id": "", "sessions": []}


def _normalize_message(m: dict) -> dict | None:
    if not isinstance(m, dict):
        return None
    role = str(m.get("role") or "")
    content = str(m.get("content") or "")
    if role not in ("user", "assistant") or not content:
        return None
    return {"role": role, "content": content, "ts": str(m.get("ts") or "")}


def _normalize_session(raw: dict) -> dict:
    msgs = []
    for m in raw.get("messages") or []:
        nm = _normalize_message(m)
        if nm:
            msgs.append(nm)
    return {
        "id": str(raw.get("id") or _new_id("s_")),
        "title": str(raw.get("title") or "新对话").strip() or "新对话",
        "title_locked": bool(raw.get("title_locked", False)),
        "created_at": str(raw.get("created_at") or _now()),
        "updated_at": str(raw.get("updated_at") or _now()),
        "messages": msgs,
        "summary": normalize_summary(raw.get("summary")),
    }


def _load_sessions_doc(auto_create: bool = True) -> dict:
    with _LOCK:
        raw = _read_json("sessions.json", _default_sessions())
        sessions = []
        for s in raw.get("sessions") or []:
            if isinstance(s, dict):
                sessions.append(_normalize_session(s))
        doc = {"schema": 1, "active_id": str(raw.get("active_id") or ""), "sessions": sessions}
        if not doc["sessions"] and auto_create:
            s = _normalize_session({"id": _new_id("s_"), "title": "新对话"})
            doc["sessions"].append(s)
            doc["active_id"] = s["id"]
            _write_json("sessions.json", doc)
        if doc["sessions"] and doc["active_id"] not in {s["id"] for s in doc["sessions"]}:
            doc["active_id"] = doc["sessions"][0]["id"]
        return doc


def _save_sessions_doc(doc: dict) -> None:
    with _LOCK:
        _write_json("sessions.json", doc)


def _session_brief(s: dict) -> dict:
    return {
        "id": s["id"], "title": s["title"], "title_locked": bool(s.get("title_locked", False)),
        "created_at": s["created_at"], "updated_at": s["updated_at"],
        "message_count": len(s.get("messages") or []),
        "summary_cursor": int(normalize_summary(s.get("summary"))["cursor"]),
    }


def list_sessions() -> list[dict]:
    doc = _load_sessions_doc()
    items = [_session_brief(s) for s in doc["sessions"]]
    items.sort(key=lambda x: x.get("updated_at") or "", reverse=True)
    return items


def get_active_session_id() -> str:
    return str(_load_sessions_doc().get("active_id") or "")


def set_active_session(session_id: str) -> bool:
    with _LOCK:
        doc = _load_sessions_doc()
        if not any(s["id"] == session_id for s in doc["sessions"]):
            return False
        doc["active_id"] = session_id
        _save_sessions_doc(doc)
        return True


def get_session(session_id: str) -> dict:
    doc = _load_sessions_doc()
    for s in doc["sessions"]:
        if s["id"] == session_id:
            return copy.deepcopy(s)
    raise KeyError(f"会话不存在：{session_id}")


def get_active_session() -> dict:
    doc = _load_sessions_doc()
    for s in doc["sessions"]:
        if s["id"] == doc["active_id"]:
            return copy.deepcopy(s)
    return copy.deepcopy(doc["sessions"][0])


def create_session(title: str = "新对话", session_id: str = "") -> dict:
    with _LOCK:
        doc = _load_sessions_doc(auto_create=False)
        sid = session_id or _new_id("s_")
        while any(s["id"] == sid for s in doc["sessions"]):
            sid = _new_id("s_")
        s = _normalize_session({"id": sid, "title": (title or "新对话").strip() or "新对话"})
        doc["sessions"].insert(0, s)
        doc["active_id"] = sid
        _save_sessions_doc(doc)
        return copy.deepcopy(s)


def ensure_active_session() -> dict:
    return get_active_session()


def rename_session(session_id: str, title: str) -> dict:
    new_title = re.sub(r"\s+", " ", str(title or "")).strip()[:40] or "新对话"
    with _LOCK:
        doc = _load_sessions_doc()
        for s in doc["sessions"]:
            if s["id"] == session_id:
                s["title"] = new_title
                s["title_locked"] = True
                s["updated_at"] = _now()
                _save_sessions_doc(doc)
                return copy.deepcopy(s)
    raise KeyError(f"会话不存在：{session_id}")


def delete_session(session_id: str) -> dict:
    """删除会话；若删空则自动新建一个「新对话」，返回新的活动会话。"""
    with _LOCK:
        doc = _load_sessions_doc()
        doc["sessions"] = [s for s in doc["sessions"] if s["id"] != session_id]
        if not doc["sessions"]:
            s = _normalize_session({"id": _new_id("s_"), "title": "新对话"})
            doc["sessions"].append(s)
        if doc["active_id"] == session_id or doc["active_id"] not in {s["id"] for s in doc["sessions"]}:
            doc["active_id"] = doc["sessions"][0]["id"]
        _save_sessions_doc(doc)
        return copy.deepcopy(next(s for s in doc["sessions"] if s["id"] == doc["active_id"]))


def is_auto_title(title: str) -> bool:
    """判断标题是否仍为系统默认占位（可由模型自动命名覆盖）。"""
    t = str(title or "").strip()
    return (not t) or t == "新对话" or t.startswith("新对话 ") or t.startswith("对话 ")


def fallback_session_title(session: dict | None = None) -> str:
    """不读取对话内容的安全默认标题（模型不可用/超时时使用）。"""
    raw = str((session or {}).get("created_at") or "").strip()
    try:
        dt = datetime.fromisoformat(raw) if raw else datetime.now()
    except Exception:  # noqa: BLE001
        dt = datetime.now()
    return f"对话 {dt.strftime('%m-%d %H:%M')}"


def _clean_generated_title(text: str) -> str:
    t = re.sub(r"\s+", " ", str(text or "")).strip()
    t = t.strip("\"'“”‘’`#*《》[]()（）【】")
    t = re.sub(r"^(标题|会话标题|话题)\s*[:：]\s*", "", t)
    t = re.sub(r"[。.!！?？,，;；:：]+$", "", t).strip()
    return t[:24]


def generate_session_title(
    session_id: str,
    provider: str,
    *,
    base_url: str = "",
    model: str = "",
    api_key: str = "",
    timeout: float = 20.0,
) -> dict:
    """首轮回复后由当前模型为会话生成简短标题，不直接截取第一条用户消息。

    手动重命名过的会话（title_locked=True）永不被覆盖；模型失败/返回空时回退为
    「对话 MM-DD HH:MM」占位标题，同样不暴露首条消息内容。
    """
    session = get_session(session_id)
    if session.get("title_locked") or not is_auto_title(session.get("title", "")):
        return session
    msgs = session.get("messages") or []
    if not msgs:
        return session
    excerpt = []
    for m in msgs[:4]:
        role = "用户" if m.get("role") == "user" else "助手"
        excerpt.append(f"{role}：{str(m.get('content') or '')[:300]}")
    prompt = (
        "请为下面这段对话起一个简短的中文话题标题，要求 6 到 12 个汉字，"
        "只输出标题本身，不要引号、序号或解释。\n\n" + "\n".join(excerpt)
    )
    new_title = ""
    try:
        reply = chat.send_chat(
            provider,
            [{"role": "user", "content": prompt}],
            base_url=base_url,
            model=model,
            api_key=api_key,
            timeout=timeout,
            temperature=0.3,
            max_tokens=48,
        )
        new_title = _clean_generated_title(reply)
    except Exception:  # noqa: BLE001
        new_title = ""
    if not new_title:
        new_title = fallback_session_title(session)
    with _LOCK:
        doc = _load_sessions_doc()
        for s in doc["sessions"]:
            if s["id"] == session_id:
                if s.get("title_locked") or not is_auto_title(s.get("title", "")):
                    return copy.deepcopy(s)
                s["title"] = new_title
                s["updated_at"] = _now()
                _save_sessions_doc(doc)
                return copy.deepcopy(s)
    raise KeyError(f"会话不存在：{session_id}")


def append_message(session_id: str, role: str, content: str) -> dict:
    if role not in ("user", "assistant"):
        raise ValueError(f"未知消息角色：{role}")
    text = str(content or "").strip()
    if not text:
        raise ValueError("消息内容不能为空")
    with _LOCK:
        doc = _load_sessions_doc()
        for s in doc["sessions"]:
            if s["id"] == session_id:
                # v0.19.0：不再直接截取第一条用户消息作为会话名；
                # 首轮回复完成后由 generate_session_title() 调用模型生成，失败回退占位标题。
                s["messages"].append({"role": role, "content": text, "ts": _now()})
                s["updated_at"] = _now()
                _save_sessions_doc(doc)
                return copy.deepcopy(s)
    raise KeyError(f"会话不存在：{session_id}")


def remove_last_message(session_id: str, role: str | None = None) -> dict:
    with _LOCK:
        doc = _load_sessions_doc()
        for s in doc["sessions"]:
            if s["id"] == session_id:
                msgs = s["messages"]
                if msgs and (role is None or msgs[-1].get("role") == role):
                    msgs.pop()
                    s["summary"]["cursor"] = min(int(s["summary"].get("cursor") or 0), max(0, len(msgs) - 2))
                    s["updated_at"] = _now()
                    _save_sessions_doc(doc)
                return copy.deepcopy(s)
    raise KeyError(f"会话不存在：{session_id}")


def delete_message(session_id: str, index: int) -> dict:
    """删除指定下标的单条消息；摘要游标按剩余消息数收敛。"""
    with _LOCK:
        doc = _load_sessions_doc()
        for s in doc["sessions"]:
            if s["id"] == session_id:
                msgs = s["messages"]
                idx = int(index)
                if idx < 0 or idx >= len(msgs):
                    raise IndexError(f"消息下标越界：{index}")
                msgs.pop(idx)
                s["summary"]["cursor"] = min(int(s["summary"].get("cursor") or 0), len(msgs))
                s["updated_at"] = _now()
                _save_sessions_doc(doc)
                return copy.deepcopy(s)
    raise KeyError(f"会话不存在：{session_id}")


def truncate_messages(session_id: str, start_index: int) -> dict:
    """保留 start_index 之前的消息，删除该下标及之后的全部消息（用于编辑重发/重新生成）。"""
    with _LOCK:
        doc = _load_sessions_doc()
        for s in doc["sessions"]:
            if s["id"] == session_id:
                keep = max(0, int(start_index))
                s["messages"] = s["messages"][:keep]
                s["summary"]["cursor"] = min(int(s["summary"].get("cursor") or 0), len(s["messages"]))
                s["updated_at"] = _now()
                _save_sessions_doc(doc)
                return copy.deepcopy(s)
    raise KeyError(f"会话不存在：{session_id}")


def update_session_summary(session_id: str, summary: dict) -> dict:
    with _LOCK:
        doc = _load_sessions_doc()
        for s in doc["sessions"]:
            if s["id"] == session_id:
                s["summary"] = normalize_summary(summary)
                s["updated_at"] = _now()
                _save_sessions_doc(doc)
                return copy.deepcopy(s)
    raise KeyError(f"会话不存在：{session_id}")


def clear_session_messages(session_id: str) -> dict:
    """清空某会话的消息与摘要，保留会话本身（标题重置为「新对话」）。"""
    with _LOCK:
        doc = _load_sessions_doc()
        for s in doc["sessions"]:
            if s["id"] == session_id:
                s["messages"] = []
                s["summary"] = empty_summary()
                s["title"] = "新对话"
                s["title_locked"] = False
                s["updated_at"] = _now()
                _save_sessions_doc(doc)
                return copy.deepcopy(s)
    raise KeyError(f"会话不存在：{session_id}")


def export_session_markdown(session_id: str) -> str:
    s = get_session(session_id)
    lines = [f"# {s['title']}", "", f"- 创建时间：{s['created_at']}", f"- 更新时间：{s['updated_at']}", ""]
    block = build_summary_block(s.get("summary"))
    if block:
        lines += ["## 剧情摘要", "", block, ""]
    lines += ["## 对话", ""]
    for m in s.get("messages") or []:
        who = "你" if m["role"] == "user" else "助手"
        lines.append(f"**{who}：**")
        lines.append("")
        lines.append(m["content"])
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


# ---------------- 设置 ----------------
def load_memory_settings() -> dict:
    raw = _read_json("settings.json", {})
    out = copy.deepcopy(DEFAULT_SETTINGS)
    if isinstance(raw, dict):
        for key in ("memory_enabled", "auto_summarize", "auto_extract", "auto_extract_confirm"):
            if key in raw:
                out[key] = bool(raw[key])
        for key, lo, hi in (("recent_rounds", 2, 50), ("summary_step_messages", 2, 30), ("summary_max_chars", 200, 6000), ("memory_max_chars", 200, 6000)):
            try:
                val = int(raw.get(key, out[key]))
            except Exception:  # noqa: BLE001
                val = out[key]
            out[key] = max(lo, min(hi, val))
    return out


def save_memory_settings(**changes) -> dict:
    with _LOCK:
        cur = load_memory_settings()
        for key, val in changes.items():
            if key not in DEFAULT_SETTINGS:
                continue
            if key in ("memory_enabled", "auto_summarize", "auto_extract", "auto_extract_confirm"):
                cur[key] = bool(val)
            elif key == "recent_rounds":
                cur[key] = max(2, min(50, int(val)))
            elif key == "summary_step_messages":
                cur[key] = max(2, min(30, int(val)))
            else:
                cur[key] = max(200, min(6000, int(val)))
        _write_json("settings.json", cur)
        return cur


# ---------------- 长期记忆库 ----------------
def _normalize_memory(raw: dict) -> dict | None:
    if not isinstance(raw, dict):
        return None
    content = re.sub(r"\s+", " ", str(raw.get("content") or "")).strip()
    if not content:
        return None
    category = str(raw.get("category") or "fact").strip()
    if category not in MEMORY_CATEGORIES:
        category = "fact"
    return {
        "id": str(raw.get("id") or _new_id("m_")),
        "category": category,
        "content": content[:2000],
        "enabled": bool(raw.get("enabled", True)),
        "created_at": str(raw.get("created_at") or _now()),
        "updated_at": str(raw.get("updated_at") or raw.get("created_at") or _now()),
        "source_session_id": str(raw.get("source_session_id") or ""),
        "source_message_index": raw.get("source_message_index"),
    }


def _load_memories_doc() -> dict:
    raw = _read_json("memories.json", {"schema": 1, "memories": []})
    items = []
    for m in raw.get("memories") or []:
        nm = _normalize_memory(m)
        if nm:
            items.append(nm)
    return {"schema": 1, "memories": items}


def list_memories(only_enabled: bool = False) -> list[dict]:
    items = _load_memories_doc()["memories"]
    if only_enabled:
        items = [m for m in items if m.get("enabled", True)]
    return copy.deepcopy(items)


def add_memory(content: str, category: str = "fact", *, source_session_id: str = "", source_message_index: int | None = None) -> dict:
    text = re.sub(r"\s+", " ", str(content or "")).strip()[:2000]
    if not text:
        raise ValueError("记忆内容不能为空")
    cat = category if category in MEMORY_CATEGORIES else "fact"
    with _LOCK:
        doc = _load_memories_doc()
        for m in doc["memories"]:
            if m["content"].strip().lower() == text.lower():
                if not m.get("enabled", True):
                    m["enabled"] = True
                    m["updated_at"] = _now()
                    _write_json("memories.json", doc)
                return copy.deepcopy(m)
        item = {
            "id": _new_id("m_"), "category": cat, "content": text, "enabled": True,
            "created_at": _now(), "updated_at": _now(),
            "source_session_id": source_session_id, "source_message_index": source_message_index,
        }
        doc["memories"].append(item)
        _write_json("memories.json", doc)
        return copy.deepcopy(item)


def add_memories(items: list[dict]) -> list[dict]:
    out: list[dict] = []
    for it in items or []:
        if not isinstance(it, dict):
            continue
        try:
            out.append(add_memory(it.get("content", ""), it.get("category", "fact")))
        except ValueError:
            continue
    return out


def update_memory(memory_id: str, **fields) -> dict:
    with _LOCK:
        doc = _load_memories_doc()
        for m in doc["memories"]:
            if m["id"] == memory_id:
                if "content" in fields:
                    text = re.sub(r"\s+", " ", str(fields["content"] or "")).strip()[:2000]
                    if not text:
                        raise ValueError("记忆内容不能为空")
                    m["content"] = text
                if "category" in fields:
                    cat = str(fields["category"] or "fact")
                    m["category"] = cat if cat in MEMORY_CATEGORIES else "fact"
                if "enabled" in fields:
                    m["enabled"] = bool(fields["enabled"])
                m["updated_at"] = _now()
                _write_json("memories.json", doc)
                return copy.deepcopy(m)
    raise KeyError(f"记忆不存在：{memory_id}")


def delete_memory(memory_id: str) -> bool:
    with _LOCK:
        doc = _load_memories_doc()
        before = len(doc["memories"])
        doc["memories"] = [m for m in doc["memories"] if m["id"] != memory_id]
        if len(doc["memories"]) == before:
            return False
        _write_json("memories.json", doc)
        return True


def clear_memories() -> int:
    with _LOCK:
        doc = _load_memories_doc()
        n = len(doc["memories"])
        doc["memories"] = []
        _write_json("memories.json", doc)
        return n


# ---------------- 上下文拼装 ----------------
def build_memory_prompt_block(memories: list[dict], max_chars: int = 1200) -> str:
    lines: list[str] = []
    grouped: dict[str, list[str]] = {}
    for m in memories or []:
        if not m.get("enabled", True):
            continue
        cat = MEMORY_CATEGORIES.get(str(m.get("category") or "fact"), "事实")
        grouped.setdefault(cat, []).append(str(m.get("content") or "").strip())
    for cat in ("偏好", "人物", "世界观", "关系", "剧情", "事实"):
        if grouped.get(cat):
            lines.append(f"- [{cat}] " + "；".join(grouped[cat]))
    return _truncate("\n".join(lines), max_chars)


def build_context_messages(
    history: list[dict],
    user_text: str,
    *,
    session: dict | None = None,
    settings: dict | None = None,
    system_prompt: str | None = None,
) -> list[dict]:
    """拼装请求消息：系统提示 + 长期记忆 + 当前会话摘要 + 最近若干轮原文 + 当前输入。

    关闭「启用长期记忆」时不注入记忆与摘要，只发送最近原文与当前输入。
    """
    st = settings if settings is not None else load_memory_settings()
    base_system = system_prompt if system_prompt is not None else chat.SYSTEM_PROMPT
    extra: list[str] = []
    if st.get("memory_enabled", True):
        memories = list_memories(only_enabled=True)
        mem_block = build_memory_prompt_block(memories, int(st.get("memory_max_chars", 1200)))
        if mem_block:
            extra.append("【长期记忆（跨会话保存，请延续）】\n" + mem_block)
        summary = (session or {}).get("summary")
        summary_block = build_summary_block(summary) if summary_has_content(summary) else ""
        if summary_block:
            extra.append(
                "【长对话剧情摘要（较早对话压缩）】\n"
                + _truncate(summary_block, int(st.get("summary_max_chars", 1200)))
            )
    system = base_system
    if extra:
        system = (
            base_system
            + "\n\n"
            + "\n\n".join(extra)
            + "\n\n请优先延续以上设定与剧情事实；若与最近对话冲突，以最近对话为准。保持人物、时间线与场景连贯。"
        )
    recent = max(2, int(st.get("recent_rounds", 10))) * 2
    return chat.build_messages(history, user_text, system=system, history_limit=recent)


# ---------------- 长对话滚动摘要 ----------------
def summary_pending_range(session: dict, settings: dict | None = None) -> tuple[int, int, int]:
    """返回 (已摘要游标, 本次应摘要到的结束位置, 待摘要消息数)。"""
    st = settings if settings is not None else load_memory_settings()
    msgs = session.get("messages") or []
    recent_msgs = max(2, int(st.get("recent_rounds", 10))) * 2
    old_end = max(0, len(msgs) - recent_msgs)
    cursor = int(normalize_summary(session.get("summary"))["cursor"])
    cursor = max(0, min(cursor, old_end))
    return cursor, old_end, max(0, old_end - cursor)


def needs_summary(session: dict, settings: dict | None = None) -> bool:
    st = settings if settings is not None else load_memory_settings()
    if not (st.get("memory_enabled", True) and st.get("auto_summarize", True)):
        return False
    _, _, pending = summary_pending_range(session, st)
    return pending >= int(st.get("summary_step_messages", 4))


def make_summary_messages(old_summary: dict | None, new_messages: list[dict]) -> list[dict]:
    prev = normalize_summary(old_summary)
    prev_json = {k: prev[k] for k in SUMMARY_KEYS}
    transcript_lines = []
    budget = 8000
    for m in new_messages or []:
        who = "用户" if m.get("role") == "user" else "助手"
        text = _truncate(str(m.get("content") or ""), 1200)
        piece = f"{who}：{text}"
        if len("\n".join(transcript_lines)) + len(piece) > budget:
            break
        transcript_lines.append(piece)
    sys_msg = (
        "你是“净影工作台”的长对话剧情记忆整理助手。请把“已有摘要”和“新增对话”合并为更新后的剧情记忆。\n"
        "要求：\n"
        "1. 只输出一个合法 JSON 对象，不要 Markdown 代码块或额外解释；\n"
        "2. 字段固定为：characters（人物及关键特征/状态）、relationships（人物关系）、timeline（按时间顺序的关键事件）、scene（当前场景，字符串）、foreshadowing（未回收伏笔）；\n"
        "3. 保留已有摘要中仍然有效的事实，补充新增对话里的新事实，去掉重复与寒暄；\n"
        "4. 每条尽量简短（不超过 60 字），数量控制在每类 12 条以内；没有内容用空数组或空字符串；\n"
        "5. 描述保持客观，不编造未出现的信息。\n"
        "输出示例：{\"characters\":[\"…\"],\"relationships\":[\"…\"],\"timeline\":[\"…\"],\"scene\":\"…\",\"foreshadowing\":[\"…\"]}"
    )
    usr = "【已有摘要】\n" + json.dumps(prev_json, ensure_ascii=False) + "\n\n【新增对话】\n" + "\n".join(transcript_lines)
    return [{"role": "system", "content": sys_msg}, {"role": "user", "content": usr}]


def parse_summary_response(text: str, previous: dict | None = None, new_cursor: int | None = None) -> dict:
    prev = normalize_summary(previous)
    raw = str(text or "").strip()
    raw = re.sub(r"^```(?:json)?\s*", "", raw, flags=re.IGNORECASE)
    raw = re.sub(r"\s*```$", "", raw)
    data = None
    try:
        start, end = raw.find("{"), raw.rfind("}")
        if start >= 0 and end > start:
            data = json.loads(raw[start : end + 1])
    except Exception:  # noqa: BLE001
        data = None
    out = empty_summary(new_cursor if new_cursor is not None else prev["cursor"])
    out["updated_at"] = _now()
    if isinstance(data, dict):
        for key in SUMMARY_LIST_KEYS:
            if key in data:
                out[key] = _clean_list(data.get(key))
            else:
                out[key] = list(prev[key])
        if "scene" in data:
            out["scene"] = re.sub(r"\s+", " ", str(data.get("scene") or "")).strip()[:800]
        else:
            out["scene"] = prev["scene"]
    else:
        # 解析失败：保留旧摘要，把模型输出/原文片段作为摘录追加到时间线，避免摘要游标丢失
        out = copy.deepcopy(prev)
        out["cursor"] = new_cursor if new_cursor is not None else prev["cursor"]
        out["updated_at"] = _now()
        snippet = re.sub(r"\s+", " ", raw).strip()[:300]
        if snippet:
            item = "较早对话摘录：" + snippet
            if item not in out["timeline"]:
                out["timeline"].append(item)
    return out


def summarize_session(
    session_id: str,
    provider: str,
    *,
    base_url: str = "",
    model: str = "",
    api_key: str = "",
    timeout: float = 90.0,
) -> dict:
    """对较早消息做一次滚动摘要（保留最近 recent_rounds 轮原文不动）。"""
    session = get_session(session_id)
    st = load_memory_settings()
    cursor, old_end, pending = summary_pending_range(session, st)
    if old_end <= cursor:
        return {"ok": True, "skipped": True, "session": session, "summary": normalize_summary(session.get("summary"))}
    new_msgs = (session.get("messages") or [])[cursor:old_end]
    prompt_msgs = make_summary_messages(session.get("summary"), new_msgs)
    reply = chat.send_chat(
        provider, prompt_msgs, base_url=base_url, model=model, api_key=api_key,
        timeout=timeout, temperature=0.2, max_tokens=700,
    )
    parsed = parse_summary_response(reply, previous=session.get("summary"), new_cursor=old_end)
    updated = update_session_summary(session_id, parsed)
    return {"ok": True, "skipped": False, "session": updated, "summary": parsed, "cursor": old_end, "covered": pending}


# ---------------- 长期记忆候选提取 ----------------
def make_extract_messages(messages: list[dict]) -> list[dict]:
    lines: list[str] = []
    budget = 6000
    for m in (messages or [])[-12:]:
        who = "用户" if m.get("role") == "user" else "助手"
        piece = f"{who}：{_truncate(str(m.get('content') or ''), 800)}"
        if len("\n".join(lines)) + len(piece) > budget:
            break
        lines.append(piece)
    sys_msg = (
        "你是长期记忆提取助手。请从对话中找出值得跨会话长期记住的稳定信息，例如用户偏好、原创人物设定、世界观规则、人物关系、长期剧情事实或约定。\n"
        "不要提取临时寒暄、一次性问题、密码/API Key 等敏感信息。\n"
        "只输出一个 JSON 数组，每项为 {\"category\": 类别, \"content\": 简洁中文事实}，类别只能是 preference / character / world / relationship / plot / fact；最多 6 条；没有则输出 []。不要输出额外解释。"
    )
    return [{"role": "system", "content": sys_msg}, {"role": "user", "content": "\n".join(lines)}]


def parse_extract_response(text: str, existing: list[dict] | None = None) -> list[dict]:
    raw = str(text or "").strip()
    raw = re.sub(r"^```(?:json)?\s*", "", raw, flags=re.IGNORECASE)
    raw = re.sub(r"\s*```$", "", raw)
    items = None
    try:
        start, end = raw.find("["), raw.rfind("]")
        if start >= 0 and end > start:
            items = json.loads(raw[start : end + 1])
    except Exception:  # noqa: BLE001
        items = None
    if isinstance(items, dict):
        items = [items]
    if not isinstance(items, list):
        return []
    seen = {str(m.get("content") or "").strip().lower() for m in (existing or []) if isinstance(m, dict)}
    out: list[dict] = []
    for it in items:
        if len(out) >= 6:
            break
        if isinstance(it, str):
            it = {"category": "fact", "content": it}
        if not isinstance(it, dict):
            continue
        content = re.sub(r"\s+", " ", str(it.get("content") or "")).strip()[:400]
        cat = str(it.get("category") or "fact").strip()
        if cat not in MEMORY_CATEGORIES:
            cat = "fact"
        if not content:
            continue
        key = content.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append({"category": cat, "content": content})
    return out


def extract_memory_candidates(
    provider: str,
    messages: list[dict],
    *,
    base_url: str = "",
    model: str = "",
    api_key: str = "",
    timeout: float = 60.0,
) -> list[dict]:
    prompt_msgs = make_extract_messages(messages)
    reply = chat.send_chat(
        provider, prompt_msgs, base_url=base_url, model=model, api_key=api_key,
        timeout=timeout, temperature=0.1, max_tokens=500,
    )
    return parse_extract_response(reply, existing=list_memories())


__all__ = [
    "DEFAULT_SETTINGS",
    "MEMORY_CATEGORIES",
    "SUMMARY_KEYS",
    "add_memories",
    "add_memory",
    "append_message",
    "build_context_messages",
    "build_memory_prompt_block",
    "build_summary_block",
    "chat_data_dir",
    "clear_memories",
    "clear_session_messages",
    "create_session",
    "delete_memory",
    "delete_session",
    "empty_summary",
    "ensure_active_session",
    "export_session_markdown",
    "extract_memory_candidates",
    "get_active_session",
    "get_active_session_id",
    "get_session",
    "list_memories",
    "fallback_session_title",
    "generate_session_title",
    "get_active_session",
    "get_active_session_id",
    "is_auto_title",
    "list_sessions",
    "load_memory_settings",
    "make_extract_messages",
    "make_summary_messages",
    "needs_summary",
    "normalize_summary",
    "parse_extract_response",
    "parse_summary_response",
    "remove_last_message",
    "rename_session",
    "save_memory_settings",
    "set_active_session",
    "summarize_session",
    "summary_has_content",
    "summary_pending_range",
    "update_memory",
    "update_session_summary",
]
