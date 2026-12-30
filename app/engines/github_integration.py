"""GitHub 接入：OAuth Device Flow 登录、Releases 检查与更新源解析。

说明：
- GitHub Models 已于 2026-07-30 退役，不能作为对话推理后端；本模块只负责账号授权、
  Releases 查询与更新清单地址解析。
- 桌面端采用 RFC 8628 Device Authorization Grant：不需要在客户端保存 client secret。
- Token 优先存环境变量 JINGYING_GITHUB_TOKEN，其次 Windows 凭据管理器（keyring）。
"""

from __future__ import annotations

import os
import time
from typing import Callable

import httpx

DEVICE_CODE_URL = "https://github.com/login/device/code"
ACCESS_TOKEN_URL = "https://github.com/login/oauth/access_token"
API_BASE = "https://api.github.com"
SERVICE_NAME = "JingYingWorkbench"
TOKEN_USERNAME = "github_token"
ENV_TOKEN = "JINGYING_GITHUB_TOKEN"
ENV_CLIENT_ID = "JINGYING_GITHUB_CLIENT_ID"
DEFAULT_SCOPE = "read:user public_repo"


class DeviceFlowPending(Exception):
    """用户尚未在浏览器完成授权（authorization_pending）。"""


class DeviceFlowSlowDown(Exception):
    """轮询过快（slow_down），应增加间隔。"""


class DeviceFlowDenied(Exception):
    """用户拒绝、验证码过期或设备码失效。"""


def _settings():
    try:
        from PySide6.QtCore import QSettings

        return QSettings("JingYing", "JingYingWorkbench")
    except Exception:  # noqa: BLE001
        return None


def saved_client_id() -> str:
    env = os.environ.get(ENV_CLIENT_ID, "").strip()
    if env:
        return env
    s = _settings()
    if s is not None:
        return str(s.value("github/clientId", "") or "").strip()
    return ""


def save_client_id(client_id: str) -> str:
    val = (client_id or "").strip()
    s = _settings()
    if s is not None:
        s.setValue("github/clientId", val)
        s.sync()
    return val


def get_token() -> str:
    env = os.environ.get(ENV_TOKEN, "").strip()
    if env:
        return env
    try:
        import keyring

        return (keyring.get_password(SERVICE_NAME, TOKEN_USERNAME) or "").strip()
    except Exception:  # noqa: BLE001
        return ""


def save_token(token: str) -> bool:
    token = (token or "").strip()
    if not token:
        return False
    try:
        import keyring

        keyring.set_password(SERVICE_NAME, TOKEN_USERNAME, token)
        return True
    except Exception:  # noqa: BLE001
        return False


def clear_token() -> bool:
    try:
        import keyring

        if keyring.get_password(SERVICE_NAME, TOKEN_USERNAME) is not None:
            keyring.delete_password(SERVICE_NAME, TOKEN_USERNAME)
        return True
    except Exception:  # noqa: BLE001
        return False


def mask_token(token: str) -> str:
    token = (token or "").strip()
    if not token:
        return "（未登录）"
    if len(token) <= 8:
        return token[0] + "****" + token[-1]
    return token[:4] + "****" + token[-4:]


def _device_headers() -> dict:
    return {"Accept": "application/json", "User-Agent": "JingYingWorkbench"}


def start_device_flow(client_id: str | None = None, scope: str = DEFAULT_SCOPE, timeout: float = 20.0) -> dict:
    """请求设备码：返回 device_code / user_code / verification_uri / expires_in / interval。"""
    cid = (client_id or saved_client_id()).strip()
    if not cid:
        raise ValueError("尚未配置 GitHub OAuth Client ID（可在设置页填写，或设置 JINGYING_GITHUB_CLIENT_ID）。")
    try:
        resp = httpx.post(
            DEVICE_CODE_URL,
            data={"client_id": cid, "scope": scope},
            headers=_device_headers(),
            timeout=timeout,
        )
    except httpx.HTTPError as exc:
        raise ValueError(f"无法连接 GitHub：{exc}") from exc
    if resp.status_code >= 400:
        raise ValueError(f"GitHub 返回 HTTP {resp.status_code}：{str(resp.text)[:200]}")
    try:
        data = resp.json()
    except Exception as exc:  # noqa: BLE001
        raise ValueError("GitHub 设备码响应不是 JSON") from exc
    if data.get("error"):
        raise ValueError(f"GitHub 设备码申请失败：{data.get('error_description') or data.get('error')}")
    if not data.get("device_code") or not data.get("user_code"):
        raise ValueError("GitHub 设备码响应缺少必要字段")
    data.setdefault("verification_uri", "https://github.com/login/device")
    data.setdefault("interval", 5)
    data.setdefault("expires_in", 900)
    return data


def poll_device_token(client_id: str | None, device_code: str, timeout: float = 20.0) -> dict:
    """轮询一次 access_token。尚未授权抛 DeviceFlowPending，过快递增抛 DeviceFlowSlowDown。"""
    cid = (client_id or saved_client_id()).strip()
    if not cid:
        raise ValueError("缺少 GitHub Client ID")
    try:
        resp = httpx.post(
            ACCESS_TOKEN_URL,
            data={
                "client_id": cid,
                "device_code": device_code,
                "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
            },
            headers=_device_headers(),
            timeout=timeout,
        )
    except httpx.HTTPError as exc:
        raise ValueError(f"无法连接 GitHub：{exc}") from exc
    if resp.status_code >= 400:
        raise ValueError(f"GitHub 返回 HTTP {resp.status_code}：{str(resp.text)[:200]}")
    try:
        data = resp.json()
    except Exception as exc:  # noqa: BLE001
        raise ValueError("GitHub Token 响应不是 JSON") from exc
    if data.get("access_token"):
        return data
    err = str(data.get("error") or "")
    desc = str(data.get("error_description") or "")
    if err == "authorization_pending":
        raise DeviceFlowPending("等待用户在浏览器完成授权")
    if err == "slow_down":
        raise DeviceFlowSlowDown("轮询过快，已自动放慢")
    if err in ("access_denied", "expired_token", "unsupported_grant_type", "incorrect_device_code"):
        raise DeviceFlowDenied(desc or err)
    raise ValueError(f"GitHub 授权失败：{desc or err or '未知错误'}")


def wait_for_token(
    client_id: str,
    flow: dict,
    *,
    poll_fn: Callable[[str | None, str], dict] | None = None,
    sleep_fn: Callable[[float], None] | None = None,
    cancel_event=None,
    max_wait: float | None = None,
) -> str:
    """轮询直到拿到 token（供后台线程/测试复用）。"""
    poll = poll_fn or poll_device_token
    sleeper = sleep_fn or time.sleep
    interval = float(flow.get("interval") or 5)
    expires = float(flow.get("expires_in") or 900)
    deadline = time.time() + min(expires, float(max_wait or expires))
    while True:
        if cancel_event is not None and cancel_event.is_set():
            raise DeviceFlowDenied("已取消授权")
        if time.time() > deadline:
            raise DeviceFlowDenied("设备码已过期，请重新获取")
        try:
            data = poll(client_id, flow["device_code"])
            token = str(data.get("access_token") or "")
            if token:
                return token
        except DeviceFlowPending:
            pass
        except DeviceFlowSlowDown:
            interval = min(interval + 5, 30)
        sleeper(interval)


def _headers(token: str | None = None) -> dict:
    h = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "JingYingWorkbench",
    }
    tok = (token if token is not None else get_token()).strip()
    if tok:
        h["Authorization"] = f"Bearer {tok}"
    return h


def api_request(path: str, *, token: str | None = None, method: str = "GET", json_body=None, timeout: float = 20.0):
    url = path if path.startswith("http") else API_BASE + (path if path.startswith("/") else "/" + path)
    m = method.upper()
    try:
        if m == "GET":
            resp = httpx.get(url, headers=_headers(token), timeout=timeout)
        elif m == "POST":
            resp = httpx.post(url, headers=_headers(token), json=json_body, timeout=timeout)
        else:
            resp = httpx.request(m, url, headers=_headers(token), json=json_body, timeout=timeout)
    except httpx.HTTPError as exc:
        raise ValueError(f"GitHub 请求失败：{exc}") from exc
    if resp.status_code >= 400:
        if resp.status_code == 401:
            raise ValueError("GitHub 未授权或 Token 已失效，请重新登录。")
        if resp.status_code == 404:
            raise ValueError("GitHub 仓库或 Release 不存在（404）。")
        raise ValueError(f"GitHub 返回 HTTP {resp.status_code}：{str(resp.text)[:200]}")
    return resp.json()


def get_authenticated_user(token: str | None = None) -> dict:
    data = api_request("/user", token=token)
    return {
        "login": str(data.get("login", "")),
        "name": str(data.get("name", "") or ""),
        "avatar_url": str(data.get("avatar_url", "") or ""),
        "html_url": str(data.get("html_url", "") or ""),
    }


def parse_repo_source(source: str) -> tuple[str, str]:
    raw = (source or "").strip()
    if raw.startswith("github:"):
        raw = raw[len("github:"):]
    raw = raw.replace("https://github.com/", "").replace("http://github.com/", "")
    raw = raw.split("?", 1)[0].strip("/")
    if raw.endswith(".git"):
        raw = raw[:-4]
    parts = [p for p in raw.split("/") if p]
    if len(parts) < 2:
        raise ValueError("GitHub 仓库格式应为 owner/repo 或 github:owner/repo")
    return parts[0], parts[1]


def latest_release(owner: str, repo: str, token: str | None = None) -> dict:
    return api_request(f"/repos/{owner}/{repo}/releases/latest", token=token)


def release_summary(source: str, token: str | None = None) -> dict:
    owner, repo = parse_repo_source(source)
    data = latest_release(owner, repo, token=token)
    tag = str(data.get("tag_name") or data.get("name") or "").strip()
    version = tag[1:] if tag.lower().startswith("v") else tag
    assets = [
        {
            "name": str(a.get("name", "")),
            "size": int(a.get("size") or 0),
            "url": str(a.get("browser_download_url", "")),
        }
        for a in data.get("assets", [])
        if isinstance(a, dict)
    ]
    return {
        "owner": owner,
        "repo": repo,
        "tag": tag,
        "version": version,
        "name": str(data.get("name", "") or ""),
        "notes": str(data.get("body", "") or ""),
        "html_url": str(data.get("html_url", "") or ""),
        "published_at": str(data.get("published_at", "") or ""),
        "assets": assets,
    }


def resolve_update_source(source: str, token: str | None = None) -> str:
    """把 github:owner/repo 或 GitHub 仓库 URL 解析为 Release 里的 latest.json 地址。"""
    raw = (source or "").strip()
    is_gh = raw.startswith("github:") or "github.com/" in raw.lower()
    if not is_gh:
        return raw
    info = release_summary(raw, token=token)
    for name in ("latest.json", "release.json", "file_manifest.json"):
        for asset in info["assets"]:
            if asset["name"].lower() == name and asset["url"]:
                return asset["url"]
    raise ValueError("该 GitHub Release 未找到 latest.json 资产，无法作为更新源。")


__all__ = [
    "DEFAULT_SCOPE",
    "DeviceFlowDenied",
    "DeviceFlowPending",
    "DeviceFlowSlowDown",
    "api_request",
    "clear_token",
    "get_authenticated_user",
    "get_token",
    "latest_release",
    "mask_token",
    "parse_repo_source",
    "poll_device_token",
    "release_summary",
    "resolve_update_source",
    "save_client_id",
    "save_token",
    "saved_client_id",
    "start_device_flow",
    "wait_for_token",
]