"""应用内更新通用方案：可配置 HTTPS 清单 / 本地离线清单 + 文件级增量更新。

清单格式（latest.json / file_manifest.json，schema=1）::

    {
      "schema": 1,
      "version": "0.7.0",
      "notes": "更新说明",
      "min_compatible_version": "0.6.0",
      "files": [
        {"path": "_internal/foo.dll", "size": 123, "sha256": "…64位…", "url": "files/_internal/foo.dll"}
      ],
      "delete": ["旧的废弃文件"]
    }

- 清单可通过设置页配置为 https://…/latest.json，也可以是本机 latest.json 路径（离线测试/内网分发）。
- 文件 url 缺省为相对清单地址的 ``files/<path>``；本地清单则相对清单所在目录解析。
- 只下载与本地不一致的文件到 staging，校验大小和 SHA256；由 updater 在主程序退出后切换文件，
  失败自动回滚；安装目录下的 ``file_manifest.json`` 记录当前已安装版本，用于下次快速比对。
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

from app.engines.common import CancelledError

MANIFEST_SCHEMA = 1
LOCAL_MANIFEST_NAME = "file_manifest.json"
STAGED_MANIFEST_NAME = "update.json"
_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_MAX_MANIFEST_BYTES = 20 * 1024 * 1024


# ---------------- 基础工具 ----------------

def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def version_key(version: str) -> tuple[int, ...]:
    nums = re.findall(r"\d+", str(version or ""))
    if not nums:
        return (0,)
    return tuple(int(n) for n in nums[:4])


def compare_versions(a: str, b: str) -> int:
    ka, kb = version_key(a), version_key(b)
    n = max(len(ka), len(kb))
    ka = ka + (0,) * (n - len(ka))
    kb = kb + (0,) * (n - len(kb))
    return (ka > kb) - (ka < kb)


def is_newer(candidate: str, current: str) -> bool:
    return compare_versions(candidate, current) > 0


def safe_rel_path(rel: str) -> str:
    """规范化并校验清单中的相对路径，拒绝绝对路径与目录穿越。"""
    raw = str(rel or "").replace("\\", "/").strip()
    if not raw:
        raise ValueError("清单中的文件路径为空")
    if raw.startswith("/") or re.match(r"^[A-Za-z]:", raw):
        raise ValueError(f"不允许绝对路径：{rel}")
    parts = [p for p in raw.split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts):
        raise ValueError(f"不允许目录穿越：{rel}")
    if not parts:
        raise ValueError(f"无效路径：{rel}")
    return "/".join(parts)


def _norm_sha(value: str) -> str:
    s = str(value or "").strip().lower()
    if not _HEX64.match(s):
        raise ValueError(f"SHA256 格式不正确：{value!r}")
    return s


def validate_manifest(data: dict) -> dict:
    if not isinstance(data, dict):
        raise ValueError("更新清单格式错误：根节点必须是对象")
    schema = data.get("schema", 1)
    if int(schema) != MANIFEST_SCHEMA:
        raise ValueError(f"不支持的清单 schema：{schema}")
    version = str(data.get("version", "") or "").strip()
    if not version:
        raise ValueError("更新清单缺少 version")
    raw_files = data.get("files")
    if not isinstance(raw_files, list) or not raw_files:
        raise ValueError("更新清单缺少 files 列表")
    files: list[dict] = []
    seen: set[str] = set()
    for item in raw_files:
        if not isinstance(item, dict):
            raise ValueError("更新清单 files 项必须是对象")
        rel = safe_rel_path(item.get("path", ""))
        if rel in seen:
            raise ValueError(f"更新清单路径重复：{rel}")
        seen.add(rel)
        try:
            size = int(item.get("size"))
        except Exception as exc:  # noqa: BLE001
            raise ValueError(f"文件大小无效：{rel}") from exc
        if size < 0:
            raise ValueError(f"文件大小无效：{rel}")
        entry = {
            "path": rel,
            "size": size,
            "sha256": _norm_sha(item.get("sha256", "")),
        }
        url = item.get("url")
        if url:
            entry["url"] = str(url)
        files.append(entry)
    delete: list[str] = []
    raw_delete = data.get("delete", []) or []
    if not isinstance(raw_delete, list):
        raise ValueError("更新清单 delete 必须是列表")
    for p in raw_delete:
        rel = safe_rel_path(p)
        if rel not in seen:
            delete.append(rel)
    out = {
        "schema": MANIFEST_SCHEMA,
        "version": version,
        "notes": str(data.get("notes", "") or ""),
        "published_at": str(data.get("published_at", "") or ""),
        "files": files,
    }
    min_ver = str(data.get("min_compatible_version", "") or "").strip()
    if min_ver:
        out["min_compatible_version"] = min_ver
    if delete:
        out["delete"] = delete
    return out


# ---------------- 清单读取与检查 ----------------

def _is_url(source: str) -> bool:
    scheme = urllib.parse.urlparse(source).scheme.lower()
    return scheme in ("http", "https", "file")


def load_manifest_from_source(source: str | os.PathLike[str], timeout: int = 20) -> dict:
    """读取清单；支持 https/http URL、file:// URL、本地文件路径与 github:owner/repo。"""
    src = str(source or "").strip()
    if not src:
        raise ValueError("未配置更新清单地址（HTTPS latest.json 或本地 latest.json 路径）")
    auth_headers: dict[str, str] = {}
    if src.startswith("github:") or "github.com/" in src.lower():
        try:
            from app.engines.github_integration import get_token, resolve_update_source

            token = get_token()
            src = resolve_update_source(src, token=token or None)
            if token:
                auth_headers["Authorization"] = f"Bearer {token}"
        except ValueError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise ValueError(f"无法从 GitHub Release 解析更新清单：{exc}") from exc
    parsed = urllib.parse.urlparse(src)
    scheme = parsed.scheme.lower()
    if scheme in ("http", "https"):
        headers = {"User-Agent": "JingYing-updater/1.0", **auth_headers}
        req = urllib.request.Request(src, headers=headers)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read(_MAX_MANIFEST_BYTES + 1)
        if len(raw) > _MAX_MANIFEST_BYTES:
            raise ValueError("更新清单过大，已拒绝")
        data = json.loads(raw.decode("utf-8-sig"))
        return {"manifest": validate_manifest(data), "source": src, "kind": "remote"}
    path = Path(urllib.request.url2pathname(parsed.path)) if scheme == "file" else Path(src)
    if not path.exists():
        raise FileNotFoundError(f"更新清单不存在：{src}")
    if path.stat().st_size > _MAX_MANIFEST_BYTES:
        raise ValueError("更新清单过大，已拒绝")
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    return {"manifest": validate_manifest(data), "source": str(path.resolve()), "kind": "local"}


def fetch_manifest(source: str | os.PathLike[str]) -> dict:
    return load_manifest_from_source(source)["manifest"]


def check_for_update(source: str | os.PathLike[str], current_version: str | None = None) -> dict:
    """检查更新：返回是否可用、是否兼容、远端清单与下载地址来源。"""
    from app import __version__

    current = str(current_version or __version__)
    info = load_manifest_from_source(source)
    manifest = info["manifest"]
    remote = manifest["version"]
    available = is_newer(remote, current)
    compatible = True
    min_ver = manifest.get("min_compatible_version")
    if min_ver and compare_versions(current, min_ver) < 0:
        compatible = False
    return {
        "available": bool(available and compatible),
        "newer": available,
        "compatible": compatible,
        "current_version": current,
        "remote_version": remote,
        "notes": manifest.get("notes", ""),
        "published_at": manifest.get("published_at", ""),
        "manifest": manifest,
        "source": info["source"],
        "kind": info["kind"],
        "min_compatible_version": min_ver or "",
    }


def _resolve_asset(entry: dict, manifest_info: dict) -> str:
    """把清单里的相对 url 解析成可读取的 URL 或本地路径字符串。"""
    rel = entry["path"]
    url = entry.get("url") or ("files/" + urllib.parse.quote(rel, safe="/"))
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme.lower() in ("http", "https", "file"):
        return url
    if manifest_info["kind"] == "remote":
        return urllib.parse.urljoin(manifest_info["source"], url)
    base = Path(manifest_info["source"]).resolve().parent
    return str(base / Path(urllib.parse.unquote(url)))


# ---------------- 差异计划 ----------------

def _load_local_manifest(install_dir: Path) -> dict[str, dict]:
    p = install_dir / LOCAL_MANIFEST_NAME
    if not p.exists():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        if int(data.get("schema", 1)) != MANIFEST_SCHEMA:
            return {}
        out = {}
        for f in data.get("files", []):
            if isinstance(f, dict) and f.get("path") and f.get("sha256"):
                out[safe_rel_path(f["path"])] = f
        return out
    except Exception:  # noqa: BLE001
        return {}


def plan_update(manifest: dict, install_dir: str | os.PathLike[str], manifest_info: dict | None = None) -> dict:
    """比较远端清单与本地文件，只返回有变化的文件与待删除文件。"""
    data = validate_manifest(manifest)
    root = Path(install_dir).resolve()
    recorded = _load_local_manifest(root)
    info = manifest_info or {}
    changes: list[dict] = []
    unchanged = 0
    total_bytes = 0
    for entry in data["files"]:
        rel = entry["path"]
        local = root / rel
        if local.exists() and local.is_file():
            rec = recorded.get(rel)
            if (
                rec
                and rec.get("sha256") == entry["sha256"]
                and int(rec.get("size", -1)) == entry["size"]
                and local.stat().st_size == entry["size"]
            ):
                unchanged += 1
                continue
            if local.stat().st_size == entry["size"] and sha256_file(local) == entry["sha256"]:
                unchanged += 1
                continue
            reason = "modified"
        else:
            reason = "missing"
        item = {
            "path": rel,
            "size": entry["size"],
            "sha256": entry["sha256"],
            "url": entry.get("url") or "",
            "reason": reason,
            "source": _resolve_asset(entry, info) if info else "",
        }
        changes.append(item)
        total_bytes += entry["size"]
    deletes = [rel for rel in data.get("delete", []) if (root / rel).exists()]
    return {
        "version": data["version"],
        "changes": changes,
        "deletes": deletes,
        "unchanged": unchanged,
        "total_bytes": total_bytes,
        "change_count": len(changes),
    }


# ---------------- 下载 ---------------

def _copy_local_file(src: Path, dest: Path, progress_cb=None, cancel_event=None) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    part.unlink(missing_ok=True)
    total = src.stat().st_size if src.exists() else 0
    done = 0
    try:
        if not src.exists():
            raise FileNotFoundError(f"更新源文件不存在：{src}")
        with open(src, "rb") as fi, open(part, "wb") as fo:
            while True:
                if cancel_event is not None and cancel_event.is_set():
                    raise CancelledError("已取消")
                chunk = fi.read(1024 * 1024)
                if not chunk:
                    break
                fo.write(chunk)
                done += len(chunk)
                if progress_cb is not None:
                    progress_cb(done, total)
        os.replace(part, dest)
    except BaseException:
        if not (cancel_event is not None and cancel_event.is_set()):
            part.unlink(missing_ok=True)
        raise


def _download_remote_file(url: str, dest: Path, size: int, sha256: str, progress_cb=None, cancel_event=None) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    existing = part.stat().st_size if part.exists() else 0
    if existing > size:
        part.unlink(missing_ok=True)
        existing = 0
    headers = {"User-Agent": "JingYing-updater/1.0"}
    if existing > 0:
        headers["Range"] = f"bytes={existing}-"
    req = urllib.request.Request(url, headers=headers)
    cancelled = False
    try:
        with urllib.request.urlopen(req, timeout=60) as resp, open(part, "ab" if existing > 0 else "wb") as fo:
            code = getattr(resp, "status", None) or resp.getcode()
            if existing > 0 and code != 206:
                fo.close()
                fo = open(part, "wb")
                existing = 0
            done = existing
            if progress_cb is not None:
                progress_cb(done, size)
            while True:
                if cancel_event is not None and cancel_event.is_set():
                    cancelled = True
                    raise CancelledError("已取消")
                chunk = resp.read(1024 * 1024)
                if not chunk:
                    break
                fo.write(chunk)
                done += len(chunk)
                if progress_cb is not None:
                    progress_cb(done, size)
        if cancel_event is not None and cancel_event.is_set():
            cancelled = True
            raise CancelledError("已取消")
        if part.stat().st_size != size:
            raise RuntimeError(f"更新文件大小不符：{dest.name}（{part.stat().st_size} != {size}）")
        if sha256_file(part) != sha256:
            raise RuntimeError(f"更新文件 SHA256 校验失败：{dest.name}")
        os.replace(part, dest)
    except BaseException:
        if not cancelled:
            try:
                part.unlink(missing_ok=True)
            except OSError:
                pass
        raise


def download_staged_file(source: str, dest: Path, size: int, sha256: str, progress_cb=None, cancel_event=None) -> None:
    """下载/复制单个更新文件到 staging 并校验。"""
    if dest.exists() and dest.stat().st_size == size and sha256_file(dest) == sha256:
        if progress_cb is not None:
            progress_cb(size, size)
        return
    parsed = urllib.parse.urlparse(str(source))
    if parsed.scheme.lower() in ("http", "https"):
        _download_remote_file(str(source), dest, size, sha256, progress_cb, cancel_event)
    else:
        local_path = Path(urllib.request.url2pathname(parsed.path)) if parsed.scheme.lower() == "file" else Path(source)
        _copy_local_file(local_path, dest, progress_cb, cancel_event)
    if dest.stat().st_size != size or sha256_file(dest) != sha256:
        dest.unlink(missing_ok=True)
        raise RuntimeError(f"更新文件校验失败：{dest.name}")


def download_update(
    manifest: dict,
    plan: dict,
    manifest_info: dict,
    staging_dir: str | os.PathLike[str],
    *,
    progress_cb=None,
    cancel_event: threading.Event | None = None,
) -> Path:
    """按计划把变更文件下载到 staging/files，并写入 update.json。"""
    data = validate_manifest(manifest)
    stage = Path(staging_dir)
    files_root = stage / "files"
    files_root.mkdir(parents=True, exist_ok=True)
    # 更新清单里记录相对 url（不把本地路径写进 staging 清单）
    clean_manifest = dict(data)
    clean_manifest["files"] = [
        {k: v for k, v in f.items() if k != "source"} for f in data["files"]
    ]
    # changes 只列出需要真正替换的文件（未变化的文件不复制到 staging，更新时跳过）
    clean_manifest["changes"] = [c["path"] for c in plan.get("changes", [])]
    (stage / STAGED_MANIFEST_NAME).write_text(
        json.dumps(clean_manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    changes = plan.get("changes", [])
    total = sum(int(c["size"]) for c in changes)
    offset = 0
    for idx, c in enumerate(changes):
        if cancel_event is not None and cancel_event.is_set():
            raise CancelledError("已取消")
        entry = {"path": c["path"], "url": c.get("url", "")}
        src = c.get("source") or _resolve_asset(entry, manifest_info)
        dest = files_root / c["path"]

        def on_progress(done: int, size: int, _offset=offset, _idx=idx, _path=c["path"], _size=int(c["size"])) -> None:
            if progress_cb is None:
                return
            agg = _offset + min(int(size) or _size, done) if isinstance(done, int) else _offset
            pct = int(agg * 100 / max(1, total)) if total > 0 else 0
            progress_cb(agg, max(1, total), f"下载更新 {_idx + 1}/{len(changes)} · {_path}（{pct}%）")

        download_staged_file(src, dest, int(c["size"]), c["sha256"], on_progress, cancel_event)
        offset += int(c["size"])
        if progress_cb is not None:
            progress_cb(offset, max(1, total), f"已下载 {idx + 1}/{len(changes)} 个更新文件")
    if progress_cb is not None and not changes:
        progress_cb(1, 1, "所有文件已是最新，无需下载")
    return stage


# ---------------- 应用更新与回滚 ----------------

def _write_local_manifest(install_dir: Path, manifest: dict) -> None:
    local = {
        "schema": MANIFEST_SCHEMA,
        "version": manifest["version"],
        "generated_at": datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
        "files": [
            {"path": f["path"], "size": f["size"], "sha256": f["sha256"]} for f in manifest["files"]
        ],
    }
    if manifest.get("delete"):
        local["delete"] = list(manifest["delete"])
    target = install_dir / LOCAL_MANIFEST_NAME
    tmp = target.with_name(target.name + ".new")
    tmp.write_text(json.dumps(local, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, target)


def apply_staged_update(
    staging_dir: str | os.PathLike[str],
    install_dir: str | os.PathLike[str],
    manifest: dict,
    backup_dir: str | os.PathLike[str] | None = None,
) -> dict:
    """把 staging/files 应用到安装目录；失败时按备份回滚。返回操作摘要。

    该函数在进程内执行，适用于源码运行模式/测试；安装版由 JingYingUpdater.exe
    在主程序退出后完成同样流程。
    """
    data = validate_manifest(manifest)
    stage = Path(staging_dir)
    files_root = stage / "files"
    root = Path(install_dir)
    backup = Path(backup_dir) if backup_dir else stage / "backup"
    backup.mkdir(parents=True, exist_ok=True)

    # staging/update.json 中的 changes 列出实际下载的差异文件；未变化的文件无需在 staging 中
    only: set[str] | None = None
    staged_path = stage / STAGED_MANIFEST_NAME
    if staged_path.exists():
        try:
            staged_raw = json.loads(staged_path.read_text(encoding="utf-8"))
            if str(staged_raw.get("version", "")) == data["version"] and isinstance(staged_raw.get("changes"), list):
                only = {safe_rel_path(p) for p in staged_raw["changes"]}
        except Exception:  # noqa: BLE001
            only = None
    apply_files = [f for f in data["files"] if only is None or f["path"] in only]

    # 预检：所有待替换文件已下载且校验通过，避免改到一半才发现缺文件
    for entry in apply_files:
        src = files_root / entry["path"]
        if not src.exists():
            raise FileNotFoundError(f"staging 缺少更新文件：{entry['path']}")
        if src.stat().st_size != entry["size"] or sha256_file(src) != entry["sha256"]:
            raise RuntimeError(f"staging 文件校验失败：{entry['path']}")

    ops: list[tuple[Path, Path | None]] = []  # (目标路径, 备份路径或 None)
    try:
        for entry in apply_files:
            rel = entry["path"]
            src = files_root / rel
            dest = root / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            bk: Path | None = None
            if dest.exists():
                bk = backup / rel
                bk.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(dest, bk)
            tmp = dest.with_name(dest.name + ".update_new")
            shutil.copy2(src, tmp)
            os.replace(tmp, dest)
            ops.append((dest, bk))
        for rel in data.get("delete", []):
            dest = root / rel
            if dest.exists():
                bk = backup / rel
                bk.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(dest, bk)
                dest.unlink()
                ops.append((dest, bk))
        local_manifest = root / LOCAL_MANIFEST_NAME
        old_manifest = None
        if local_manifest.exists():
            old_manifest = backup / LOCAL_MANIFEST_NAME
            old_manifest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(local_manifest, old_manifest)
        _write_local_manifest(root, data)
        return {
            "ok": True,
            "version": data["version"],
            "updated": len(apply_files),
            "deleted": len(data.get("delete", [])),
            "backup_dir": str(backup),
        }
    except BaseException:
        for dest, bk in reversed(ops):
            try:
                if bk is not None and bk.exists():
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(bk, dest)
                elif dest.exists():
                    dest.unlink()
            except Exception:  # noqa: BLE001
                pass
        raise


def updater_exe_path(install_dir: str | os.PathLike[str]) -> Path:
    env = os.environ.get("JINGYING_UPDATER_EXE")
    if env:
        return Path(env)
    root = Path(install_dir)
    return root / "_internal" / "tools" / "updater" / "JingYingUpdater.exe"


def schedule_update_install(
    staging_dir: str | os.PathLike[str],
    install_dir: str | os.PathLike[str],
    manifest: dict,
    *,
    restart: bool = True,
    pid: int | None = None,
) -> int:
    """启动 updater 进程（安装版）：等待主程序退出后替换文件、失败回滚并可选重启。"""
    root = Path(install_dir)
    exe = updater_exe_path(root)
    if not exe.exists():
        raise FileNotFoundError(f"未找到更新程序：{exe}")
    stage = Path(staging_dir)
    backup = stage / "backup_cs"
    args = [
        str(exe),
        "--source", str(stage / "files"),
        "--target", str(root),
        "--manifest", str(stage / STAGED_MANIFEST_NAME),
        "--backup", str(backup),
        "--pid", str(pid if pid is not None else os.getpid()),
    ]
    if restart:
        app_exe = root / "JingYing.exe"
        args += ["--restart", str(app_exe)]
    creationflags = 0
    if sys.platform.startswith("win"):
        creationflags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(
            subprocess, "CREATE_NEW_PROCESS_GROUP", 0
        )
    proc = subprocess.Popen(
        args,
        cwd=str(stage),
        creationflags=creationflags,
        close_fds=True,
    )
    return int(proc.pid)


# ---------------- 清单生成（构建脚本复用） ----------------

def _should_skip(rel: str) -> bool:
    r = rel.replace("\\", "/")
    if r == LOCAL_MANIFEST_NAME:
        return True
    if r.startswith("models/") or r.startswith("_internal/models/"):
        return True
    if r.endswith(".part") or r.endswith(".update_new") or r.endswith(".pyc"):
        return True
    return False


def build_local_manifest(
    root: str | os.PathLike[str],
    version: str,
    *,
    notes: str = "",
    min_compatible_version: str = "",
    progress_cb=None,
) -> dict:
    """扫描安装目录（排除模型目录）生成 file_manifest.json 内容。"""
    base = Path(root)
    files: list[dict] = []
    candidates: list[tuple[str, Path]] = []
    for p in sorted(base.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(base).as_posix()
        if _should_skip(rel):
            continue
        candidates.append((rel, p))
    total = len(candidates)
    for idx, (rel, p) in enumerate(candidates):
        files.append({"path": rel, "size": p.stat().st_size, "sha256": sha256_file(p)})
        if progress_cb is not None:
            progress_cb(idx + 1, total, rel)
    manifest = {
        "schema": MANIFEST_SCHEMA,
        "version": str(version),
        "notes": notes,
        "published_at": datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
        "files": files,
    }
    if min_compatible_version:
        manifest["min_compatible_version"] = min_compatible_version
    return validate_manifest(manifest)


def build_remote_manifest(local_manifest: dict, notes: str = "", min_compatible_version: str = "") -> dict:
    """在本地清单基础上添加相对 URL：files/<url-encoded path>。"""
    data = json.loads(json.dumps(local_manifest))
    for f in data["files"]:
        f["url"] = "files/" + urllib.parse.quote(f["path"], safe="/")
    if notes:
        data["notes"] = notes
    if min_compatible_version:
        data["min_compatible_version"] = min_compatible_version
    return validate_manifest(data)