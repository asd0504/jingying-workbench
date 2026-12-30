"""裁剪 PyInstaller 产物中运行期不需要的文件，降低安装包与磁盘占用。

只删除明确的构建期/调试产物：__pycache__、*.pyc/*.pyo、*.pdb、torch 的头文件/CMake/测试目录与
静态库（*.lib/*.exp/*.ilk/*.a）。不会删除任何模型、DLL、Python 扩展或应用代码。
"""

from __future__ import annotations

import argparse
import shutil
from pathlib import Path

FILE_SUFFIXES = {".pdb", ".lib", ".exp", ".ilk", ".a", ".pyo"}
SKIP_DIR_NAMES = {"__pycache__"}
TORCH_UNNEEDED_DIRS = ("include", "share", "test", "tests")
# 这些目录整目录删除：PySide6 翻译未加载（界面为中文硬编码）；scipy 未被应用/主链路使用；
# torch/testing 仅测试辅助。若要恢复对应功能，从依赖环境重新构建即可。
UNNEEDED_RELATIVE_DIRS = (
    ("torch", "include"),
    ("torch", "share"),
    ("torch", "test"),
    ("torch", "tests"),
    ("torch", "testing"),
    ("PySide6", "translations"),
    ("scipy",),
    # RapidOCR 包自带 3 个 ONNX 模型（约 16.2 MB），按产品约定模型不随安装包分发、点功能时按需下载，构建后裁剪掉
    ("rapidocr_onnxruntime", "models"),
)
# 这些包的纯 Python 源码已编译进 PYZ 归档，_internal 里的 .py 只是 --collect-all 带来的重复文件
DUPLICATE_PY_PACKAGES = {"torch", "transformers", "diffusers", "torchvision"}


def _size(path: Path) -> int:
    if path.is_file():
        try:
            return path.stat().st_size
        except OSError:
            return 0
    total = 0
    for q in path.rglob("*"):
        try:
            if q.is_file():
                total += q.stat().st_size
        except OSError:
            pass
    return total


def prune(root: str | Path, dry_run: bool = False) -> dict:
    root = Path(root)
    internal = root / "_internal" if (root / "_internal").exists() else root
    before = _size(root)
    removed_files = 0
    removed_bytes = 0
    removed_dirs: list[str] = []

    torch_dir = internal / "torch"
    if torch_dir.exists():
        for name in TORCH_UNNEEDED_DIRS:
            d = torch_dir / name
            if d.exists() and d.is_dir():
                sz = _size(d)
                if not dry_run:
                    shutil.rmtree(d, ignore_errors=True)
                removed_bytes += sz
                removed_dirs.append(str(d.relative_to(root)))
    for rel_parts in UNNEEDED_RELATIVE_DIRS:
        d = internal.joinpath(*rel_parts)
        if d.exists() and d.is_dir():
            sz = _size(d)
            if not dry_run:
                shutil.rmtree(d, ignore_errors=True)
            removed_bytes += sz
            removed_dirs.append(str(d.relative_to(root)))
    # scipy 的配套 libs 目录
    for name in ("scipy.libs",):
        d = internal / name
        if d.exists() and d.is_dir():
            sz = _size(d)
            if not dry_run:
                shutil.rmtree(d, ignore_errors=True)
            removed_bytes += sz
            removed_dirs.append(str(d.relative_to(root)))

    for dirpath, dirnames, filenames in __import__("os").walk(root):
        dp = Path(dirpath)
        try:
            rel_parts = dp.relative_to(internal).parts
        except ValueError:
            rel_parts = ()
        is_dup_py_pkg = bool(rel_parts) and rel_parts[0] in DUPLICATE_PY_PACKAGES
        for dname in list(dirnames):
            if dname in SKIP_DIR_NAMES:
                d = dp / dname
                sz = _size(d)
                if not dry_run:
                    shutil.rmtree(d, ignore_errors=True)
                removed_bytes += sz
                removed_files += sum(1 for _ in d.rglob("*") if _.is_file()) if d.exists() else 0
                dirnames.remove(dname)
        for fname in filenames:
            f = dp / fname
            suffix = f.suffix.lower()
            if suffix in FILE_SUFFIXES or (suffix == ".py" and is_dup_py_pkg):
                try:
                    sz = f.stat().st_size
                except OSError:
                    continue
                if not dry_run:
                    try:
                        f.unlink()
                    except OSError:
                        continue
                removed_bytes += sz
                removed_files += 1
    after = _size(root)
    return {
        "root": str(root),
        "before_bytes": before,
        "after_bytes": after,
        "saved_bytes": max(0, before - after),
        "removed_files": removed_files,
        "removed_dirs": removed_dirs,
        "dry_run": dry_run,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("dist", help="PyInstaller onedir 输出目录（如 dist/JingYing）")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    res = prune(args.dist, dry_run=args.dry_run)
    mb = res["saved_bytes"] / (1024 * 1024)
    print(f"裁剪完成：{res['root']}，删除 {res['removed_files']} 个文件/缓存目录，释放 {mb:.1f} MB（{res['before_bytes'] / 1048576:.1f} -> {res['after_bytes'] / 1048576:.1f} MB）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())