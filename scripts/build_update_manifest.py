"""生成应用内更新清单：安装目录 file_manifest.json 与发布用 latest.json。

用法：
    python scripts/build_update_manifest.py --dist dist\\JingYing --version 0.7.0 ^
        --local-out dist\\JingYing\\file_manifest.json ^
        --remote-out dist\\release\\latest.json --notes "更新说明"

发布目录布局：
    <发布根>/latest.json
    <发布根>/files/<与 dist\\JingYing 相同的相对路径>
客户端配置 https://<发布根>/latest.json 即可检查并增量更新。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.runtime.updater import build_local_manifest, build_remote_manifest  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="生成净影更新清单（file_manifest.json / latest.json）")
    parser.add_argument("--dist", required=True, help="安装目录（如 dist\\JingYing）")
    parser.add_argument("--version", default="", help="版本号；缺省读取 app.__version__")
    parser.add_argument("--notes", default="", help="更新说明")
    parser.add_argument("--min-compatible", default="", help="最低兼容版本（可选）")
    parser.add_argument("--local-out", default="", help="本地清单输出路径，默认 <dist>/file_manifest.json")
    parser.add_argument("--remote-out", default="", help="发布清单 latest.json 输出路径（可选）")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args()

    dist = Path(args.dist)
    if not dist.is_dir():
        print(f"找不到安装目录：{dist}", file=sys.stderr)
        return 1
    version = args.version.strip()
    if not version:
        from app import __version__

        version = __version__

    def progress(done: int, total: int, rel: str) -> None:
        if not args.quiet and (done == total or done % 250 == 0):
            print(f"\r计算文件哈希 {done}/{total}  {rel[:60]:60s}", end="", flush=True)

    local_manifest = build_local_manifest(
        dist,
        version,
        notes=args.notes,
        min_compatible_version=args.min_compatible,
        progress_cb=progress,
    )
    if not args.quiet:
        print()
    local_out = Path(args.local_out) if args.local_out else dist / "file_manifest.json"
    local_out.parent.mkdir(parents=True, exist_ok=True)
    local_out.write_text(json.dumps(local_manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    total_bytes = sum(f["size"] for f in local_manifest["files"])
    print(f"本地清单：{local_out}（{len(local_manifest['files'])} 个文件，{total_bytes / 1024**3:.2f} GB）")

    if args.remote_out:
        remote_manifest = build_remote_manifest(
            local_manifest, notes=args.notes, min_compatible_version=args.min_compatible
        )
        remote_out = Path(args.remote_out)
        remote_out.parent.mkdir(parents=True, exist_ok=True)
        remote_out.write_text(json.dumps(remote_manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"发布清单：{remote_out}（文件 url 为相对 files/ 路径，随清单目录上传 files/ 即可）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())