"""下载净影所需的模型权重并做 SHA256 校验。

用法：
    python scripts/download_models.py            # 下载 LaMa（默认）
    python scripts/download_models.py --check    # 仅校验本地模型
"""

from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import sys
import urllib.request
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]

MODELS = {
    "lama": {
        "filename": "lama.pt",
        "size": 206134115,
        "sha256": "79ed9fa18680ca19a269eb88fc4f708fb6580197b2220a51d3e000eb0ffdf33b",
        "urls": [
            "https://hf-mirror.com/JosephCatrambone/big-lama-torchscript/resolve/main/lama.pt",
            "https://huggingface.co/JosephCatrambone/big-lama-torchscript/resolve/main/lama.pt",
        ],
        "note": "LaMa big-lama TorchScript（Apache-2.0，模型卡见源仓库）",
    },
}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def verify(path: Path, spec: dict) -> bool:
    if not path.exists() or path.stat().st_size != spec["size"]:
        return False
    return sha256_file(path) == spec["sha256"]


def download(url: str, dest: Path, expected_size: int) -> None:
    part = dest.with_suffix(dest.suffix + ".part")
    part.unlink(missing_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": "JingYing-model-downloader/1.0"})
    with urllib.request.urlopen(req, timeout=60) as resp, open(part, "wb") as f:
        total = int(resp.headers.get("Content-Length") or expected_size)
        done = 0
        last_pct = -1
        while True:
            chunk = resp.read(1024 * 1024)
            if not chunk:
                break
            f.write(chunk)
            done += len(chunk)
            pct = int(done * 100 / max(1, total))
            if pct >= last_pct + 5 or done == total:
                last_pct = pct
                print(f"\r下载中 {done / 1024**2:.1f}/{total / 1024**2:.1f} MB（{pct}%）", end="", flush=True)
    print()
    if part.stat().st_size != expected_size:
        part.unlink(missing_ok=True)
        raise RuntimeError(f"文件大小不符：{part.stat().st_size} != {expected_size}")
    os.replace(part, dest)


def main() -> int:
    parser = argparse.ArgumentParser(description="下载净影模型权重")
    parser.add_argument("--name", default="lama", choices=sorted(MODELS))
    parser.add_argument("--dir", default=os.environ.get("JINGYING_MODEL_DIR", str(PROJECT_ROOT / "models")))
    parser.add_argument("--check", action="store_true", help="只校验不下载")
    parser.add_argument("--force", action="store_true", help="即使已存在也重新下载")
    args = parser.parse_args()

    spec = MODELS[args.name]
    target_dir = Path(args.dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    dest = target_dir / spec["filename"]

    if not args.force and verify(dest, spec):
        print(f"已存在且校验通过：{dest}")
        return 0
    if args.check:
        print(f"校验失败或文件缺失：{dest}", file=sys.stderr)
        return 1

    errors: list[str] = []
    for url in spec["urls"]:
        try:
            print(f"下载 {spec['filename']}（{spec['size'] / 1024**2:.1f} MB）\n来源：{url}")
            download(url, dest, spec["size"])
            if verify(dest, spec):
                print(f"完成：{dest}\nSHA256：{spec['sha256']}")
                return 0
            errors.append(f"{url} -> SHA256 校验失败")
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{url} -> {exc}")
            print(f"\n该来源失败：{exc}")
    print("所有来源均失败：\n" + "\n".join(errors), file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())