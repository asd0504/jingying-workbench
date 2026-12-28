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


def _progress_printer(prefix: str = "进度"):
    last = {"pct": -1}

    def cb(pct: int, msg: str = "") -> None:
        if msg:
            if pct <= 0 or pct >= last["pct"] + 5:
                print(msg, flush=True)
        if pct >= last["pct"] + 10 or pct >= 100:
            last["pct"] = pct
            print(f"{prefix} {pct}%", flush=True)

    return cb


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


def cmd_convert(args: argparse.Namespace) -> int:
    from app.engines.convert import convert_file

    out = args.output or str(unique_output_path(Path(args.input).with_name(Path(args.input).stem + "_converted" + (args.format or ".mp4"))))
    saved = convert_file(
        args.input,
        out,
        fast_copy=not args.no_fast,
        quality=args.quality,
        progress_cb=_progress_printer("转换进度"),
    )
    print(f"完成：{saved}")
    return 0


def cmd_hd(args: argparse.Namespace) -> int:
    from app.engines.quick_hd import quick_hd

    src = Path(args.input)
    ext = ".mp4" if src.suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff", ".avif") else src.suffix
    out = args.output or str(unique_output_path(src.with_name(src.stem + "_fast_hd" + ext)))
    kwargs = {"sharpen": not args.no_sharpen, "crf": args.crf}
    if args.scale is not None:
        kwargs["scale"] = args.scale
    else:
        kwargs["short_side"] = args.short_side
    saved = quick_hd(args.input, out, progress_cb=_progress_printer("高清进度"), **kwargs)
    print(f"完成：{saved}")
    return 0


def cmd_split(args: argparse.Namespace) -> int:
    from app.engines.av_split import split_av

    if args.no_video and args.no_audio:
        print("不能同时跳过视频和音频", file=sys.stderr)
        return 2
    result = split_av(
        args.input,
        export_video=not args.no_video,
        export_audio=not args.no_audio,
        audio_format=args.audio_format,
        audio_track=args.audio_track,
        output_dir=args.out_dir,
        progress_cb=_progress_printer("分离进度"),
    )
    for key, path in result.items():
        print(f"{'视频' if key == 'video' else '音频'}：{path}")
    return 0


def cmd_doc(args: argparse.Namespace) -> int:
    from app.engines.doc_clean import clean_document_file

    if args.no_fix and args.no_ai:
        print("请至少启用格式修正或去 AI 格式（不能同时 --no-fix --no-ai）", file=sys.stderr)
        return 2
    src = Path(args.input)
    out = args.output
    if not out:
        suffix = ".docx" if src.suffix.lower() == ".docx" else ".txt"
        out = str(unique_output_path(src.with_name(src.stem + "_净化" + suffix)))
    result = clean_document_file(
        src,
        out,
        fix_format=not args.no_fix,
        remove_ai=not args.no_ai,
    )
    print(f"完成：{result.output_path}")
    summary = result.clean.summary_lines()
    if summary:
        print("已处理：" + "；".join(summary))
    for note in result.clean.notes:
        print(f"提示：{note}")
    return 0


def cmd_api(args: argparse.Namespace) -> int:
    import json

    from app.engines import api_settings as s

    action = args.api_action
    if action == "mcp-config":
        print(json.dumps(s.mcp_server_config(), ensure_ascii=False, indent=2))
        return 0
    cfg = s.load_api_config()
    if action == "save":
        if args.base_url:
            cfg["base_url"] = args.base_url
        if args.model:
            cfg["model"] = args.model
        if args.base_url or args.model:
            s.save_api_config(cfg)
        if args.key:
            if not s.save_api_key(args.key):
                print("错误：无法写入系统凭据管理器（keyring），可改用环境变量 JINGYING_API_KEY", file=sys.stderr)
                return 1
        print(f"已保存：Base URL={cfg['base_url']} · 模型={cfg['model']} · Key={s.mask_api_key(s.get_api_key())}")
        return 0
    if action == "status":
        print(f"Base URL：{cfg['base_url']}")
        print(f"模型：{cfg['model']}")
        print(f"API Key：{s.mask_api_key(s.get_api_key())}")
        return 0
    if action == "test":
        key = s.get_api_key()
        if not key:
            print("尚未设置 API Key，请先执行：python -m app.cli api save --key <KEY>", file=sys.stderr)
            return 2
        res = s.test_connection(cfg["base_url"], key, cfg["model"])
        print(f"连接成功 · 回复：{res['reply'] or '（空）'} · 延迟 {res['latency_ms']} ms")
        return 0
    if action == "chat":
        prompt = " ".join(args.prompt or []).strip()
        if not prompt:
            print("请提供对话内容，例如：python -m app.cli api chat \"你好\"", file=sys.stderr)
            return 2
        key = s.get_api_key()
        if not key:
            print("尚未设置 API Key，请先执行：python -m app.cli api save --key <KEY>", file=sys.stderr)
            return 2
        print(s.chat_completion(cfg["base_url"], key, cfg["model"], prompt, max_tokens=512))
        return 0
    print("未知操作", file=sys.stderr)
    return 2


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="jingying", description="净影 · 桌面工作台命令行工具")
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

    pc = sub.add_parser("convert", help="格式转换（图片 / 音频 / 视频 / 文稿）")
    pc.add_argument("input")
    pc.add_argument("output", nargs="?")
    pc.add_argument("--format", help="未指定 output 时的目标扩展名，如 .mp4/.mkv/.flv/.wmv/.mpg/.ts/.png/.mp3/.docx/.html/.rtf")
    pc.add_argument("--no-fast", action="store_true", help="音视频强制重新编码，不做流复制")
    pc.add_argument("--quality", type=int, default=92, help="图片转换质量（默认 92）")
    pc.set_defaults(func=cmd_convert)

    ph = sub.add_parser("hd", help="快速高清（Lanczos 重采样放大，非 AI 超分）")
    ph.add_argument("input")
    ph.add_argument("output", nargs="?")
    ph.add_argument("--short-side", type=int, default=1080, help="目标短边（默认 1080，即 720p→1080p）")
    ph.add_argument("--scale", type=float, default=None, help="按倍率放大（优先于 --short-side）")
    ph.add_argument("--crf", type=int, default=18)
    ph.add_argument("--no-sharpen", action="store_true")
    ph.set_defaults(func=cmd_hd)

    ps = sub.add_parser("split", help="分离音视频")
    ps.add_argument("input")
    ps.add_argument("--out-dir", default=None)
    ps.add_argument("--audio-format", default="copy", choices=["copy", "mp3", "m4a", "wav", "flac", "opus", "ogg"])
    ps.add_argument("--audio-track", type=int, default=0, help="音轨序号，从 0 开始")
    ps.add_argument("--no-video", action="store_true")
    ps.add_argument("--no-audio", action="store_true")
    ps.set_defaults(func=cmd_split)

    pd = sub.add_parser("doc", help="文稿净化（格式修正 + 去 AI 格式和水印）")
    pd.add_argument("input")
    pd.add_argument("output", nargs="?")
    pd.add_argument("--no-fix", action="store_true", help="关闭格式修正")
    pd.add_argument("--no-ai", action="store_true", help="关闭去 AI 格式与水印")
    pd.set_defaults(func=cmd_doc)

    pa = sub.add_parser("api", help="在线 API 配置与连通性测试、输出 MCP 配置")
    pa.add_argument("api_action", choices=["status", "save", "test", "chat", "mcp-config"])
    pa.add_argument("prompt", nargs="*", help="chat 的对话内容")
    pa.add_argument("--base-url", default=None)
    pa.add_argument("--model", default=None)
    pa.add_argument("--key", default=None, help="API Key（保存到系统凭据管理器）")
    pa.set_defaults(func=cmd_api)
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