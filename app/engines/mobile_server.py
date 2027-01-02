"""手机网页版语言助手服务（v0.20.0）。

在电脑端工作台进程内启动一个监听局域网的标准库 HTTP 服务（默认端口 8765），
让同一 Wi-Fi / 热点下的手机浏览器使用与桌面端相同的对话助手：

- 复用 chat.send_chat_stream() 的本地 Ollama / 在线 OpenAI 兼容 API 调用；
- 复用 chat_memory 的会话、长期记忆与摘要数据（与桌面端会话互通）；
- 复用 chat.load_generation_settings() 的生成参数与内容审查开关；
- 需要访问口令（X-Auth-Token），在线 API Key 永不下发到手机；
- 同时只允许 1 个手机会话请求生成，避免 6GB 显存被并发撑爆。

不新增任何第三方依赖，仅使用 Python 标准库。
"""

from __future__ import annotations

import hmac
import ipaddress
import json
import logging
import os
import secrets
import socket
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qs, unquote, urlsplit

from app.engines import api_settings, chat, chat_memory, content_safety, deploy
from app.engines.mobile_web import MOBILE_HTML

logger = logging.getLogger("jingying.mobile")

DEFAULT_PORT = 8765
MAX_BODY_BYTES = 1_000_000
MAX_MESSAGE_CHARS = 20_000


def generate_access_token() -> str:
    """生成 8 位数字访问口令（首位非 0，方便手机输入）。"""
    return str(90000000 + secrets.randbelow(10000000))


def lan_ipv4_addresses() -> list[str]:
    """枚举本机可用于手机访问的局域网 IPv4 地址（去重，默认出口地址排最前）。"""
    ips: list[str] = []

    def add(ip: str) -> None:
        text = str(ip or "").strip()
        if not text or "%" in text:
            return
        try:
            addr = ipaddress.ip_address(text)
        except ValueError:
            return
        if addr.version != 4 or addr.is_loopback or addr.is_link_local or addr.is_unspecified or addr.is_multicast:
            return
        if text not in ips:
            ips.append(text)

    # 默认路由出口地址（Windows / Linux 通用；UDP connect 不发送数据包）
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.connect(("8.8.8.8", 80))
            add(sock.getsockname()[0])
        finally:
            sock.close()
    except OSError:
        pass

    # 网卡级枚举（存在 psutil 时更完整，覆盖 Wi-Fi / 热点 / 多网卡）
    try:
        import psutil  # type: ignore

        for entries in (psutil.net_if_addrs() or {}).values():
            for ent in entries or []:
                try:
                    if ent.family == socket.AF_INET:
                        add(ent.address)
                except Exception:  # noqa: BLE001
                    pass
    except Exception:  # noqa: BLE001
        pass

    # 主机名解析兜底
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            try:
                add(info[4][0])
            except Exception:  # noqa: BLE001
                pass
    except OSError:
        pass
    return ips


class MobileChatServer:
    """管理手机网页版 HTTP 服务的启停、配置、验证与会话同步回调。"""

    def __init__(self, on_session_changed: Callable[[str], None] | None = None) -> None:
        self._lock = threading.RLock()
        self._callback = on_session_changed
        self._httpd: _MobileHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._running_port = 0
        self._cancel_lock = threading.Lock()
        self._cancel_events: dict[str, threading.Event] = {}
        self._chat_slot = threading.BoundedSemaphore(1)
        self._port = DEFAULT_PORT
        self._token = ""
        self._load_config()

    # ---------------- 配置 ----------------
    def _config_path(self) -> Path:
        return chat_memory.chat_data_dir() / "mobile.json"

    def _load_config(self) -> None:
        raw: dict = {}
        try:
            p = self._config_path()
            if p.exists():
                data = json.loads(p.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    raw = data
        except Exception:  # noqa: BLE001
            raw = {}
        try:
            port = int(raw.get("port") or DEFAULT_PORT)
        except Exception:  # noqa: BLE001
            port = DEFAULT_PORT
        self._port = port if 1024 <= port <= 65535 else DEFAULT_PORT
        token = str(raw.get("token") or "").strip()
        self._token = token or generate_access_token()
        if not token:
            self._save_config()

    def _save_config(self) -> None:
        try:
            p = self._config_path()
            p.parent.mkdir(parents=True, exist_ok=True)
            tmp = p.with_name(p.name + f".{uuid.uuid4().hex[:6]}.tmp")
            tmp.write_text(
                json.dumps({"port": int(self._port), "token": self._token}, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            os.replace(tmp, p)
        except Exception:  # noqa: BLE001
            logger.exception("保存手机访问配置失败")

    @property
    def token(self) -> str:
        return self._token

    @property
    def configured_port(self) -> int:
        return int(self._port)

    @property
    def port(self) -> int:
        return int(self._running_port or self._port)

    @property
    def is_running(self) -> bool:
        return self._httpd is not None

    def set_token(self, token: str | None = None) -> str:
        new_token = str(token or "").strip() or generate_access_token()
        if len(new_token) < 4 or len(new_token) > 32:
            raise ValueError("访问口令长度需为 4–32 位。")
        with self._lock:
            self._token = new_token
            self._save_config()
        return self._token

    def regenerate_token(self) -> str:
        return self.set_token(generate_access_token())

    def start(self, port: int | None = None) -> dict:
        with self._lock:
            if self._httpd is not None:
                if port is None or int(port) == self._running_port:
                    return self.info()
                self._stop_locked()
            requested = self._port if port is None else int(port)
            if requested != 0 and not (1024 <= requested <= 65535):
                raise ValueError("端口需在 1024–65535 之间（或填 0 由系统自动分配）。")
            try:
                httpd = _MobileHTTPServer(("0.0.0.0", requested), _MobileHandler)
            except OSError as exc:
                raise RuntimeError(
                    f"无法监听端口 {requested}：可能已被其他程序占用，请更换端口后重试。（{exc}）"
                ) from exc
            httpd.app = self
            actual_port = int(httpd.server_address[1])
            self._httpd = httpd
            self._running_port = actual_port
            if requested > 0:
                self._port = actual_port
                self._save_config()
            self._thread = threading.Thread(
                target=httpd.serve_forever,
                kwargs={"poll_interval": 0.2},
                name="JingYingMobileServer",
                daemon=True,
            )
            self._thread.start()
            logger.info("手机访问服务已启动：端口 %s", actual_port)
            return self.info()

    def stop(self) -> None:
        with self._lock:
            self._stop_locked()

    def _stop_locked(self) -> None:
        with self._cancel_lock:
            for ev in self._cancel_events.values():
                ev.set()
        httpd = self._httpd
        thread = self._thread
        self._httpd = None
        self._thread = None
        self._running_port = 0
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
            thread.join(timeout=3.0)
        logger.info("手机访问服务已停止")

    def info(self) -> dict:
        running = self.is_running
        port = self.port
        urls = [f"http://{ip}:{port}" for ip in lan_ipv4_addresses()] if running else []
        return {
            "running": running,
            "port": port,
            "token": self._token,
            "urls": urls,
            "local_url": f"http://127.0.0.1:{port}" if running else "",
        }

    # ---------------- 取消/并发/通知 ----------------
    def register_cancel(self, request_id: str, event: threading.Event) -> None:
        with self._cancel_lock:
            self._cancel_events[request_id] = event

    def unregister_cancel(self, request_id: str) -> None:
        with self._cancel_lock:
            self._cancel_events.pop(request_id, None)

    def request_stop(self, request_id: str) -> bool:
        with self._cancel_lock:
            ev = self._cancel_events.get(request_id)
        if ev is None:
            return False
        ev.set()
        return True

    def _notify(self, session_id: str = "") -> None:
        cb = self._callback
        if cb is None:
            return
        try:
            cb(str(session_id or ""))
        except Exception:  # noqa: BLE001
            logger.exception("手机访问会话变更回调失败")

    def start_post_reply(self, session_id: str, provider: str, base_url: str, model: str) -> None:
        """首轮回复后后台生成会话标题；对话较长时自动压缩摘要。失败不影响对话。"""

        def worker() -> None:
            changed = False
            try:
                session = chat_memory.get_session(session_id)
                msgs = session.get("messages") or []
                if (
                    not session.get("title_locked")
                    and chat_memory.is_auto_title(session.get("title", ""))
                    and any(m.get("role") == "assistant" for m in msgs)
                ):
                    try:
                        chat_memory.generate_session_title(
                            session_id, provider, base_url=base_url, model=model, timeout=20.0
                        )
                        changed = True
                    except Exception:  # noqa: BLE001
                        logger.exception("手机端会话自动命名失败")
            except Exception:  # noqa: BLE001
                logger.exception("手机端自动命名任务异常")
            try:
                session = chat_memory.get_session(session_id)
                if chat_memory.needs_summary(session):
                    try:
                        chat_memory.summarize_session(
                            session_id, provider, base_url=base_url, model=model, timeout=90.0
                        )
                        changed = True
                    except Exception:  # noqa: BLE001
                        logger.exception("手机端自动摘要失败")
            except Exception:  # noqa: BLE001
                logger.exception("手机端自动摘要任务异常")
            if changed:
                self._notify(session_id)

        threading.Thread(target=worker, name=f"mobile-post-{session_id}", daemon=True).start()


# ---------------- HTTP 服务 ----------------
class _MobileHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    # Windows 下 SO_REUSEADDR 允许重复绑定同一端口，会导致端口占用检测失效；
    # 非 Windows 保留 SO_REUSEADDR 以便重启后快速复用端口。
    allow_reuse_address = os.name != "nt"
    app: MobileChatServer


def _review_block_reason(text: str, phase: str) -> str | None:
    """复用与桌面端相同的内容审查规则；通过或异常时返回 None。"""
    try:
        res = content_safety.review_prompt(text)
    except Exception:  # noqa: BLE001
        return None
    if not isinstance(res, dict) or res.get("allowed", True):
        return None
    label = "消息" if phase == "input" else "回复"
    reason = str(res.get("reason") or "命中内容审查规则").replace("提示词命中内容审查规则：", "")
    return f"{label}未通过对话内容审查：{reason}"


def _friendly_error(exc: Exception) -> str:
    text = str(exc or "").strip()
    if not text:
        text = exc.__class__.__name__
    return text[:400]


class _MobileHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "JingYingMobile/0.20"
    server: _MobileHTTPServer  # type: ignore[assignment]

    def log_message(self, fmt: str, *args) -> None:  # noqa: A003
        logger.debug("%s - %s", self.address_string(), fmt % args)

    # ---------------- 响应工具 ----------------
    def _send_bytes(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True
        if self.command != "HEAD" and body:
            try:
                self.wfile.write(body)
            except OSError:
                pass

    def _send_json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send_bytes(status, body, "application/json; charset=utf-8")

    def _send_html(self) -> None:
        self._send_bytes(200, MOBILE_HTML.encode("utf-8"), "text/html; charset=utf-8")

    def _sse_chunk(self, payload: dict) -> None:
        data = ("data: " + json.dumps(payload, ensure_ascii=False) + "\n\n").encode("utf-8")
        self.wfile.write(f"{len(data):X}\r\n".encode("ascii") + data + b"\r\n")
        self.wfile.flush()

    def _sse_end(self) -> None:
        self.wfile.write(b"0\r\n\r\n")
        self.wfile.flush()

    def _read_json_body(self) -> dict:
        raw_len = str(self.headers.get("Content-Length") or "0").strip()
        try:
            length = int(raw_len)
        except ValueError:
            raise ValueError("请求体长度无效。") from None
        if length < 0 or length > MAX_BODY_BYTES:
            raise ValueError(f"请求体过大（上限 {MAX_BODY_BYTES // 1024} KB）。")
        if length == 0:
            return {}
        raw = self.rfile.read(length)
        if not raw:
            return {}
        try:
            data = json.loads(raw.decode("utf-8", "replace"))
        except Exception:  # noqa: BLE001
            raise ValueError("请求体不是有效的 JSON。") from None
        if not isinstance(data, dict):
            raise ValueError("请求体必须是 JSON 对象。")
        return data

    # ---------------- 认证 / 路由 ----------------
    def _require_auth(self) -> bool:
        token = str(self.headers.get("X-Auth-Token") or "").strip()
        if token and hmac.compare_digest(token, self.server.app.token):
            return True
        self._send_json(401, {"error": "访问口令错误或未填写，请回到手机上重新输入。"})
        return False

    def _parts(self) -> tuple[str, list[str], dict]:
        split = urlsplit(self.path)
        path = unquote(split.path or "/")
        parts = [unquote(p) for p in path.strip("/").split("/") if p]
        query = parse_qs(split.query)
        return path, parts, query

    def do_HEAD(self) -> None:  # noqa: N802
        self.do_GET()

    def do_GET(self) -> None:  # noqa: N802
        path, parts, query = self._parts()
        if path in ("/", "/index.html"):
            self._send_html()
            return
        if path == "/favicon.ico":
            self._send_bytes(204, b"", "image/x-icon")
            return
        if not path.startswith("/api/"):
            self._send_json(404, {"error": "未找到页面。"})
            return
        if not self._require_auth():
            return
        try:
            if path == "/api/auth":
                self._send_json(200, {"ok": True})
                return
            if path == "/api/status":
                gen = chat.load_generation_settings()
                mem = chat_memory.load_memory_settings()
                self._send_json(
                    200,
                    {
                        "ok": True,
                        "review_enabled": bool(gen.get("review_enabled", True)),
                        "memory_enabled": bool(mem.get("memory_enabled", True)),
                        "auto_summarize": bool(mem.get("auto_summarize", True)),
                    },
                )
                return
            if path == "/api/sessions":
                sessions = chat_memory.list_sessions()
                active = chat_memory.get_active_session_id()
                if not active and sessions:
                    active = str(sessions[0].get("id") or "")
                self._send_json(200, {"sessions": sessions, "active_id": active})
                return
            if len(parts) == 3 and parts[0] == "api" and parts[1] == "sessions":
                sid = parts[2]
                try:
                    session = chat_memory.get_session(sid)
                except KeyError:
                    self._send_json(404, {"error": "会话不存在。"})
                    return
                self._send_json(200, session)
                return
            if path == "/api/models":
                provider = self._models_provider(query)
                if provider is None:
                    return
                self._send_json(200, self._models_payload(provider))
                return
            self._send_json(404, {"error": "未找到接口。"})
        except Exception as exc:  # noqa: BLE001
            logger.exception("处理 GET %s 失败", path)
            self._send_json(500, {"error": _friendly_error(exc)})

    def _models_provider(self, query: dict) -> str | None:
        raw = str((query.get("provider") or ["local"])[0] or "local")
        try:
            return chat.normalize_provider(raw)
        except ValueError as exc:
            self._send_json(400, {"error": str(exc)})
            return None

    def _models_payload(self, provider: str) -> dict:
        cfg = chat.load_chat_settings(provider)
        if provider == "local":
            st = chat.ollama_status(timeout=1.0) or {}
            models = [str(m) for m in (st.get("models") or []) if str(m).strip()]
            default_model = cfg.get("model") or (models[0] if models else "")
            return {
                "provider": "local",
                "models": models,
                "default_model": default_model,
                "running": bool(st.get("running")),
                "installed": bool(st.get("installed")),
                "state_label": str(st.get("state_label") or ""),
            }
        api_key = ""
        try:
            api_key = str(api_settings.get_api_key() or "")
        except Exception:  # noqa: BLE001
            api_key = ""
        models: list[str] = []
        if api_key and cfg.get("base_url"):
            try:
                found = chat.list_models("online", base_url=cfg["base_url"], api_key=api_key, timeout=6.0)
            except Exception:  # noqa: BLE001
                found = []
            for name in found or []:
                text = str(name or "").strip()
                if text and text not in models:
                    models.append(text)
        return {
            "provider": "online",
            "models": models,
            "default_model": str(cfg.get("model") or ""),
            "configured": bool(api_key and cfg.get("base_url") and cfg.get("model")),
        }

    def do_POST(self) -> None:  # noqa: N802
        path, parts, _query = self._parts()
        if not path.startswith("/api/"):
            self._send_json(404, {"error": "未找到接口。"})
            return
        if not self._require_auth():
            return
        if path == "/api/chat":
            self._handle_chat()
            return
        try:
            if path == "/api/auth":
                self._send_json(200, {"ok": True})
                return
            if path == "/api/sessions":
                body = self._read_json_body()
                title = str(body.get("title") or "新对话").strip()[:40] or "新对话"
                session = chat_memory.create_session(title)
                self.server.app._notify(session["id"])
                self._send_json(200, {"ok": True, "session": session, "active_id": session["id"]})
                return
            if path == "/api/chat/stop":
                body = self._read_json_body()
                request_id = str(body.get("request_id") or "").strip()
                stopped = self.server.app.request_stop(request_id) if request_id else False
                self._send_json(200, {"ok": True, "stopped": bool(stopped)})
                return
            if len(parts) == 4 and parts[0] == "api" and parts[1] == "sessions":
                sid, action = parts[2], parts[3]
                try:
                    chat_memory.get_session(sid)
                except KeyError:
                    self._send_json(404, {"error": "会话不存在。"})
                    return
                body = self._read_json_body()
                if action == "activate":
                    if not chat_memory.set_active_session(sid):
                        self._send_json(404, {"error": "会话不存在。"})
                        return
                    self.server.app._notify(sid)
                    self._send_json(200, {"ok": True, "active_id": sid})
                    return
                if action == "rename":
                    title = str(body.get("title") or "").strip()
                    if not title:
                        self._send_json(400, {"error": "标题不能为空。"})
                        return
                    session = chat_memory.rename_session(sid, title)
                    self.server.app._notify(sid)
                    self._send_json(200, {"ok": True, "session": session})
                    return
                if action == "clear":
                    session = chat_memory.clear_session_messages(sid)
                    self.server.app._notify(sid)
                    self._send_json(200, {"ok": True, "session": session})
                    return
            self._send_json(404, {"error": "未找到接口。"})
        except ValueError as exc:
            self._send_json(400, {"error": str(exc)})
        except KeyError:
            self._send_json(404, {"error": "会话不存在。"})
        except Exception as exc:  # noqa: BLE001
            logger.exception("处理 POST %s 失败", path)
            self._send_json(500, {"error": _friendly_error(exc)})

    def do_DELETE(self) -> None:  # noqa: N802
        path, parts, _query = self._parts()
        if not path.startswith("/api/"):
            self._send_json(404, {"error": "未找到接口。"})
            return
        if not self._require_auth():
            return
        try:
            if len(parts) == 3 and parts[0] == "api" and parts[1] == "sessions":
                sid = parts[2]
                try:
                    chat_memory.get_session(sid)
                except KeyError:
                    self._send_json(404, {"error": "会话不存在。"})
                    return
                active = chat_memory.delete_session(sid)
                self.server.app._notify(active.get("id", ""))
                self._send_json(
                    200,
                    {
                        "ok": True,
                        "active": active,
                        "active_id": active.get("id", ""),
                        "sessions": chat_memory.list_sessions(),
                    },
                )
                return
            self._send_json(404, {"error": "未找到接口。"})
        except Exception as exc:  # noqa: BLE001
            logger.exception("处理 DELETE %s 失败", path)
            self._send_json(500, {"error": _friendly_error(exc)})

    # ---------------- 对话流式接口 ----------------
    def _handle_chat(self) -> None:
        try:
            body = self._read_json_body()
        except ValueError as exc:
            self._send_json(400, {"error": str(exc)})
            return
        text = str(body.get("text") or "").strip()
        if not text:
            self._send_json(400, {"error": "消息内容不能为空。"})
            return
        if len(text) > MAX_MESSAGE_CHARS:
            self._send_json(413, {"error": f"消息过长（最多 {MAX_MESSAGE_CHARS} 字）。"})
            return
        try:
            provider = chat.normalize_provider(str(body.get("provider") or "local"))
        except ValueError as exc:
            self._send_json(400, {"error": str(exc)})
            return
        try:
            cfg = chat.load_chat_settings(provider)
        except Exception as exc:  # noqa: BLE001
            self._send_json(500, {"error": f"读取对话配置失败：{_friendly_error(exc)}"})
            return
        model = str(body.get("model") or "").strip() or str(cfg.get("model") or "").strip()
        if not model:
            self._send_json(400, {"error": "尚未选择模型，请先在顶部选择模型。"})
            return

        sid = str(body.get("session_id") or "").strip()
        if sid:
            try:
                chat_memory.get_session(sid)
            except KeyError:
                self._send_json(404, {"error": "会话不存在，请刷新会话列表后重试。"})
                return
        else:
            session = chat_memory.create_session("新对话")
            sid = session["id"]
            self.server.app._notify(sid)

        gen = chat.load_generation_settings()
        review_on = bool(gen.get("review_enabled", True))
        if review_on:
            blocked = _review_block_reason(text, "input")
            if blocked:
                self._send_json(
                    400,
                    {"error": blocked + "（可在电脑端对话助手中关闭对话内容审查）", "code": "review_blocked"},
                )
                return

        if provider == "local":
            st = chat.ollama_status(timeout=0.8) or {}
            if not st.get("running"):
                what = "Ollama 服务未启动" if st.get("installed") else "电脑端未检测到 Ollama"
                self._send_json(
                    503,
                    {"error": f"{what}，无法发送本地对话。请在电脑端启动 Ollama，或切换到「在线」模式。"},
                )
                return
            installed = [str(m) for m in (st.get("models") or []) if str(m).strip()]
            if installed and not deploy.is_model_installed(model, installed):
                self._send_json(
                    400,
                    {"error": f"模型 {model} 尚未在电脑端本地安装，请重新选择已安装模型。"},
                )
                return

        app = self.server.app
        if not app._chat_slot.acquire(blocking=False):
            self._send_json(429, {"error": "手机端已有回复正在生成，请先停止或等待完成。"})
            return

        request_id = "r_" + uuid.uuid4().hex[:12]
        cancel_event = threading.Event()
        app.register_cancel(request_id, cancel_event)
        client_gone = [False]
        try:
            try:
                session = chat_memory.get_session(sid)
                chat_memory.set_active_session(sid)
                base_history = [dict(m) for m in (session.get("messages") or [])]
                mem_settings = chat_memory.load_memory_settings()
                messages = chat_memory.build_context_messages(
                    base_history,
                    text,
                    session=session,
                    settings=mem_settings,
                    system_prompt=str(gen.get("system_prompt") or chat.SYSTEM_PROMPT),
                )
                chat_memory.append_message(sid, "user", text)
            except Exception as exc:  # noqa: BLE001
                logger.exception("手机端保存用户消息/构建上下文失败")
                self._send_json(500, {"error": f"保存消息失败：{_friendly_error(exc)}"})
                return
            app._notify(sid)

            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache, no-store")
            self.send_header("X-Accel-Buffering", "no")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Transfer-Encoding", "chunked")
            self.send_header("Connection", "close")
            self.end_headers()
            self.close_connection = True
            try:
                self._sse_chunk({"type": "start", "request_id": request_id, "session_id": sid})
            except OSError:
                client_gone[0] = True
                cancel_event.set()
            if client_gone[0]:
                return

            parts: list[str] = []

            def on_delta(chunk: str) -> None:
                if not chunk or client_gone[0]:
                    return
                parts.append(str(chunk))
                try:
                    self._sse_chunk({"type": "delta", "text": str(chunk)})
                except OSError:
                    client_gone[0] = True
                    cancel_event.set()

            try:
                reply = chat.send_chat_stream(
                    provider,
                    messages,
                    base_url=str(cfg.get("base_url") or ""),
                    model=model,
                    timeout=300.0 if provider == "local" else 120.0,
                    temperature=float(gen.get("temperature", chat.DEFAULT_TEMPERATURE)),
                    max_tokens=int(gen.get("max_tokens", chat.DEFAULT_MAX_TOKENS)),
                    cancel_event=cancel_event,
                    on_delta=on_delta,
                )
            except Exception as exc:  # noqa: BLE001
                logger.exception("手机端模型调用失败")
                if not client_gone[0]:
                    try:
                        self._sse_chunk({"type": "error", "message": _friendly_error(exc)})
                        self._sse_end()
                    except OSError:
                        pass
                return

            content = reply if isinstance(reply, str) else str(reply or "")
            stopped = cancel_event.is_set()
            if stopped and not content:
                if not client_gone[0]:
                    try:
                        self._sse_chunk(
                            {
                                "type": "done",
                                "request_id": request_id,
                                "session_id": sid,
                                "content": "",
                                "stopped": True,
                                "blocked": False,
                                "note": "",
                            }
                        )
                        self._sse_end()
                    except OSError:
                        pass
                return
            if not content:
                content = "（模型返回空内容）"
            blocked_note = _review_block_reason(content, "output") if review_on else None
            if blocked_note:
                content = "该回复未通过对话内容审查，已拦截。"
            try:
                chat_memory.append_message(sid, "assistant", content)
            except Exception:  # noqa: BLE001
                logger.exception("手机端保存助手回复失败")
            app._notify(sid)
            if not client_gone[0]:
                try:
                    self._sse_chunk(
                        {
                            "type": "done",
                            "request_id": request_id,
                            "session_id": sid,
                            "content": content,
                            "stopped": bool(stopped),
                            "blocked": bool(blocked_note),
                            "note": blocked_note or "",
                        }
                    )
                    self._sse_end()
                except OSError:
                    pass
            if not blocked_note:
                app.start_post_reply(sid, provider, str(cfg.get("base_url") or ""), model)
        finally:
            app.unregister_cancel(request_id)
            try:
                app._chat_slot.release()
            except Exception:  # noqa: BLE001
                pass


__all__ = [
    "DEFAULT_PORT",
    "MOBILE_HTML",
    "MobileChatServer",
    "generate_access_token",
    "lan_ipv4_addresses",
]
