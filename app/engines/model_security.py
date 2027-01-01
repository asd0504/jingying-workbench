"""模型安全审查：来源白名单、文件清单完整性、许可证、静态格式扫描与本地文件核查。

审查只读取模型文件，不加载、不执行模型权重。分为两档：
- 快速审查（deep=False）：检查注册表元数据、来源、许可证、SHA256 覆盖、路径安全与本地文件大小；
- 深度审查（deep=True）：额外对已下载文件做完整 SHA256 校验、safetensors 头校验与 pickle/TorchScript 危险操作码扫描。

结果结构：
    {key, name, safe, verdict: passed|warning|blocked, installed,
     errors: [...], warnings: [...], detail, checked_files, hashed_files, scanned_files}
"""

from __future__ import annotations

import io
import json
import os
import pickletools
import struct
import zipfile
from pathlib import Path
from typing import Any

ALLOWED_SOURCE_HOSTS = {
    "hf-mirror.com",
    "huggingface.co",
    "www.modelscope.cn",
    "modelscope.cn",
    # 官方 GitHub Release（目前仅用于 Real-ESRGAN 官方权重；重定向目标也需为 HTTPS）
    "github.com",
}

# 模型目录中绝不应出现的可执行/脚本扩展名
UNSAFE_EXTENSIONS = {
    ".exe", ".dll", ".com", ".bat", ".cmd", ".ps1", ".psm1", ".vbs", ".vbe",
    ".js", ".jse", ".wsf", ".wsh", ".msi", ".scr", ".lnk", ".hta", ".jar",
    ".sh", ".bash", ".py", ".pyw", ".pyd", ".so", ".dylib", ".reg",
}

PICKLE_EXTENSIONS = {".pt", ".pth", ".bin", ".ckpt", ".pkl", ".pickle", ".joblib"}
WEIGHT_EXTENSIONS = {".safetensors", ".pt", ".pth", ".bin", ".ckpt"}

DANGEROUS_MODULES = {
    "os", "posix", "nt", "subprocess", "sys", "ctypes", "shutil", "socket",
    "importlib", "builtins", "__builtin__", "pty", "commands", "webbrowser",
    "urllib", "http", "requests", "ftplib", "telnetlib", "multiprocessing",
}
DANGEROUS_NAMES = {
    "system", "popen", "eval", "exec", "execfile", "compile", "__import__",
    "open", "remove", "unlink", "rmtree", "spawn", "fork", "call", "check_output",
    "run", "Popen", "load", "loads", "kill", "killpg", "chmod", "chown",
}
SAFE_TORCH_MODULES = {
    "torch", "torch._utils", "torch.storage", "torch.nn", "torch.jit",
    "collections", "copyreg", "copy", "numbers", "numpy", "numpy.core",
    "numpy._core", "builtins", "__builtin__", "_codecs",
}


def _issue(level: str, code: str, message: str) -> dict[str, str]:
    return {"level": level, "code": code, "message": message}


def _host_of(url: str) -> str:
    from urllib.parse import urlparse

    try:
        p = urlparse(url)
    except Exception:  # noqa: BLE001
        return ""
    if p.scheme != "https":
        return ""
    return (p.hostname or "").lower()


def _check_source_urls(key: str, files: list[tuple[str, int, str]]) -> list[dict[str, str]]:
    issues: list[dict[str, str]] = []
    try:
        from scripts.download_models import urls_for_model
    except Exception as exc:  # noqa: BLE001
        return [_issue("error", "registry", f"无法读取下载源：{exc}")]
    seen: set[str] = set()
    bad: list[str] = []
    for rel, _size, _sha in files:
        try:
            urls = urls_for_model(key, rel)
        except Exception as exc:  # noqa: BLE001
            issues.append(_issue("error", "source", f"{rel} 无可用下载源：{exc}"))
            continue
        if not urls:
            issues.append(_issue("error", "source", f"{rel} 缺少下载地址"))
        for u in urls:
            host = _host_of(u)
            if not host or host not in ALLOWED_SOURCE_HOSTS:
                bad.append(u)
            seen.add(host)
    if bad:
        sample = bad[0]
        issues.append(_issue("error", "source", f"存在非白名单或非 HTTPS 下载源：{sample}"))
    return issues


def _check_manifest(files: list[tuple[str, int, str]]) -> list[dict[str, str]]:
    issues: list[dict[str, str]] = []
    for rel, size, sha in files:
        p = Path(rel)
        if p.is_absolute() or ".." in p.parts or ":" in rel or "\\.." in rel:
            issues.append(_issue("error", "path", f"清单路径不安全：{rel}"))
        if int(size) <= 0:
            issues.append(_issue("error", "manifest", f"{rel} 大小非法"))
        ext = p.suffix.lower()
        if ext in UNSAFE_EXTENSIONS:
            issues.append(_issue("error", "extension", f"{rel} 是不应出现在模型包中的可执行/脚本文件"))
        if ext in WEIGHT_EXTENSIONS:
            if not (isinstance(sha, str) and len(sha) == 64 and all(c in "0123456789abcdefABCDEF" for c in sha)):
                issues.append(_issue("error", "hash", f"权重文件 {rel} 缺少有效 SHA256"))
    return issues


def _check_pickle_ops(f) -> list[str]:
    """扫描 pickle 操作码流，返回危险调用列表；不执行任何内容。"""
    findings: list[str] = []
    last_strings: list[str] = []
    try:
        for op, arg, _pos in pickletools.genops(f):
            name = op.name
            if name in ("SHORT_BINUNICODE", "BINUNICODE", "UNICODE", "SHORT_BINSTRING", "BINSTRING", "STRING"):
                last_strings.append(str(arg))
                last_strings = last_strings[-2:]
                continue
            module = ""
            attr = ""
            if name == "GLOBAL":
                parts = str(arg).split(" ", 1)
                if len(parts) == 2:
                    module, attr = parts
            elif name == "INST":
                parts = str(arg).split(" ", 1)
                if len(parts) == 2:
                    module, attr = parts
            elif name == "STACK_GLOBAL" and len(last_strings) >= 2:
                module, attr = last_strings[-2], last_strings[-1]
            if module and attr:
                if module in DANGEROUS_MODULES and (attr in DANGEROUS_NAMES or module not in SAFE_TORCH_MODULES):
                    findings.append(f"{module}.{attr}")
                elif module == "builtins" and attr in DANGEROUS_NAMES:
                    findings.append(f"{module}.{attr}")
    except Exception as exc:  # noqa: BLE001
        findings.append(f"pickle 解析异常：{type(exc).__name__}")
    return findings


def _scan_pickle_file(path: Path) -> tuple[bool, list[str], str]:
    """返回 (ok, findings, note)。Torch zip 内嵌 pickle 也会被扫描。"""
    findings: list[str] = []
    try:
        if zipfile.is_zipfile(path):
            with zipfile.ZipFile(path) as zf:
                names = [n for n in zf.namelist() if n.lower().endswith((".pkl", ".pickle"))]
                for n in names[:64]:
                    try:
                        with zf.open(n) as f:
                            findings.extend(_check_pickle_ops(f))
                    except Exception as exc:  # noqa: BLE001
                        findings.append(f"{n} 解析异常：{type(exc).__name__}")
            return (not findings), findings, f"ZIP 内 {len(names)} 个 pickle"
        with open(path, "rb") as f:
            findings = _check_pickle_ops(f)
        return (not findings), findings, "裸 pickle"
    except Exception as exc:  # noqa: BLE001
        return False, [f"无法读取：{type(exc).__name__}"], "读取失败"


def validate_safetensors(path: Path) -> tuple[bool, str]:
    """只读校验 safetensors 头部与数据区间，不加载权重。"""
    try:
        file_size = path.stat().st_size
        if file_size < 10:
            return False, "文件过小"
        with open(path, "rb") as f:
            raw_len = f.read(8)
            if len(raw_len) != 8:
                return False, "头部长度不完整"
            header_len = struct.unpack("<Q", raw_len)[0]
            if header_len <= 0 or header_len > 100 * 1024 * 1024 or 8 + header_len > file_size:
                return False, "头部长度非法"
            header_raw = f.read(header_len)
        try:
            header = json.loads(header_raw.decode("utf-8"))
        except Exception:  # noqa: BLE001
            return False, "头部不是合法 JSON"
        if not isinstance(header, dict):
            return False, "头部结构非法"
        data_len = file_size - 8 - header_len
        tensors = 0
        for name, meta in header.items():
            if name == "__metadata__":
                continue
            if not isinstance(meta, dict):
                return False, f"张量 {name} 描述非法"
            dtype = meta.get("dtype")
            shape = meta.get("shape")
            offsets = meta.get("data_offsets")
            if not isinstance(dtype, str) or not isinstance(shape, list):
                return False, f"张量 {name} 缺少 dtype/shape"
            if not isinstance(offsets, list) or len(offsets) != 2:
                return False, f"张量 {name} 数据区间非法"
            try:
                start, end = int(offsets[0]), int(offsets[1])
            except Exception:  # noqa: BLE001
                return False, f"张量 {name} 偏移非整数"
            if start < 0 or end < start or end > data_len:
                return False, f"张量 {name} 数据区间越界"
            if any((not isinstance(d, int)) or d < 0 for d in shape):
                return False, f"张量 {name} 维度非法"
            tensors += 1
        return True, f"{tensors} 个张量，头部合法"
    except Exception as exc:  # noqa: BLE001
        return False, f"校验异常：{type(exc).__name__}"


def _audit_local_files(key: str, info: dict[str, Any], files: list[tuple[str, int, str]], deep: bool) -> dict[str, Any]:
    from app.engines.model_manager import _sha256, model_path

    root = model_path(key)
    layout = info.get("layout", "dir")
    issues: list[dict[str, str]] = []
    installed = root.exists()
    checked = hashed = scanned = 0
    expected_rel: set[str] = set()

    for rel, size, sha in files:
        expected_rel.add(rel)
        dest = root if layout == "file" else root / rel
        if not dest.exists():
            continue
        checked += 1
        actual_size = dest.stat().st_size
        if actual_size != int(size):
            issues.append(_issue("error", "size", f"{rel} 大小不符（{actual_size} / {size}）"))
            continue
        ext = dest.suffix.lower()
        if deep and sha:
            if _sha256(dest) != sha.lower():
                issues.append(_issue("error", "sha256", f"{rel} SHA256 不一致，文件可能被篡改或损坏"))
            else:
                hashed += 1
        if ext == ".safetensors":
            ok, note = validate_safetensors(dest)
            scanned += 1
            if not ok:
                issues.append(_issue("error", "safetensors", f"{rel} safetensors 校验失败：{note}"))
        elif ext in PICKLE_EXTENSIONS:
            ok, findings, note = _scan_pickle_file(dest)
            scanned += 1
            if not ok:
                issues.append(_issue("error", "pickle", f"{rel} 静态扫描未通过（{note}）：{'; '.join(findings[:5])}"))
        # 其余配置文件只做大小/哈希校验

    # 目录型模型：检查清单外文件（特别是可执行文件）
    unexpected_unsafe: list[str] = []
    unexpected_other: list[str] = []
    if installed and layout == "dir":
        for dirpath, _dirnames, filenames in os.walk(root):
            for fn in filenames:
                p = Path(dirpath) / fn
                rel = p.relative_to(root).as_posix()
                if rel.endswith(".part") or rel.endswith(".download") or fn in (".DS_Store", "Thumbs.db"):
                    continue
                if rel in expected_rel:
                    continue
                ext = p.suffix.lower()
                if ext in UNSAFE_EXTENSIONS:
                    unexpected_unsafe.append(rel)
                else:
                    unexpected_other.append(rel)
    if unexpected_unsafe:
        issues.append(_issue("error", "unexpected", "模型目录存在清单外可执行/脚本文件：" + "、".join(unexpected_unsafe[:5])))
    if unexpected_other:
        issues.append(_issue("warning", "unexpected", f"模型目录存在 {len(unexpected_other)} 个清单外文件（将忽略）"))

    return {
        "installed": installed,
        "issues": issues,
        "checked_files": checked,
        "hashed_files": hashed,
        "scanned_files": scanned,
    }


def audit_model(key: str, deep: bool = False) -> dict[str, Any]:
    """对单个模型进行安全审查；未知模型直接判定 blocked。"""
    from scripts.download_models import ALL_MODEL_KEYS, model_files, model_info

    if key not in ALL_MODEL_KEYS:
        return {
            "key": key,
            "name": key,
            "safe": False,
            "verdict": "blocked",
            "installed": False,
            "errors": [_issue("error", "unknown", "不在受信任模型白名单内")],
            "warnings": [],
            "detail": "未知模型，不在受信任白名单内。",
            "checked_files": 0,
            "hashed_files": 0,
            "scanned_files": 0,
        }
    info = model_info(key)
    files = model_files(key)
    errors: list[dict[str, str]] = []
    warnings: list[dict[str, str]] = []

    license_name = str(info.get("license") or "").strip()
    if not license_name or license_name == "见源仓库":
        errors.append(_issue("error", "license", "缺少明确的许可证信息"))
    if not files:
        errors.append(_issue("error", "manifest", "模型文件清单为空"))

    errors.extend(_check_manifest(files))
    errors.extend(_check_source_urls(key, files))

    local = _audit_local_files(key, info, files, deep=deep)
    for it in local["issues"]:
        (errors if it["level"] == "error" else warnings).append(it)

    safe = not errors
    if not safe:
        verdict = "blocked"
    elif warnings:
        verdict = "warning"
    else:
        verdict = "passed"

    if not safe:
        detail = "未通过安全审查：" + "；".join(e["message"] for e in errors[:3])
    elif not local["installed"] or local["checked_files"] == 0:
        detail = "来源、许可证与文件清单审查通过（模型尚未下载）；下载后建议再做深度审查。"
    elif deep:
        detail = (
            f"深度安全审查通过：{local['checked_files']} 个文件大小核对，"
            f"{local['hashed_files']} 个 SHA256 校验，{local['scanned_files']} 个权重文件静态扫描。"
        )
    else:
        detail = (
            f"快速安全审查通过：{local['checked_files']} 个文件大小核对；"
            "点击「安全审查」可执行完整 SHA256 与静态扫描。"
        )
    if warnings:
        detail += "（提示：" + "；".join(w["message"] for w in warnings[:2]) + "）"

    return {
        "key": key,
        "name": info["name"],
        "safe": safe,
        "verdict": verdict,
        "installed": bool(local["installed"]),
        "errors": errors,
        "warnings": warnings,
        "detail": detail,
        "checked_files": local["checked_files"],
        "hashed_files": local["hashed_files"],
        "scanned_files": local["scanned_files"],
    }


def audit_all(deep: bool = False) -> list[dict[str, Any]]:
    from scripts.download_models import ALL_MODEL_KEYS

    return [audit_model(k, deep=deep) for k in ALL_MODEL_KEYS]


def format_audit_report(report: dict[str, Any]) -> str:
    mark = {"passed": "✓ 通过", "warning": "⚠ 有提示", "blocked": "✗ 未通过"}.get(
        report.get("verdict", ""), str(report.get("verdict", ""))
    )
    lines = [f"安全审查：{mark} · {report.get('detail', '')}"]
    for err in report.get("errors", []):
        lines.append(f"  - {err['message']}")
    for warn in report.get("warnings", []):
        lines.append(f"  - 提示：{warn['message']}")
    return "\n".join(lines)


# ---------------- 许可证确认记录（QSettings） ----------------

def _license_hash(key: str) -> str:
    import hashlib

    from scripts.download_models import model_info

    lic = str(model_info(key).get("license") or "")
    return hashlib.sha256(lic.encode("utf-8")).hexdigest()[:16]


def accept_license(key: str) -> None:
    try:
        from PySide6.QtCore import QSettings
        from app.runtime.paths import APP, ORG

        s = QSettings(ORG, APP)
        s.setValue(f"security/acceptedLicense/{key}", _license_hash(key))
        s.sync()
    except Exception:  # noqa: BLE001
        pass


def license_acknowledged(key: str) -> bool:
    try:
        from PySide6.QtCore import QSettings
        from app.runtime.paths import APP, ORG

        val = str(QSettings(ORG, APP).value(f"security/acceptedLicense/{key}", "") or "")
        return bool(val) and val == _license_hash(key)
    except Exception:  # noqa: BLE001
        return False


__all__ = [
    "ALLOWED_SOURCE_HOSTS",
    "UNSAFE_EXTENSIONS",
    "audit_model",
    "audit_all",
    "format_audit_report",
    "validate_safetensors",
    "accept_license",
    "license_acknowledged",
]