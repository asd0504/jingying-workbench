"""下载净影所需的模型权重并做 SHA256 校验。

用法：
    python scripts/download_models.py                      # 下载 LaMa（默认）
    python scripts/download_models.py --name sd15-inpaint  # 下载 SD1.5 Inpainting FP16
    python scripts/download_models.py --check              # 仅校验本地模型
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

# SD1.5 Inpainting FP16（不含 safety_checker，节省约 608MB 与显存），来源 ModelScope 镜像
_SD15_REPO = "AI-ModelScope/stable-diffusion-inpainting"
_SD15_BASE_URLS = [
    "https://www.modelscope.cn/api/v1/models/{repo}/repo?Revision=master&FilePath={path}",
    "https://hf-mirror.com/stable-diffusion-v1-5/stable-diffusion-inpainting/resolve/main/{path}",
]
SD15_INPAINT_FILES = [
    ("model_index.json", 548, "636d700de8970a70f02b91d433ad949dc2ceb750f39ba0cf2cf39ef0b0b9d1e4"),
    ("scheduler/scheduler_config.json", 313, "8b457848b74deeeab2a967b75048dd2cb6f393cfc17751eca1b5ec655cff0183"),
    ("text_encoder/config.json", 617, "845df614cb9327ae7bbea027316246fae917827407da6df13572e41b5f93b4cc"),
    ("tokenizer/merges.txt", 524619, "9fd691f7c8039210e0fced15865466c65820d09b63988b0174bfe25de299051a"),
    ("tokenizer/special_tokens_map.json", 472, "c4864a9376a8401918425bed71fc14fc0e81f9b59ec45c1cf96cccb2df508eac"),
    ("tokenizer/tokenizer_config.json", 806, "00439066fcba73de57644cf41e4e3b9f2dbb09d7f3fc2005898ba52399045882"),
    ("tokenizer/vocab.json", 1059962, "e089ad92ba36837a0d31433e555c8f45fe601ab5c221d4f607ded32d9f7a4349"),
    ("vae/config.json", 552, "4cd0ce4803567837175fbb8412689fe77d069c1ef8171beb83979db309a8bad5"),
    ("vae/diffusion_pytorch_model.fp16.safetensors", 167335342, "4fbcf0ebe55a0984f5a5e00d8c4521d52359af7229bb4d81890039d2aa16dd7c"),
    ("text_encoder/model.fp16.safetensors", 246144864, "77795e2023adcf39bc29a884661950380bd093cf0750a966d473d1718dc9ef4e"),
    ("feature_extractor/preprocessor_config.json", 342, "2a1da83b5e1032aaeef397552ddb408dca0d8cd1dc58f61bf6abf38d6f33a0a2"),
    ("unet/config.json", 748, "669f6581087fac5b16c44e42c58b359a35eadf2af5691d7945480bd7ceac8e6d"),
    ("unet/diffusion_pytorch_model.fp16.safetensors", 1719154104, "24b788b4a777748377cc20364eea4ae113c8c42f4468c16bc8c02fdae5492af9"),
]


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


def download(
    url: str,
    dest: Path,
    expected_size: int,
    *,
    progress_cb=None,
    cancel_event=None,
) -> None:
    """下载单个文件到 dest；支持进度回调 progress_cb(done_bytes, total_bytes) 与取消。"""
    part = dest.with_suffix(dest.suffix + ".part")
    part.unlink(missing_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": "JingYing-model-downloader/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp, open(part, "wb") as f:
            total = int(resp.headers.get("Content-Length") or expected_size)
            done = 0
            last_pct = -1
            while True:
                if cancel_event is not None and cancel_event.is_set():
                    raise RuntimeError("下载已取消")
                chunk = resp.read(1024 * 1024)
                if not chunk:
                    break
                f.write(chunk)
                done += len(chunk)
                if progress_cb is not None:
                    progress_cb(done, total)
                pct = int(done * 100 / max(1, total))
                if progress_cb is None and (pct >= last_pct + 5 or done == total):
                    last_pct = pct
                    print(f"\r下载中 {done / 1024**2:.1f}/{total / 1024**2:.1f} MB（{pct}%）", end="", flush=True)
        if progress_cb is None:
            print()
        if cancel_event is not None and cancel_event.is_set():
            raise RuntimeError("下载已取消")
        if part.stat().st_size != expected_size:
            raise RuntimeError(f"文件大小不符：{part.stat().st_size} != {expected_size}")
        os.replace(part, dest)
    except BaseException:
        try:
            part.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _download_one(
    dest: Path,
    size: int,
    sha256: str,
    urls: list[str],
    *,
    force: bool,
    check_only: bool,
    progress_cb=None,
    cancel_event=None,
) -> bool:
    spec = {"size": size, "sha256": sha256}
    if not force and verify(dest, spec):
        print(f"已存在且校验通过：{dest}")
        if progress_cb is not None:
            progress_cb(size, size)
        return True
    if check_only:
        print(f"校验失败或文件缺失：{dest}", file=sys.stderr)
        return False
    dest.parent.mkdir(parents=True, exist_ok=True)
    errors: list[str] = []
    for url in urls:
        if cancel_event is not None and cancel_event.is_set():
            raise RuntimeError("下载已取消")
        try:
            print(f"下载 {dest.name}（{size / 1024**2:.1f} MB）\n来源：{url}", flush=True)
            download(url, dest, size, progress_cb=progress_cb, cancel_event=cancel_event)
            if cancel_event is not None and cancel_event.is_set():
                raise RuntimeError("下载已取消")
            if verify(dest, spec):
                print(f"完成：{dest}\nSHA256：{sha256}", flush=True)
                return True
            errors.append(f"{url} -> SHA256 校验失败")
        except Exception as exc:  # noqa: BLE001
            if cancel_event is not None and cancel_event.is_set():
                raise RuntimeError("下载已取消") from exc
            errors.append(f"{url} -> {exc}")
            print(f"\n该来源失败：{exc}", flush=True)
    print("所有来源均失败：\n" + "\n".join(errors), file=sys.stderr)
    return False


def sd15_urls(rel_path: str) -> list[str]:
    from urllib.parse import quote

    return [
        _SD15_BASE_URLS[0].format(repo=_SD15_REPO, path=quote(rel_path, safe="")),
        _SD15_BASE_URLS[1].format(path=rel_path),
    ]


def _download_sd15_inpaint(target_dir: Path, *, force: bool, check_only: bool, progress_cb=None, cancel_event=None) -> int:
    model_dir = target_dir / "sd15-inpaint"
    total_all = sum(s for _, s, _ in SD15_INPAINT_FILES)
    print(f"目标目录：{model_dir}\n总大小约 {total_all / 1024**3:.2f} GB")
    ok_all = True
    offset = 0
    for rel, size, sha in SD15_INPAINT_FILES:
        dest = model_dir / rel
        urls = sd15_urls(rel)
        if cancel_event is not None and cancel_event.is_set():
            raise RuntimeError("下载已取消")

        def on_progress(done_bytes: int, total_bytes: int, _offset=offset, _size=size, _rel=rel) -> None:
            if progress_cb is None:
                return
            frac = min(1.0, max(0.0, done_bytes / max(1, total_bytes)))
            progress_cb(int(_offset + frac * _size), total_all, _rel)

        try:
            ok = _download_one(
                dest, size, sha, urls, force=force, check_only=check_only,
                progress_cb=on_progress, cancel_event=cancel_event,
            )
        except RuntimeError:
            raise
        if not ok:
            ok_all = False
        offset += size
    return 0 if ok_all else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="下载净影模型权重")
    parser.add_argument("--name", default="lama", choices=["lama", "sd15-inpaint"])
    parser.add_argument("--dir", default=os.environ.get("JINGYING_MODEL_DIR", str(PROJECT_ROOT / "models")))
    parser.add_argument("--check", action="store_true", help="只校验不下载")
    parser.add_argument("--force", action="store_true", help="即使已存在也重新下载")
    args = parser.parse_args()

    target_dir = Path(args.dir)
    if args.name == "sd15-inpaint":
        return _download_sd15_inpaint(target_dir, force=args.force, check_only=args.check)

    spec = MODELS[args.name]
    target_dir.mkdir(parents=True, exist_ok=True)
    dest = target_dir / spec["filename"]
    return 0 if _download_one(dest, spec["size"], spec["sha256"], spec["urls"], force=args.force, check_only=args.check) else 1


if __name__ == "__main__":
    raise SystemExit(main())