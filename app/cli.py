"""净影命令行入口：用于批处理与无界面测试。

示例：
    python -m app.cli image in.jpg out.png --rect 900,40,300,80
    python -m app.cli video in.mp4 out.mp4 --rect 900,40,300,80 --crf 18
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from app.engines.image_ops import load_image, save_image, unique_output_path
from app.engines.lama import get_lama_engine, make_rect_mask
from app.engines.video_pipeline import VideoOptions, process_video
from app.runtime.ffmpeg import probe_video


def _parse_rect(value: str) -> tuple[float, float, float, float]:
    parts = [p.strip() for p in value.replace("，", ",").split(",")]
    if len(parts) != 4:
        raise argparse.ArgumentTypeError("矩形格式应为 x,y,w,h")
    try:
        x, y, w, h = (float(p) for p in parts)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("矩形坐标必须是数字") from exc
    if w <= 0 or h <= 0:
        raise argparse.ArgumentTypeError("矩形宽高必须大于 0")
    return x, y, w, h


def cmd_info(args: argparse.Namespace) -> int:
    info = probe_video(args.input)
    print(f"文件：{info.path}")
    print(f"分辨率：{info.resolution}，旋转：{info.rotation}°，帧率：{info.fps:.3f}，时长：{info.duration:.2f}s，帧数：{info.nb_frames}")
    print(f"视频编码：{info.video_codec}/{info.pix_fmt}，音频：{info.audio_codec or '无'}")
    return 0


def cmd_image(args: argparse.Namespace) -> int:
    rgb, alpha, _fmt = load_image(args.input)
    h, w = rgb.shape[:2]
    if args.mask:
        import cv2
        import numpy as np

        mask = cv2.imread(args.mask, cv2.IMREAD_GRAYSCALE)
        if mask is None:
            print(f"无法读取蒙版：{args.mask}", file=sys.stderr)
            return 2
        if mask.shape[:2] != (h, w):
            mask = cv2.resize(mask, (w, h), interpolation=cv2.INTER_NEAREST)
        mask = np.where(mask > 127, 255, 0).astype(np.uint8)
    else:
        mask = make_rect_mask(w, h, args.rect or [], dilate=args.dilate)
    if not mask.any():
        print("请至少框选一个水印区域（--rect x,y,w,h 或 --mask mask.png）", file=sys.stderr)
        return 2

    out_path = Path(args.output) if args.output else unique_output_path(Path(args.input).with_name(Path(args.input).stem + "_clean.png"))
    print(f"图片 {w}×{h}，正在加载模型并修复……")
    t0 = time.time()
    engine = get_lama_engine()
    result = engine.inpaint_array(rgb, mask, context=args.context, feather=args.feather)
    saved = save_image(out_path, result, alpha=alpha, quality=args.quality)
    print(f"完成：{saved}（{time.time() - t0:.2f}s，设备：{engine.device}）")
    return 0


def cmd_video(args: argparse.Namespace) -> int:
    info = probe_video(args.input)
    print(f"视频 {info.resolution} · {info.fps:.2f}fps · {info.duration:.2f}s · 音频={info.audio_codec or '无'}")
    out_path = Path(args.output) if args.output else unique_output_path(Path(args.input).with_name(Path(args.input).stem + "_clean.mp4"))
    options = VideoOptions(
        context=args.context,
        feather=args.feather,
        dilate=args.dilate,
        temporal_smooth=not args.no_temporal,
        crf=args.crf,
        preset=args.preset,
        max_side=args.max_side,
    )
    last = {"pct": -1}

    def on_progress(done: int, total: int) -> None:
        total_eff = total or info.nb_frames or 1
        pct = int(done * 100 / max(1, total_eff))
        if pct >= last["pct"] + 5 or done == total_eff:
            last["pct"] = pct
            print(f"进度 {done}/{total_eff}（{pct}%）", flush=True)

    print("正在加载模型并处理视频……")
    t0 = time.time()
    saved = process_video(
        args.input,
        out_path,
        args.rect or [],
        options=options,
        progress_cb=on_progress,
    )
    print(f"完成：{saved}（{time.time() - t0:.2f}s）")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="jingying", description="净影 · 去水印命令行工具")
    sub = p.add_subparsers(dest="command", required=True)

    pi = sub.add_parser("image", help="图片去水印")
    pi.add_argument("input")
    pi.add_argument("output", nargs="?")
    pi.add_argument("--rect", action="append", type=_parse_rect, metavar="x,y,w,h", help="可重复指定多个矩形")
    pi.add_argument("--mask", help="外部二值蒙版 PNG（白色为修复区域）")
    pi.add_argument("--dilate", type=int, default=4, help="矩形外扩像素（默认 4）")
    pi.add_argument("--feather", type=float, default=3.0, help="羽化半径（默认 3）")
    pi.add_argument("--context", type=int, default=96, help="ROI 上下文边距（默认 96）")
    pi.add_argument("--quality", type=int, default=95, help="JPG 质量（默认 95）")
    pi.set_defaults(func=cmd_image)

    pv = sub.add_parser("video", help="视频去水印")
    pv.add_argument("input")
    pv.add_argument("output", nargs="?")
    pv.add_argument("--rect", action="append", type=_parse_rect, metavar="x,y,w,h", required=True)
    pv.add_argument("--dilate", type=int, default=4)
    pv.add_argument("--feather", type=float, default=3.0)
    pv.add_argument("--context", type=int, default=96)
    pv.add_argument("--crf", type=int, default=18)
    pv.add_argument("--preset", default="medium", choices=["ultrafast", "fast", "medium", "slow"])
    pv.add_argument("--max-side", type=int, default=960)
    pv.add_argument("--no-temporal", action="store_true", help="关闭光流时序平滑")
    pv.set_defaults(func=cmd_video)

    pinfo = sub.add_parser("info", help="查看视频信息")
    pinfo.add_argument("input")
    pinfo.set_defaults(func=cmd_info)
    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except Exception as exc:  # noqa: BLE001 - CLI 需要把错误友好打印出来
        print(f"错误：{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())