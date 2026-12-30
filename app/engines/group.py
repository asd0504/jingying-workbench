"""小组联动引擎：局域网小组会话、分工任务板与同网络文件上传服务。

设计要点：
- 纯标准库 HTTP 服务（http.server + threading），不依赖外网与云服务；
- 发起端（本工作台）创建会话并显示局域网地址与 6 位房间码；
- 同一 Wi‑Fi/局域网内的成员用浏览器加入、选择分工、上传素材；
- 发起端可把上传文件分配给成员并指定工作台功能：
  - 自动任务（快速高清/格式转换/文稿净化/分离音视频/两个串联预设）由 `process_auto_tasks` 顺序执行；
  - 人工任务（去水印/AI 换装/质检整理）在对应功能页处理，成员或发起端可标记完成；
- 会话状态保存在 `<session_dir>/session.json`，上传与输出分别在 `uploads/`、`outputs/`，不修改源文件。
"""

from __future__ import annotations

import json
import os
import re
import secrets
import socket
import tempfile
import threading
import uuid
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, quote, urlparse

from app.engines.batch import ALL_INPUT_SUFFIXES, run_workflow
from app.engines.common import CancelledError

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SESSION_DIR = PROJECT_ROOT / "outputs" / "group_session"
SESSION_VERSION = 1
DEFAULT_MAX_UPLOAD_BYTES = 2 * 1024 * 1024 * 1024  # 单文件 2 GB
_ROOM_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


def generate_room_code(length: int = 6) -> str:
    return "".join(secrets.choice(_ROOM_ALPHABET) for _ in range(length))


# 小组分工：id -> 显示名 / 是否由批量引擎自动处理 / 对应工作流 / 对应工作台页面索引
GROUP_FUNCTIONS: dict[str, dict[str, Any]] = {
    "upload": {"label": "素材上传 / 整理", "auto": False, "workflow": None, "page": None,
               "desc": "只负责收集、整理与上传素材"},
    "watermark": {"label": "去水印（人工框选）", "auto": False, "workflow": None, "page": 0,
                  "desc": "在去水印页人工框选区域后处理"},
    "hd": {"label": "快速高清", "auto": True, "workflow": "hd", "page": None,
           "desc": "Lanczos 快速放大图片 / 视频"},
    "ai_superres": {"label": "AI 超分（Real-ESRGAN）", "auto": True, "workflow": "ai_superres", "page": None,
                    "desc": "Real-ESRGAN 分块推理放大（模型需先下载）"},
    "privacy_mask": {"label": "隐私打码（自动人脸 / 敏感文字）", "auto": True, "workflow": "privacy_mask", "page": None,
                     "desc": "自动人脸与敏感文字马赛克打码（需先下载 YuNet + RapidOCR 模型）"},
    "privacy": {"label": "隐私打码（人工确认）", "auto": False, "workflow": None, "page": 14,
                "desc": "在隐私打码页预览并确认打码样式后导出"},
    "convert": {"label": "格式转换", "auto": True, "workflow": "convert", "page": None,
                "desc": "图片 / 音频 / 视频 / 文稿常用格式互转"},
    "doc_clean": {"label": "文稿净化", "auto": True, "workflow": "doc_clean", "page": None,
                  "desc": "文稿格式修正 + 去 AI 格式与水印"},
    "doc_html": {"label": "文稿净化 → HTML", "auto": True, "workflow": "doc_html", "page": None,
                 "desc": "先净化文稿再转 HTML"},
    "av_split": {"label": "分离音视频", "auto": True, "workflow": "av_split", "page": None,
                 "desc": "导出无声视频与独立音轨"},
    "hd_webp": {"label": "图片高清 → WebP", "auto": True, "workflow": "hd_webp", "page": None,
                "desc": "短边 1080 后转 WebP"},
    "outfit": {"label": "AI 换装（仅 AI 图）", "auto": False, "workflow": None, "page": 4,
               "desc": "仅限 AI 生成图的服装局部重绘"},
    "review": {"label": "质检 / 整理", "auto": False, "workflow": None, "page": None,
               "desc": "检查结果、整理输出文件"},
}

TASK_STATUS_LABELS = {
    "pending": "待处理",
    "running": "处理中",
    "done": "已完成",
    "failed": "失败",
}


def function_label(function_id: str) -> str:
    return str((GROUP_FUNCTIONS.get(function_id) or {}).get("label") or function_id)


def sanitize_upload_name(original: str) -> str:
    """去掉路径与控制字符，只保留安全的显示文件名（不改变扩展名大小写）。"""
    raw = str(original or "").replace("\\", "/").split("/")[-1]
    raw = re.sub(r"[\x00-\x1f\x7f]", "", raw).strip().strip(".")
    if not raw:
        raw = "upload.bin"
    if len(raw) > 120:
        suffix = Path(raw).suffix[:16]
        raw = Path(raw).stem[: max(1, 110 - len(suffix))] + suffix
    return raw


def _resolve_inside(base: Path, rel: str) -> Path:
    base_res = base.resolve()
    target = (base_res / rel).resolve()
    try:
        target.relative_to(base_res)
    except ValueError as exc:
        raise PermissionError("非法文件路径") from exc
    return target


class GroupStore:
    """线程安全的会话存储：成员、上传记录、分工任务与 JSON 持久化。"""

    def __init__(self, session_dir: str | os.PathLike[str], *, session_name: str = "净影小组协作") -> None:
        self.dir = Path(session_dir)
        self.uploads_dir = self.dir / "uploads"
        self.outputs_dir = self.dir / "outputs"
        self.session_file = self.dir / "session.json"
        self._lock = threading.RLock()
        self.dir.mkdir(parents=True, exist_ok=True)
        self.uploads_dir.mkdir(parents=True, exist_ok=True)
        self.outputs_dir.mkdir(parents=True, exist_ok=True)
        name = str(session_name or "").strip()[:40] or "净影小组协作"
        if self.session_file.exists():
            try:
                data = json.loads(self.session_file.read_text(encoding="utf-8"))
            except Exception as exc:  # noqa: BLE001
                raise ValueError(f"会话文件损坏，无法读取：{exc}") from exc
            if not isinstance(data, dict) or "members" not in data or "uploads" not in data:
                raise ValueError("会话文件格式不正确")
            data.setdefault("version", SESSION_VERSION)
            data.setdefault("session_id", _new_id("grp"))
            data.setdefault("room_code", generate_room_code())
            data.setdefault("created_at", _now_iso())
            data.setdefault("uploads", [])
            data.setdefault("members", [])
            data["name"] = name
            self.data = data
        else:
            self.data = {
                "version": SESSION_VERSION,
                "session_id": _new_id("grp"),
                "name": name,
                "room_code": generate_room_code(),
                "created_at": _now_iso(),
                "members": [],
                "uploads": [],
            }
        self._persist()

    # ---------- 基础 ----------
    @property
    def room_code(self) -> str:
        with self._lock:
            return str(self.data["room_code"])

    @property
    def name(self) -> str:
        with self._lock:
            return str(self.data["name"])

    def _persist(self) -> None:
        with self._lock:
            tmp = self.session_file.with_name(self.session_file.name + ".tmp")
            tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, self.session_file)

    def _find_member(self, member_id: str) -> dict[str, Any] | None:
        for m in self.data["members"]:
            if m.get("id") == member_id:
                return m
        return None

    def _find_upload(self, upload_id: str) -> dict[str, Any] | None:
        for u in self.data["uploads"]:
            if u.get("id") == upload_id:
                return u
        return None

    def get_member(self, member_id: str) -> dict[str, Any]:
        with self._lock:
            m = self._find_member(str(member_id))
            if m is None:
                raise ValueError("成员不存在，请重新加入小组")
            return json.loads(json.dumps(m))

    @staticmethod
    def _validate_name(raw: str, label: str, max_len: int) -> str:
        name = re.sub(r"[\x00-\x1f\x7f]", "", str(raw or "")).strip()
        if not name:
            raise ValueError(f"{label}不能为空")
        if len(name) > max_len:
            raise ValueError(f"{label}不能超过 {max_len} 个字符")
        return name

    @staticmethod
    def _validate_function(function_id: str) -> str:
        fid = str(function_id or "upload").strip()
        if fid not in GROUP_FUNCTIONS:
            raise ValueError(f"未知的分工功能：{fid}")
        return fid

    # ---------- 成员 ----------
    def join_member(self, raw_name: str, function_id: str = "upload") -> dict[str, Any]:
        name = self._validate_name(raw_name, "成员名字", 24)
        fid = self._validate_function(function_id)
        with self._lock:
            for m in self.data["members"]:
                if m.get("name") == name:
                    return json.loads(json.dumps(m))
            member = {
                "id": _new_id("m"),
                "name": name,
                "function": fid,
                "joined_at": _now_iso(),
            }
            self.data["members"].append(member)
            self._persist()
            return json.loads(json.dumps(member))

    def update_member_function(self, member_id: str, function_id: str) -> dict[str, Any]:
        fid = self._validate_function(function_id)
        with self._lock:
            m = self._find_member(member_id)
            if m is None:
                raise ValueError("成员不存在")
            m["function"] = fid
            self._persist()
            return json.loads(json.dumps(m))

    # ---------- 上传 ----------
    def allocate_stored_name(self, original_name: str) -> tuple[str, str]:
        """校验并返回 (安全显示文件名, 存储文件名)。存储文件名带随机前缀，避免覆盖。"""
        safe = sanitize_upload_name(original_name)
        suffix = Path(safe).suffix.lower()
        if suffix not in ALL_INPUT_SUFFIXES:
            raise ValueError(
                "不支持的文件格式：" + (suffix or "无扩展名") +
                "（支持图片 / 音频 / 视频 / GIF / 文稿 DOCX·TXT·MD·HTML·RTF）"
            )
        return safe, f"{uuid.uuid4().hex[:10]}_{safe}"

    def add_upload(self, uploader_id: str, display_name: str, stored_name: str, size: int) -> dict[str, Any]:
        if Path(stored_name).name != stored_name:
            raise ValueError("存储文件名不合法")
        with self._lock:
            if self._find_member(uploader_id) is None:
                raise ValueError("上传者不存在，请重新加入小组")
            record = {
                "id": _new_id("f"),
                "name": display_name,
                "size": int(size),
                "uploader_id": uploader_id,
                "stored": f"uploads/{stored_name}",
                "uploaded_at": _now_iso(),
                "task": None,
                "history": [],
            }
            self.data["uploads"].append(record)
            self._persist()
            return json.loads(json.dumps(record))

    def upload_path(self, upload_id: str) -> Path:
        with self._lock:
            u = self._find_upload(upload_id)
            if u is None:
                raise FileNotFoundError("上传记录不存在")
            path = _resolve_inside(self.dir, str(u["stored"]))
        if not path.is_file():
            raise FileNotFoundError("上传文件已被移动或删除")
        return path

    def output_path(self, upload_id: str) -> Path:
        with self._lock:
            u = self._find_upload(upload_id)
            if u is None:
                raise FileNotFoundError("上传记录不存在")
            task = u.get("task") or {}
            output = task.get("output")
            if not output:
                raise FileNotFoundError("该任务还没有输出文件")
            path = _resolve_inside(self.dir, str(output))
        if not path.is_file():
            raise FileNotFoundError("输出文件不存在")
        return path

    # ---------- 分工任务 ----------
    def assign_task(self, upload_id: str, assignee_id: str, function_id: str) -> dict[str, Any]:
        fid = self._validate_function(function_id)
        with self._lock:
            u = self._find_upload(upload_id)
            if u is None:
                raise ValueError("上传记录不存在")
            if self._find_member(assignee_id) is None:
                raise ValueError("请选择负责成员")
            previous = u.get("task")
            if previous:
                history = u.setdefault("history", [])
                history.append(previous)
                # 只保留最近 20 条历史，避免 session.json 无限增长
                if len(history) > 20:
                    del history[: len(history) - 20]
            now = _now_iso()
            task = {
                "id": _new_id("t"),
                "assignee_id": assignee_id,
                "function": fid,
                "status": "pending",
                "message": "待处理" if GROUP_FUNCTIONS[fid]["auto"] else "待成员在对应功能页处理",
                "output": None,
                "created_at": now,
                "updated_at": now,
            }
            u["task"] = task
            self._persist()
            return json.loads(json.dumps(task))

    def set_task_status(
        self,
        upload_id: str,
        status: str,
        *,
        actor_id: str | None = None,
        message: str | None = None,
    ) -> dict[str, Any]:
        """更新任务状态。actor_id 非空时按成员身份校验（仅人工任务、且必须分配给本人）。"""
        if status not in ("pending", "running", "done"):
            raise ValueError("不支持的任务状态")
        with self._lock:
            u = self._find_upload(upload_id)
            if u is None:
                raise ValueError("上传记录不存在")
            task = u.get("task")
            if not task:
                raise ValueError("该素材尚未分配任务")
            fid = str(task.get("function") or "")
            if actor_id is not None:
                if GROUP_FUNCTIONS.get(fid, {}).get("auto"):
                    raise ValueError("该任务由发起端自动处理，成员无需手动更新状态")
                if task.get("assignee_id") != actor_id:
                    raise PermissionError("该任务未分配给你，不能修改状态")
            task["status"] = status
            task["message"] = message if message is not None else {
                "pending": "待处理",
                "running": "成员处理中",
                "done": "已完成",
            }[status]
            task["updated_at"] = _now_iso()
            self._persist()
            return json.loads(json.dumps(task))

    def _update_task_fields(self, upload_id: str, **fields: Any) -> dict[str, Any]:
        with self._lock:
            u = self._find_upload(upload_id)
            if u is None:
                raise ValueError("上传记录不存在")
            task = u.get("task")
            if not task:
                raise ValueError("该素材尚未分配任务")
            task.update(fields)
            task["updated_at"] = _now_iso()
            self._persist()
            return json.loads(json.dumps(task))

    def runnable_auto_items(self) -> list[tuple[str, str, str]]:
        """返回待处理/失败可重试的自动任务：(upload_id, 输入路径, 功能 id)。"""
        with self._lock:
            out: list[tuple[str, str, str]] = []
            for u in self.data["uploads"]:
                task = u.get("task") or {}
                fid = str(task.get("function") or "")
                meta = GROUP_FUNCTIONS.get(fid) or {}
                if not meta.get("auto"):
                    continue
                if task.get("status") not in ("pending", "failed"):
                    continue
                out.append((str(u["id"]), str(_resolve_inside(self.dir, str(u["stored"]))), fid))
            return out

    # ---------- 状态快照 ----------
    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            names = {str(m["id"]): str(m["name"]) for m in self.data["members"]}
            members = []
            for m in self.data["members"]:
                item = dict(m)
                item["function_label"] = function_label(str(m.get("function") or "upload"))
                members.append(item)
            uploads_out = []
            done = failed = pending = unassigned = 0
            for u in self.data["uploads"]:
                task = u.get("task")
                task_out = None
                if task:
                    t = dict(task)
                    t["assignee_name"] = names.get(str(task.get("assignee_id")), "（已移除成员）")
                    t["function_label"] = function_label(str(task.get("function") or ""))
                    t["auto"] = bool((GROUP_FUNCTIONS.get(str(task.get("function") or "")) or {}).get("auto"))
                    output = task.get("output")
                    t["output_name"] = Path(str(output)).name if output else ""
                    has_output = False
                    if output:
                        try:
                            has_output = _resolve_inside(self.dir, str(output)).is_file()
                        except PermissionError:
                            has_output = False
                    t["has_output"] = has_output
                    task_out = t
                    st = str(task.get("status") or "pending")
                    if st == "done":
                        done += 1
                    elif st == "failed":
                        failed += 1
                    elif st == "pending":
                        pending += 1
                else:
                    unassigned += 1
                uploads_out.append({
                    "id": u["id"],
                    "name": u["name"],
                    "size": u.get("size", 0),
                    "uploader_id": u.get("uploader_id"),
                    "uploader_name": names.get(str(u.get("uploader_id")), "未知成员"),
                    "uploaded_at": u.get("uploaded_at"),
                    "task": task_out,
                })
            functions = [
                {"id": fid, "label": meta["label"], "auto": bool(meta["auto"]),
                 "desc": meta.get("desc", ""), "page": meta.get("page")}
                for fid, meta in GROUP_FUNCTIONS.items()
            ]
            return {
                "version": SESSION_VERSION,
                "session_id": self.data.get("session_id"),
                "name": self.data.get("name"),
                "created_at": self.data.get("created_at"),
                "members": members,
                "uploads": uploads_out,
                "functions": functions,
                "allowed_suffixes": sorted(ALL_INPUT_SUFFIXES),
                "stats": {
                    "members": len(members),
                    "uploads": len(uploads_out),
                    "done": done,
                    "failed": failed,
                    "pending": pending,
                    "unassigned": unassigned,
                },
            }


def process_auto_tasks(
    store: GroupStore,
    *,
    progress_cb: Callable[[int, int, str], None] | None = None,
    cancel_event: threading.Event | None = None,
    task_cb: Callable[[str, str, str], None] | None = None,
) -> dict[str, int]:
    """顺序执行所有待处理的自动分工任务；单个任务失败不影响其他任务。"""
    items = store.runnable_auto_items()
    total = len(items)
    summary = {"total": total, "done": 0, "failed": 0, "cancelled": 0}
    work_dir = Path(tempfile.gettempdir()) / "jingying_group_tmp"

    def emit_progress(done_units: int, msg: str = "") -> None:
        if progress_cb:
            progress_cb(int(done_units), max(1, total * 100), msg)

    if total == 0:
        emit_progress(0, "没有待处理的自动任务")
        return summary
    emit_progress(0, f"共 {total} 个自动任务，准备开始…")

    for i, (upload_id, input_path, fid) in enumerate(items):
        if cancel_event is not None and cancel_event.is_set():
            summary["cancelled"] = total - i
            emit_progress(i * 100, f"已取消（完成 {i}/{total} 个）")
            return summary
        meta = GROUP_FUNCTIONS[fid]
        workflow = str(meta.get("workflow") or "")
        base = i * 100
        try:
            store._update_task_fields(upload_id, status="running", message="处理中", output=None)
            if task_cb:
                task_cb(upload_id, "running", "处理中")
            emit_progress(base, f"[{i + 1}/{total}] 开始：{Path(input_path).name} · {meta['label']}")

            def on_step(pct: int, msg: str = "", _i: int = i, _base: int = base, _name: str = Path(input_path).name) -> None:
                pct_i = max(0, min(100, int(pct)))
                emit_progress(_base + pct_i, f"[{_i + 1}/{total}] {_name} · {msg or f'{pct_i}%'}")

            outs = run_workflow(
                input_path,
                workflow,
                output_dir=store.outputs_dir,
                work_dir=work_dir,
                progress_cb=on_step,
                cancel_event=cancel_event,
            )
            if not outs:
                raise RuntimeError("任务未生成输出文件")
            out_path = Path(outs[0]).resolve()
            try:
                rel = out_path.relative_to(store.dir.resolve()).as_posix()
            except ValueError as exc:
                raise RuntimeError("输出文件不在会话目录内") from exc
            store._update_task_fields(upload_id, status="done", message=out_path.name, output=rel)
            summary["done"] += 1
            if task_cb:
                task_cb(upload_id, "done", out_path.name)
            emit_progress(base + 100, f"[{i + 1}/{total}] 完成：{out_path.name}")
        except CancelledError:
            store._update_task_fields(upload_id, status="pending", message="已取消")
            if task_cb:
                task_cb(upload_id, "pending", "已取消")
            summary["cancelled"] = total - i
            emit_progress(base + 100, f"已取消（完成 {i}/{total} 个）")
            return summary
        except Exception as exc:  # noqa: BLE001 - 单任务失败不中断队列
            msg = str(exc) or exc.__class__.__name__
            store._update_task_fields(upload_id, status="failed", message=msg)
            summary["failed"] += 1
            if task_cb:
                task_cb(upload_id, "failed", msg)
            emit_progress(base + 100, f"[{i + 1}/{total}] 失败：{Path(input_path).name} · {msg[:80]}")

    emit_progress(total * 100, "小组自动任务处理完成")
    return summary


# ---------- 局域网地址 ----------
def get_lan_ip() -> str:
    """尽力获取本机在局域网中的 IPv4；失败时退回 127.0.0.1。"""
    for target in ("10.255.255.255", "172.16.0.1", "192.168.0.1"):
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                s.connect((target, 1))
                ip = s.getsockname()[0]
            finally:
                s.close()
            if ip and not ip.startswith("127.") and not ip.startswith("169.254."):
                return ip
        except OSError:
            continue
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = str(info[4][0])
            if ip and not ip.startswith("127.") and not ip.startswith("169.254."):
                return ip
    except OSError:
        pass
    return "127.0.0.1"


# ---------- HTTP 客户端页面 ----------
_CLIENT_HTML_TEMPLATE = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>净影 · 小组联动</title>
<style>
:root{--bg:#f3f6fb;--card:#ffffff;--text:#162033;--muted:#64748b;--line:#e2e8f0;--accent:#2563eb;--accent-soft:#eff6ff;--ok:#15803d;--ok-bg:#ecfdf5;--warn:#b45309;--warn-bg:#fffbeb;--bad:#b91c1c;--bad-bg:#fef2f2;--run:#1d4ed8;--run-bg:#eff6ff}
*{box-sizing:border-box}
body{margin:0;font-family:"Microsoft YaHei UI","PingFang SC","Segoe UI",system-ui,sans-serif;color:var(--text);background:linear-gradient(180deg,#eef4ff 0,#f3f6fb 220px,#f3f6fb 100%);min-height:100vh}
.wrap{max-width:1000px;margin:0 auto;padding:22px 16px 48px}
.hero{display:flex;justify-content:space-between;align-items:center;gap:12px;margin-bottom:18px;flex-wrap:wrap}
.brand{font-size:24px;font-weight:800;letter-spacing:.5px}
.sub{color:var(--muted);font-size:13px;margin-top:4px}
.hero-right{display:flex;gap:8px;flex-wrap:wrap}
.pill{display:inline-flex;align-items:center;padding:5px 11px;border-radius:999px;font-size:12px;font-weight:700;border:1px solid var(--line);background:var(--card)}
.pill.ok{color:var(--ok);background:var(--ok-bg);border-color:#bbf7d0}
.pill.off{color:var(--bad);background:var(--bad-bg);border-color:#fecaca}
.card{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:18px;margin-bottom:14px;box-shadow:0 8px 26px rgba(30,64,175,.06)}
h2{font-size:16px;margin:0 0 12px}
.muted{color:var(--muted);font-size:13px}
.small{font-size:12px}
.hidden{display:none!important}
label{display:block;font-size:13px;color:var(--muted);margin:10px 0 4px}
input,select{width:100%;padding:10px 12px;border:1px solid var(--line);border-radius:10px;font-size:15px;background:#fff;color:var(--text);outline:none}
input:focus,select:focus{border-color:var(--accent);box-shadow:0 0 0 3px rgba(37,99,235,.12)}
button{border:1px solid var(--line);background:#fff;color:var(--text);padding:9px 16px;border-radius:10px;font-size:14px;font-weight:600;cursor:pointer;font-family:inherit}
button:hover{border-color:#cbd5e1;background:#f8fafc}
button.primary{background:var(--accent);border-color:var(--accent);color:#fff;width:100%;margin-top:16px;padding:11px 16px}
button.primary:hover{background:#1d4ed8}
button.small-btn{width:auto;padding:6px 12px;font-size:12px;margin:0}
button:disabled{opacity:.55;cursor:not-allowed}
.join{max-width:440px;margin:24px auto}
.err{color:var(--bad);font-size:13px;min-height:20px;margin-top:8px}
.stats{display:grid;grid-template-columns:repeat(3,1fr);gap:12px;margin-bottom:14px}
.stat{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:14px 16px}
.stat b{font-size:24px;display:block;line-height:1.2}
.stat span{color:var(--muted);font-size:12px}
.row-between{display:flex;justify-content:space-between;align-items:center;gap:10px;margin-bottom:10px}
.row-between h2{margin:0}
.me{color:var(--accent);background:var(--accent-soft);padding:4px 10px;border-radius:999px;font-size:12px;font-weight:700}
.drop{border:2px dashed #bfdbfe;border-radius:14px;padding:22px 14px;text-align:center;background:#f8fbff;transition:.15s}
.drop.over{background:var(--accent-soft);border-color:var(--accent)}
.drop button{width:auto;margin-top:10px;background:var(--accent);border-color:var(--accent);color:#fff}
.queue{margin-top:10px;display:flex;flex-direction:column;gap:8px}
.qitem{border:1px solid var(--line);border-radius:10px;padding:8px 10px;background:#fbfdff}
.qhead{display:flex;justify-content:space-between;gap:10px;font-size:13px}
.qbar{height:6px;border-radius:6px;background:#e2e8f0;margin-top:6px;overflow:hidden}
.qbar>i{display:block;height:100%;width:0;background:var(--accent);transition:width .15s}
.qitem.ok .qbar>i{background:var(--ok)}
.qitem.err .qbar>i{background:var(--bad)}
.members{display:flex;flex-wrap:wrap;gap:8px}
.member{display:flex;align-items:center;gap:8px;border:1px solid var(--line);border-radius:12px;padding:8px 10px;background:#fbfdff}
.avatar{width:28px;height:28px;border-radius:50%;background:var(--accent-soft);color:var(--accent);display:grid;place-items:center;font-weight:800;font-size:13px}
.member .mname{font-weight:700;font-size:13px}
.member .mfunc{font-size:11px;color:var(--muted)}
.tasks{display:flex;flex-direction:column;gap:10px}
.task{border:1px solid var(--line);border-radius:12px;padding:12px;background:#fbfdff}
.task-top{display:flex;justify-content:space-between;gap:10px;align-items:flex-start;flex-wrap:wrap}
.fname{font-weight:700;word-break:break-all}
.badges{display:flex;gap:6px;flex-wrap:wrap;margin-top:8px}
.badge{font-size:12px;padding:3px 9px;border-radius:999px;background:#f1f5f9;color:#475569;font-weight:600}
.badge.pending{background:var(--warn-bg);color:var(--warn)}
.badge.running{background:var(--run-bg);color:var(--run)}
.badge.done{background:var(--ok-bg);color:var(--ok)}
.badge.failed{background:var(--bad-bg);color:var(--bad)}
.task-msg{font-size:12px;color:var(--muted);margin-top:7px;word-break:break-all}
.task-actions{display:flex;gap:8px;flex-wrap:wrap;margin-top:10px}
.task-actions a,.task-actions button{font-size:12px;padding:6px 10px;border-radius:8px;border:1px solid var(--line);background:#fff;color:var(--text);text-decoration:none;cursor:pointer}
.task-actions a.primary-link{background:var(--accent);color:#fff;border-color:var(--accent)}
.empty{color:var(--muted);font-size:13px;padding:16px 4px;text-align:center}
@media(max-width:640px){.wrap{padding:14px 10px 36px}.brand{font-size:20px}.stats{gap:8px}.stat{padding:11px}.stat b{font-size:20px}.card{padding:14px}}
</style>
</head>
<body>
<div class="wrap">
  <header class="hero">
    <div>
      <div class="brand">净影 · 小组联动</div>
      <div class="sub" id="sessionSub">同一局域网内上传素材、按分工协作处理</div>
    </div>
    <div class="hero-right">
      <span class="pill" id="roomBadge">房间 --</span>
      <span class="pill" id="netBadge">连接中</span>
    </div>
  </header>

  <section id="joinCard" class="card join hidden">
    <h2>加入小组</h2>
    <p class="muted" style="margin-top:0">输入发起端界面显示的 6 位房间码，填写名字后加入。</p>
    <label for="joinRoom">房间码</label>
    <input id="joinRoom" maxlength="8" placeholder="例如 AB12CD" autocomplete="off">
    <label for="joinName">你的名字</label>
    <input id="joinName" maxlength="24" placeholder="例如 小王" autocomplete="off">
    <label for="joinFunc">倾向分工（发起端可再调整）</label>
    <select id="joinFunc"></select>
    <button id="joinBtn" class="primary">加入小组</button>
    <div id="joinError" class="err"></div>
  </section>

  <main id="app" class="hidden">
    <div class="stats">
      <div class="stat"><b id="statMembers">0</b><span>小组成员</span></div>
      <div class="stat"><b id="statUploads">0</b><span>已上传素材</span></div>
      <div class="stat"><b id="statDone">0</b><span>已完成任务</span></div>
    </div>

    <section class="card">
      <div class="row-between">
        <h2>上传素材</h2>
        <span class="me" id="meBadge"></span>
      </div>
      <div id="dropZone" class="drop">
        <div>把文件拖到这里，或</div>
        <button id="pickBtn" type="button">选择文件</button>
        <input id="fileInput" type="file" multiple hidden>
      </div>
      <div class="muted small" id="uploadNote"></div>
      <div id="queue" class="queue"></div>
    </section>

    <section class="card">
      <h2>分工成员</h2>
      <div id="members" class="members"></div>
    </section>

    <section class="card">
      <div class="row-between">
        <h2>素材与任务</h2>
        <button id="refreshBtn" class="small-btn" type="button">刷新</button>
      </div>
      <div id="tasks" class="tasks"></div>
    </section>
  </main>
</div>
<script>
const FUNCTIONS = __FUNCTIONS_JSON__;
const SUFFIXES = __SUFFIXES_JSON__;
const MAX_MB = __MAX_MB__;
const fnMap = {};
FUNCTIONS.forEach(f => { fnMap[f.id] = f; });

const $ = id => document.getElementById(id);
const params = new URLSearchParams(location.search);
let room = (params.get('room') || localStorage.getItem('jy_room') || '').trim().toUpperCase();
let member = null;
try {
  const saved = JSON.parse(localStorage.getItem('jy_member') || 'null');
  if (saved && saved.room === room && saved.member) member = saved.member;
} catch (e) {}
let state = null;
let pollTimer = null;

function el(tag, cls, text) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text !== undefined && text !== null) node.textContent = String(text);
  return node;
}
function fmtSize(n) {
  n = Number(n || 0);
  if (n < 1024) return n + ' B';
  if (n < 1024 * 1024) return (n / 1024).toFixed(1) + ' KB';
  if (n < 1024 * 1024 * 1024) return (n / 1024 / 1024).toFixed(1) + ' MB';
  return (n / 1024 / 1024 / 1024).toFixed(2) + ' GB';
}
function fmtTime(iso) {
  if (!iso) return '';
  const d = new Date(iso);
  if (isNaN(d.getTime())) return String(iso).slice(0, 16);
  const p = x => String(x).padStart(2, '0');
  return `${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}
function setNet(ok, text) {
  const b = $('netBadge');
  b.className = 'pill ' + (ok ? 'ok' : 'off');
  b.textContent = text || (ok ? '已连接' : '已离线');
}
async function readJson(res) {
  let data = null;
  try { data = await res.json(); } catch (e) {}
  if (!res.ok || !data || data.ok === false) {
    const err = new Error((data && data.error) || ('请求失败（HTTP ' + res.status + '）'));
    err.status = res.status;
    throw err;
  }
  return data;
}
async function apiGet(path) {
  const sep = path.includes('?') ? '&' : '?';
  const res = await fetch(path + sep + 'room=' + encodeURIComponent(room), { cache: 'no-store' });
  return readJson(res);
}
async function apiPost(path, payload) {
  const res = await fetch(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload)
  });
  return readJson(res);
}

function initJoinForm() {
  const sel = $('joinFunc');
  sel.innerHTML = '';
  FUNCTIONS.forEach(f => {
    const opt = el('option', '', f.label + (f.auto ? '（自动）' : ''));
    opt.value = f.id;
    sel.appendChild(opt);
  });
  $('joinRoom').value = room;
}

function enterApp() {
  $('joinCard').classList.add('hidden');
  $('app').classList.remove('hidden');
  if (member) $('meBadge').textContent = '我是：' + member.name;
  refreshState();
  if (pollTimer) clearInterval(pollTimer);
  pollTimer = setInterval(refreshState, 2000);
}

function showJoin(message) {
  if (pollTimer) { clearInterval(pollTimer); pollTimer = null; }
  $('app').classList.add('hidden');
  $('joinCard').classList.remove('hidden');
  $('joinError').textContent = message || '';
  initJoinForm();
  if (room) $('roomBadge').textContent = '房间 ' + room;
  setNet(false, '未加入');
}

async function refreshState() {
  if (!room) return;
  try {
    const data = await apiGet('/api/state');
    state = data.state;
    render();
    setNet(true);
  } catch (err) {
    if (err.status === 403) {
      showJoin('房间码不正确或会话已更换，请重新输入。');
    } else {
      setNet(false, '连接中断，重试中');
    }
  }
}

function render() {
  if (!state) return;
  $('roomBadge').textContent = '房间 ' + room;
  $('sessionSub').textContent = state.name + ' · 创建于 ' + fmtTime(state.created_at);
  $('statMembers').textContent = state.stats.members;
  $('statUploads').textContent = state.stats.uploads;
  $('statDone').textContent = state.stats.done;
  if (member) {
    const me = state.members.find(m => m.id === member.id);
    $('meBadge').textContent = me
      ? '我是：' + me.name + '（' + me.function_label + '）'
      : '我是：' + member.name;
  }

  const membersBox = $('members');
  membersBox.innerHTML = '';
  if (!state.members.length) {
    membersBox.appendChild(el('div', 'empty', '还没有成员，快成为第一个加入的人吧。'));
  } else {
    state.members.forEach(m => {
      const box = el('div', 'member');
      box.appendChild(el('div', 'avatar', (m.name || '?').slice(0, 1)));
      const info = el('div');
      const nameRow = el('div', 'mname', m.name + (member && member.id === m.id ? '（我）' : ''));
      info.appendChild(nameRow);
      info.appendChild(el('div', 'mfunc', m.function_label));
      box.appendChild(info);
      membersBox.appendChild(box);
    });
  }

  const tasksBox = $('tasks');
  tasksBox.innerHTML = '';
  if (!state.uploads.length) {
    tasksBox.appendChild(el('div', 'empty', '还没有上传素材，拖入或选择文件开始吧。'));
    return;
  }
  state.uploads.slice().reverse().forEach(u => {
    const card = el('div', 'task');
    const top = el('div', 'task-top');
    const nameBox = el('div');
    nameBox.appendChild(el('div', 'fname', u.name));
    nameBox.appendChild(el('div', 'muted small', `${u.uploader_name} · ${fmtSize(u.size)} · ${fmtTime(u.uploaded_at)}`));
    top.appendChild(nameBox);
    card.appendChild(top);

    const badges = el('div', 'badges');
    if (u.task) {
      const st = u.task.status || 'pending';
      badges.appendChild(el('span', 'badge', '负责：' + u.task.assignee_name));
      badges.appendChild(el('span', 'badge', u.task.function_label + (u.task.auto ? ' · 自动' : '')));
      const stLabel = {pending:'待处理', running:'处理中', done:'已完成', failed:'失败'}[st] || st;
      badges.appendChild(el('span', 'badge ' + st, stLabel));
    } else {
      badges.appendChild(el('span', 'badge pending', '尚未分配功能'));
    }
    card.appendChild(badges);

    if (u.task && u.task.message) {
      card.appendChild(el('div', 'task-msg', '说明：' + u.task.message));
    }

    const actions = el('div', 'task-actions');
    const src = el('a', '', '下载原文件');
    src.href = `/api/download?room=${encodeURIComponent(room)}&upload_id=${encodeURIComponent(u.id)}&kind=source`;
    src.target = '_blank';
    actions.appendChild(src);
    if (u.task && u.task.has_output) {
      const out = el('a', 'primary-link', '下载处理结果');
      out.href = `/api/download?room=${encodeURIComponent(room)}&upload_id=${encodeURIComponent(u.id)}&kind=output`;
      out.target = '_blank';
      actions.appendChild(out);
    }
    if (member && u.task && !u.task.auto && u.task.assignee_id === member.id && u.task.status !== 'done') {
      if (u.task.status === 'pending') {
        const startBtn = el('button', '', '开始处理');
        startBtn.type = 'button';
        startBtn.addEventListener('click', () => updateTask(u.id, 'running'));
        actions.appendChild(startBtn);
      }
      const doneBtn = el('button', '', '标记完成');
      doneBtn.type = 'button';
      doneBtn.addEventListener('click', () => updateTask(u.id, 'done'));
      actions.appendChild(doneBtn);
    }
    card.appendChild(actions);
    tasksBox.appendChild(card);
  });
}

async function updateTask(uploadId, status) {
  try {
    await apiPost('/api/task/status', {
      room: room, upload_id: uploadId, member_id: member.id, status: status
    });
    await refreshState();
  } catch (err) {
    alert(err.message);
  }
}

function addQueueItem(name) {
  const item = el('div', 'qitem');
  const head = el('div', 'qhead');
  const fname = el('span', '', name);
  const status = el('span', 'muted', '准备上传');
  head.appendChild(fname);
  head.appendChild(status);
  const bar = el('div', 'qbar');
  const fill = document.createElement('i');
  bar.appendChild(fill);
  item.appendChild(head);
  item.appendChild(bar);
  $('queue').appendChild(item);
  return { item, status, fill };
}

function uploadOne(file) {
  return new Promise(resolve => {
    const q = addQueueItem(file.name + '（' + fmtSize(file.size) + '）');
    const xhr = new XMLHttpRequest();
    const url = `/api/upload?room=${encodeURIComponent(room)}&member_id=${encodeURIComponent(member.id)}&filename=${encodeURIComponent(file.name)}`;
    xhr.open('POST', url);
    xhr.upload.onprogress = ev => {
      if (ev.lengthComputable) {
        const pct = Math.max(0, Math.min(100, Math.round(ev.loaded * 100 / ev.total)));
        q.fill.style.width = pct + '%';
        q.status.textContent = pct + '%';
      }
    };
    xhr.onload = () => {
      let data = null;
      try { data = JSON.parse(xhr.responseText); } catch (e) {}
      if (xhr.status >= 200 && xhr.status < 300 && data && data.ok !== false) {
        q.item.classList.add('ok');
        q.fill.style.width = '100%';
        q.status.textContent = '上传成功';
      } else {
        q.item.classList.add('err');
        q.fill.style.width = '100%';
        q.status.textContent = (data && data.error) ? data.error : ('上传失败（HTTP ' + xhr.status + '）');
      }
      resolve();
    };
    xhr.onerror = () => {
      q.item.classList.add('err');
      q.fill.style.width = '100%';
      q.status.textContent = '网络中断，上传失败';
      resolve();
    };
    xhr.send(file);
  });
}

async function uploadFiles(fileList) {
  const files = Array.from(fileList || []);
  if (!files.length) return;
  for (const f of files) {
    if (f.size > MAX_MB * 1024 * 1024) {
      const q = addQueueItem(f.name + '（' + fmtSize(f.size) + '）');
      q.item.classList.add('err');
      q.fill.style.width = '100%';
      q.status.textContent = '超过大小上限（' + MAX_MB + ' MB）';
      continue;
    }
    if (f.size === 0) {
      const q = addQueueItem(f.name + '（0 B）');
      q.item.classList.add('err');
      q.fill.style.width = '100%';
      q.status.textContent = '文件内容为空';
      continue;
    }
    await uploadOne(f);
  }
  $('fileInput').value = '';
  await refreshState();
}

function bind() {
  $('joinBtn').addEventListener('click', async () => {
    const r = $('joinRoom').value.trim().toUpperCase();
    const name = $('joinName').value.trim();
    if (!r || !name) { $('joinError').textContent = '请填写房间码和名字。'; return; }
    try {
      const data = await apiPost('/api/join', { room: r, name: name, function: $('joinFunc').value });
      room = r;
      member = data.member;
      localStorage.setItem('jy_room', room);
      localStorage.setItem('jy_member', JSON.stringify({ room: room, member: member }));
      $('joinError').textContent = '';
      enterApp();
    } catch (err) {
      $('joinError').textContent = err.message;
    }
  });
  $('joinRoom').addEventListener('keydown', e => { if (e.key === 'Enter') $('joinBtn').click(); });
  $('joinName').addEventListener('keydown', e => { if (e.key === 'Enter') $('joinBtn').click(); });
  $('pickBtn').addEventListener('click', () => $('fileInput').click());
  $('fileInput').addEventListener('change', e => uploadFiles(e.target.files));
  const dz = $('dropZone');
  ['dragenter', 'dragover'].forEach(ev => dz.addEventListener(ev, e => { e.preventDefault(); dz.classList.add('over'); }));
  ['dragleave', 'drop'].forEach(ev => dz.addEventListener(ev, e => { e.preventDefault(); dz.classList.remove('over'); }));
  dz.addEventListener('drop', e => uploadFiles(e.dataTransfer.files));
  $('refreshBtn').addEventListener('click', refreshState);
  document.addEventListener('visibilitychange', () => { if (!document.hidden && member) refreshState(); });
  $('uploadNote').textContent = `支持图片 / 音频 / 视频 / GIF / 文稿（DOCX·TXT·MD·HTML·RTF），单个文件不超过 ${MAX_MB} MB；上传后由发起端分配成员与功能。`;
}

bind();
if (room && member) {
  enterApp();
} else {
  showJoin('');
}
</script>
</body>
</html>
"""


def client_html(max_upload_bytes: int = DEFAULT_MAX_UPLOAD_BYTES) -> str:
    funcs_json = json.dumps(
        [{"id": k, "label": v["label"], "auto": bool(v["auto"])} for k, v in GROUP_FUNCTIONS.items()],
        ensure_ascii=False,
    ).replace("</", "<\\/")
    suffixes_json = json.dumps(sorted(ALL_INPUT_SUFFIXES), ensure_ascii=False).replace("</", "<\\/")
    max_mb = max(1, int(max_upload_bytes // (1024 * 1024)))
    return (
        _CLIENT_HTML_TEMPLATE
        .replace("__FUNCTIONS_JSON__", funcs_json)
        .replace("__SUFFIXES_JSON__", suffixes_json)
        .replace("__MAX_MB__", str(max_mb))
    )


# ---------- HTTP 服务 ----------
class _GroupHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    store: GroupStore
    max_upload_bytes: int


class _GroupHandler(BaseHTTPRequestHandler):
    server_version = "JingYingGroup/1.0"
    server: _GroupHTTPServer

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002 - 静默日志
        return

    # ---------- 响应工具 ----------
    def _send_json(self, payload: dict[str, Any], status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _send_html(self, html: str, status: int = 200) -> None:
        body = html.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _error_json(self, status: int, message: str) -> None:
        self._send_json({"ok": False, "error": message}, status=status)

    # ---------- 参数 / 校验 ----------
    def _query(self) -> dict[str, str]:
        parsed = urlparse(self.path)
        raw = parse_qs(parsed.query, keep_blank_values=True)
        return {k: v[0] for k, v in raw.items()}

    def _require_room(self, room: str | None = None) -> None:
        candidate = str(room if room is not None else (self._query().get("room") or self.headers.get("X-Room-Code") or ""))
        if candidate.strip().upper() != self.server.store.room_code:
            raise PermissionError("房间码不正确")

    def _read_json(self) -> dict[str, Any]:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError as exc:
            raise ValueError("Content-Length 不合法") from exc
        if length <= 0 or length > 64 * 1024:
            raise ValueError("请求内容为空或过大")
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except Exception as exc:  # noqa: BLE001
            raise ValueError("请求 JSON 格式不正确") from exc
        if not isinstance(data, dict):
            raise ValueError("请求 JSON 格式不正确")
        return data

    # ---------- GET ----------
    def do_GET(self) -> None:  # noqa: N802
        try:
            parsed = urlparse(self.path)
            path = parsed.path
            if path in ("/", "/index.html"):
                self._send_html(client_html(self.server.max_upload_bytes))
                return
            if path == "/favicon.ico":
                self.send_response(204)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            if path == "/api/state":
                self._require_room()
                self._send_json({"ok": True, "state": self.server.store.snapshot()})
                return
            if path == "/api/download":
                q = self._query()
                self._require_room(q.get("room"))
                upload_id = str(q.get("upload_id") or "")
                kind = str(q.get("kind") or "source")
                if kind == "output":
                    file_path = self.server.store.output_path(upload_id)
                    snap = self.server.store.snapshot()
                    rec = next((u for u in snap["uploads"] if u["id"] == upload_id), None)
                    task = (rec or {}).get("task") or {}
                    display = task.get("output_name") or file_path.name
                elif kind == "source":
                    file_path = self.server.store.upload_path(upload_id)
                    snap = self.server.store.snapshot()
                    rec = next((u for u in snap["uploads"] if u["id"] == upload_id), None)
                    display = (rec or {}).get("name") or file_path.name
                else:
                    raise ValueError("下载类型不正确")
                self._serve_file(file_path, display)
                return
            self._error_json(404, "接口不存在")
        except PermissionError as exc:
            self._error_json(403, str(exc))
        except FileNotFoundError as exc:
            self._error_json(404, str(exc))
        except ValueError as exc:
            self._error_json(400, str(exc))
        except Exception as exc:  # noqa: BLE001
            self._error_json(500, f"服务器内部错误：{exc}")

    def _serve_file(self, file_path: Path, display_name: str) -> None:
        try:
            fh = open(file_path, "rb")
        except OSError as exc:
            raise FileNotFoundError("文件无法读取") from exc
        with fh:
            size = file_path.stat().st_size
            ascii_fallback = re.sub(r"[^A-Za-z0-9._-]", "_", display_name) or "download"
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(size))
            self.send_header(
                "Content-Disposition",
                f"attachment; filename=\"{ascii_fallback}\"; filename*=UTF-8''{quote(display_name)}",
            )
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            try:
                while True:
                    chunk = fh.read(1024 * 128)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
            except (BrokenPipeError, ConnectionResetError):
                pass

    # ---------- POST ----------
    def do_POST(self) -> None:  # noqa: N802
        try:
            path = urlparse(self.path).path
            if path == "/api/join":
                data = self._read_json()
                self._require_room(str(data.get("room") or ""))
                member = self.server.store.join_member(str(data.get("name") or ""), str(data.get("function") or "upload"))
                self._send_json({"ok": True, "member": member, "state": self.server.store.snapshot()})
                return
            if path == "/api/upload":
                self._handle_upload()
                return
            if path == "/api/task/status":
                data = self._read_json()
                self._require_room(str(data.get("room") or ""))
                upload_id = str(data.get("upload_id") or "")
                member_id = str(data.get("member_id") or "")
                self.server.store.get_member(member_id)
                task = self.server.store.set_task_status(
                    upload_id, str(data.get("status") or ""), actor_id=member_id
                )
                self._send_json({"ok": True, "task": task, "state": self.server.store.snapshot()})
                return
            self._error_json(404, "接口不存在")
        except PermissionError as exc:
            self._error_json(403, str(exc))
        except FileNotFoundError as exc:
            self._error_json(404, str(exc))
        except ValueError as exc:
            self._error_json(400, str(exc))
        except Exception as exc:  # noqa: BLE001
            self._error_json(500, f"服务器内部错误：{exc}")

    def _handle_upload(self) -> None:
        q = self._query()
        self._require_room(q.get("room") or self.headers.get("X-Room-Code") or "")
        member_id = str(q.get("member_id") or "")
        filename = str(q.get("filename") or "")
        if not member_id:
            raise ValueError("缺少成员标识，请重新加入小组")
        self.server.store.get_member(member_id)
        if not filename:
            raise ValueError("缺少文件名")
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError as exc:
            raise ValueError("Content-Length 不合法") from exc
        if length <= 0:
            raise ValueError("文件内容为空")
        max_bytes = int(self.server.max_upload_bytes)
        if length > max_bytes:
            self.close_connection = True
            self._send_json(
                {"ok": False, "error": f"文件超过大小上限（{max_bytes // (1024 * 1024)} MB）"},
                status=413,
            )
            return
        store = self.server.store
        safe_name, stored_name = store.allocate_stored_name(filename)
        final_path = store.uploads_dir / stored_name
        part_path = store.uploads_dir / f".{stored_name}.part"
        self.connection.settimeout(120)
        remaining = length
        try:
            with open(part_path, "wb") as fh:
                while remaining > 0:
                    chunk = self.rfile.read(min(1024 * 1024, remaining))
                    if not chunk:
                        raise ValueError("上传中断")
                    fh.write(chunk)
                    remaining -= len(chunk)
            os.replace(part_path, final_path)
            record = store.add_upload(member_id, safe_name, stored_name, length)
        except Exception:
            for p in (part_path, final_path):
                try:
                    p.unlink(missing_ok=True)
                except OSError:
                    pass
            raise
        self._send_json({"ok": True, "upload": record, "state": store.snapshot()})


class GroupServer:
    """发起端 HTTP 服务：绑定 0.0.0.0，供同一局域网设备访问。"""

    def __init__(
        self,
        store: GroupStore,
        *,
        host: str = "0.0.0.0",
        port: int = 8765,
        max_upload_bytes: int = DEFAULT_MAX_UPLOAD_BYTES,
    ) -> None:
        self.store = store
        self.host = host
        self.requested_port = int(port)
        self.port = int(port)
        self.max_upload_bytes = int(max_upload_bytes)
        self._http: _GroupHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def is_running(self) -> bool:
        return self._http is not None

    def start(self) -> None:
        if self._http is not None:
            return
        httpd = _GroupHTTPServer((self.host, self.requested_port), _GroupHandler)
        httpd.store = self.store
        httpd.max_upload_bytes = self.max_upload_bytes
        self._http = httpd
        self.port = int(httpd.server_address[1])
        self._thread = threading.Thread(
            target=httpd.serve_forever,
            kwargs={"poll_interval": 0.2},
            name="JingYingGroupServer",
            daemon=True,
        )
        self._thread.start()

    def stop(self) -> None:
        httpd = self._http
        thread = self._thread
        self._http = None
        self._thread = None
        if httpd is not None:
            try:
                httpd.shutdown()
            except Exception:  # noqa: BLE001
                pass
            try:
                httpd.server_close()
            except Exception:  # noqa: BLE001
                pass
        if thread is not None and thread.is_alive():
            thread.join(timeout=3)

    @property
    def lan_ip(self) -> str:
        return get_lan_ip()

    @property
    def base_url(self) -> str:
        return f"http://{self.lan_ip}:{self.port}/"

    @property
    def share_url(self) -> str:
        return f"{self.base_url}?room={quote(self.store.room_code)}"


__all__ = [
    "DEFAULT_MAX_UPLOAD_BYTES",
    "DEFAULT_SESSION_DIR",
    "GROUP_FUNCTIONS",
    "TASK_STATUS_LABELS",
    "GroupServer",
    "GroupStore",
    "client_html",
    "function_label",
    "generate_room_code",
    "get_lan_ip",
    "process_auto_tasks",
    "sanitize_upload_name",
]