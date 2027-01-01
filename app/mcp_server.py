"""净影 Studio 的 MCP Server（stdio + 行分隔 JSON-RPC 2.0）。

外部 AI 客户端（Claude Desktop / Cursor / Cherry Studio 等）通过配置启动：
    python -m app.mcp_server
即可调用本工作台的全部离线能力：去水印（图片/视频）、快速高清、格式转换、
分离音视频、文稿净化、API 对话；所有工具都直接写文件，不覆盖已有文件。

协议：每行一条 JSON-RPC 消息（stdout 仅输出协议消息，日志请写 stderr）。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

SERVER_NAME = "jingying-studio"
SERVER_VERSION = "0.15.0"
DEFAULT_PROTOCOL_VERSION = "2024-11-05"


def _tool(name: str, description: str, properties: dict, required: list[str] | None = None) -> dict:
    return {
        "name": name,
        "description": description,
        "inputSchema": {
            "type": "object",
            "properties": properties,
            "required": required or [],
            "additionalProperties": False,
        },
    }


TOOLS: list[dict] = [
    _tool(
        "watermark_image",
        "用 LaMa 模型去除图片中的水印/文字/物体；可传矩形区域 rects 或灰度蒙版 mask_path。",
        {
            "input_path": {"type": "string", "description": "输入图片绝对路径"},
            "output_path": {"type": "string", "description": "输出路径（可选，默认同目录 *_clean.png，不覆盖）"},
            "rects": {
                "type": "array",
                "description": "矩形区域列表，每项 [x, y, w, h]，像素坐标",
                "items": {"type": "array", "items": {"type": "number"}, "minItems": 4, "maxItems": 4},
            },
            "mask_path": {"type": "string", "description": "可选：灰度蒙版图片路径（白色为待修复区域）"},
            "dilate": {"type": "integer", "description": "蒙版外扩像素，默认 4", "default": 4},
            "context": {"type": "integer", "description": "修复上下文像素，默认 128", "default": 128},
            "feather": {"type": "number", "description": "羽化像素，默认 4", "default": 4},
            "quality": {"type": "integer", "description": "JPG 质量 1-100，默认 95", "default": 95},
        },
        ["input_path"],
    ),
    _tool(
        "watermark_video",
        "用 LaMa 逐帧去除视频水印并重编码为 MP4（较慢，适合短视频）。",
        {
            "input_path": {"type": "string", "description": "输入视频绝对路径"},
            "output_path": {"type": "string", "description": "输出 MP4 路径（可选）"},
            "rects": {
                "type": "array",
                "description": "矩形区域列表，每项 [x, y, w, h]，像素坐标",
                "items": {"type": "array", "items": {"type": "number"}, "minItems": 4, "maxItems": 4},
            },
            "dilate": {"type": "integer", "default": 4},
            "context": {"type": "integer", "default": 128},
            "feather": {"type": "number", "default": 4},
            "crf": {"type": "integer", "description": "H.264 CRF，越小越清晰，默认 18", "default": 18},
            "preset": {"type": "string", "description": "x264 预设，默认 medium", "default": "medium"},
        },
        ["input_path", "rects"],
    ),
    _tool(
        "quick_hd",
        "Lanczos 快速高清（不是 AI 超分）：图片/视频短边放大到指定值（默认 1080）或按倍率放大。",
        {
            "input_path": {"type": "string", "description": "输入图片或视频绝对路径"},
            "output_path": {"type": "string", "description": "输出路径（可选，自动不覆盖）"},
            "short_side": {"type": "integer", "description": "目标短边像素，默认 1080"},
            "scale": {"type": "number", "description": "放大倍率（与 short_side 二选一，优先 scale）"},
            "sharpen": {"type": "boolean", "default": True},
            "crf": {"type": "integer", "default": 18},
        },
        ["input_path"],
    ),
    _tool(
        "convert_media",
        "格式转换：图片 / 音频 / 视频 / 文稿（DOCX/TXT/MD/HTML/RTF 互转）。",
        {
            "input_path": {"type": "string", "description": "输入文件绝对路径"},
            "output_path": {"type": "string", "description": "输出路径（可选，默认 *_converted.<format>）"},
            "target_format": {
                "type": "string",
                "description": "目标扩展名，如 .png/.jpg/.webp/.mp3/.m4a/.wav/.mp4/.mov/.mkv/.webm/.avi/.m4v/.flv/.wmv/.mpg/.ts/.gif/.docx/.txt/.md/.html/.rtf",
            },
            "fast_copy": {"type": "boolean", "description": "音视频可无损换容器时直接复制流，默认 true", "default": True},
            "quality": {"type": "integer", "description": "图片质量 1-100，默认 95", "default": 95},
        },
        ["input_path", "target_format"],
    ),
    _tool(
        "split_av",
        "分离视频中的无声画面和音频轨道，输出两个文件。",
        {
            "input_path": {"type": "string", "description": "输入视频绝对路径"},
            "output_dir": {"type": "string", "description": "输出目录（可选，默认同目录）"},
            "export_video": {"type": "boolean", "default": True},
            "export_audio": {"type": "boolean", "default": True},
            "audio_format": {"type": "string", "description": "copy/mp3/m4a/wav/flac/opus/ogg，默认 copy", "default": "copy"},
            "audio_track": {"type": "integer", "description": "音轨序号，默认 0", "default": 0},
        },
        ["input_path"],
    ),
    _tool(
        "clean_document",
        "文稿净化（合并模块）：修正排版格式 + 去 AI 格式与页眉页脚/文本框水印，输出规范 DOCX 或 TXT。",
        {
            "input_path": {"type": "string", "description": "输入文稿绝对路径（.docx/.txt/.md）"},
            "output_path": {"type": "string", "description": "输出 .docx 或 .txt 路径（可选）"},
            "fix_format": {"type": "boolean", "description": "修正中文标点/空格/缩进排版，默认 true", "default": True},
            "remove_ai": {"type": "boolean", "description": "去 AI 声明/标签/页眉水印等，默认 true", "default": True},
        },
        ["input_path"],
    ),
    _tool(
        "api_chat",
        "使用已保存的 OpenAI 兼容 API 配置发送一段对话，返回模型回复（Key 不会出现在结果中）。",
        {
            "prompt": {"type": "string", "description": "用户输入"},
            "system": {"type": "string", "description": "可选系统提示词"},
            "model": {"type": "string", "description": "可选，覆盖已保存的模型名"},
            "temperature": {"type": "number", "default": 0.3},
            "max_tokens": {"type": "integer", "default": 512},
        },
        ["prompt"],
    ),
    _tool(
        "list_capabilities",
        "列出净影工作台支持的模块、格式与服务器信息。",
        {},
        [],
    ),
]


def _rects(value) -> list[tuple[float, float, float, float]]:
    out: list[tuple[float, float, float, float]] = []
    for item in value or []:
        if not isinstance(item, (list, tuple)) or len(item) != 4:
            raise ValueError("rects 每项必须是 [x, y, w, h] 四个数字")
        x, y, w, h = (float(v) for v in item)
        if w <= 0 or h <= 0:
            raise ValueError("rects 的 w、h 必须大于 0")
        out.append((x, y, w, h))
    return out


def _unique(p: Path) -> Path:
    from app.engines.common import unique_path

    return unique_path(p)


def _run_tool(name: str, args: dict) -> dict:
    args = args or {}
    if name == "list_capabilities":
        from app.engines.convert import target_formats_for_kind
        from app.engines.doc_convert import DOCUMENT_INPUT_SUFFIXES, DOCUMENT_OUTPUT_SUFFIXES
        from app.engines.doc_clean import SUPPORTED_DOC_SUFFIXES
        from app.ui.theme_tokens import THEME_NAMES

        data = {
            "server": SERVER_NAME,
            "version": SERVER_VERSION,
            "modules": ["去水印", "快速高清", "格式转换", "分离音视频", "AI 换装", "文稿净化", "API 与 MCP"],
            "formats": {k: [e for e, _ in target_formats_for_kind(k)] for k in ("image", "audio", "video", "document")},
            "doc_clean_input": sorted(SUPPORTED_DOC_SUFFIXES),
            "doc_convert_input": sorted(DOCUMENT_INPUT_SUFFIXES),
            "doc_convert_output": sorted(DOCUMENT_OUTPUT_SUFFIXES),
            "themes": THEME_NAMES,
        }
        return {"ok": True, "result": data}

    if name == "watermark_image":
        import cv2
        import numpy as np
        from app.engines.image_ops import load_image, save_image
        from app.engines.lama import get_lama_engine, make_rect_mask

        src = Path(str(args["input_path"]))
        if not src.exists():
            raise ValueError(f"输入图片不存在：{src}")
        rgb, alpha, _fmt = load_image(src)
        h, w = rgb.shape[:2]
        mask_path = args.get("mask_path")
        if mask_path:
            mask = cv2.imread(str(mask_path), cv2.IMREAD_GRAYSCALE)
            if mask is None:
                raise ValueError(f"无法读取蒙版：{mask_path}")
            if mask.shape[:2] != (h, w):
                mask = cv2.resize(mask, (w, h), interpolation=cv2.INTER_NEAREST)
            mask = np.where(mask > 127, 255, 0).astype(np.uint8)
        else:
            rects = _rects(args.get("rects"))
            if not rects:
                raise ValueError("请提供 rects（[x,y,w,h] 列表）或 mask_path")
            mask = make_rect_mask(w, h, rects, dilate=int(args.get("dilate", 4)))
        if not mask.any():
            raise ValueError("蒙版为空，请检查矩形区域或蒙版图片")
        out = Path(args["output_path"]) if args.get("output_path") else _unique(src.with_name(src.stem + "_clean.png"))
        engine = get_lama_engine()
        result = engine.inpaint_array(rgb, mask, context=int(args.get("context", 128)), feather=float(args.get("feather", 4)))
        saved = save_image(out, result, alpha=alpha, quality=int(args.get("quality", 95)))
        return {"ok": True, "output_path": str(saved), "size": [w, h], "device": engine.device}

    if name == "watermark_video":
        from app.engines.video_pipeline import VideoOptions, process_video

        src = Path(str(args["input_path"]))
        if not src.exists():
            raise ValueError(f"输入视频不存在：{src}")
        rects = _rects(args.get("rects"))
        if not rects:
            raise ValueError("rects 不能为空")
        out = Path(args["output_path"]) if args.get("output_path") else _unique(src.with_name(src.stem + "_clean.mp4"))
        options = VideoOptions(
            context=int(args.get("context", 128)),
            feather=float(args.get("feather", 4)),
            dilate=int(args.get("dilate", 4)),
            crf=int(args.get("crf", 18)),
            preset=str(args.get("preset", "medium")),
        )
        saved = process_video(src, out, rects, options=options)
        return {"ok": True, "output_path": str(saved)}

    if name == "quick_hd":
        from app.engines.common import unique_path
        from app.engines.convert import media_kind
        from app.engines.quick_hd import quick_hd

        src = Path(str(args["input_path"]))
        if not src.exists():
            raise ValueError(f"输入文件不存在：{src}")
        kind = media_kind(src)
        if kind not in ("image", "video"):
            raise ValueError("快速高清仅支持图片或视频")
        if args.get("output_path"):
            out = Path(args["output_path"])
        else:
            ext = src.suffix.lower() if kind == "image" and src.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff") else (".mp4" if kind == "video" else ".png")
            out = unique_path(src.with_name(src.stem + "_hd" + ext))
        saved = quick_hd(
            src,
            out,
            short_side=args.get("short_side"),
            scale=args.get("scale"),
            sharpen=bool(args.get("sharpen", True)),
            crf=int(args.get("crf", 18)),
        )
        return {"ok": True, "output_path": str(saved), "kind": kind}

    if name == "convert_media":
        from app.engines.convert import convert_file, target_kind
        from app.engines.common import unique_path

        src = Path(str(args["input_path"]))
        if not src.exists():
            raise ValueError(f"输入文件不存在：{src}")
        fmt = str(args.get("target_format") or "").strip().lower()
        if not fmt:
            raise ValueError("target_format 不能为空，例如 .mp4 / .png / .docx")
        if not fmt.startswith("."):
            fmt = "." + fmt
        if target_kind(fmt) == "unknown":
            raise ValueError(f"不支持的目标格式：{fmt}")
        out = Path(args["output_path"]) if args.get("output_path") else unique_path(src.with_name(src.stem + "_converted" + fmt))
        saved = convert_file(src, out, fast_copy=bool(args.get("fast_copy", True)), quality=int(args.get("quality", 95)))
        return {"ok": True, "output_path": str(saved)}

    if name == "split_av":
        from app.engines.av_split import split_av

        src = Path(str(args["input_path"]))
        if not src.exists():
            raise ValueError(f"输入视频不存在：{src}")
        res = split_av(
            src,
            export_video=bool(args.get("export_video", True)),
            export_audio=bool(args.get("export_audio", True)),
            audio_format=str(args.get("audio_format", "copy")),
            audio_track=int(args.get("audio_track", 0)),
            output_dir=args.get("output_dir"),
        )
        return {"ok": True, "outputs": res}

    if name == "clean_document":
        from app.engines.doc_clean import clean_document_file

        src = Path(str(args["input_path"]))
        if not src.exists():
            raise ValueError(f"输入文稿不存在：{src}")
        out = Path(args["output_path"]) if args.get("output_path") else _unique(src.with_name(src.stem + "_clean.docx"))
        res = clean_document_file(
            src,
            out,
            fix_format=bool(args.get("fix_format", True)),
            remove_ai=bool(args.get("remove_ai", True)),
        )
        return {
            "ok": True,
            "output_path": res.output_path,
            "format": res.output_format,
            "notes": list(res.clean.notes or []),
            "chars": len(res.clean.text or ""),
        }

    if name == "api_chat":
        from app.engines.api_settings import chat_completion, get_api_key, load_api_config

        cfg = load_api_config()
        reply = chat_completion(
            str(args.get("base_url") or cfg["base_url"]),
            get_api_key(),
            str(args.get("model") or cfg["model"]),
            str(args["prompt"]),
            system=args.get("system"),
            temperature=float(args.get("temperature", 0.3)),
            max_tokens=int(args.get("max_tokens", 512)),
        )
        return {"ok": True, "reply": reply}

    raise ValueError(f"未知工具：{name}")


def _text_result(text: str, is_error: bool = False) -> dict:
    return {"content": [{"type": "text", "text": text}], "isError": bool(is_error)}


def handle_message(msg: dict) -> dict | None:
    """处理单条 JSON-RPC 消息；通知类消息返回 None。"""
    method = msg.get("method")
    msg_id = msg.get("id")
    is_notification = "id" not in msg or msg_id is None

    def ok(result: dict) -> dict:
        return {"jsonrpc": "2.0", "id": msg_id, "result": result}

    def err(code: int, message: str) -> dict:
        return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}}

    if is_notification:
        return None
    if not isinstance(method, str):
        return err(-32600, "Invalid Request")
    try:
        if method == "initialize":
            params = msg.get("params") or {}
            proto = params.get("protocolVersion") or DEFAULT_PROTOCOL_VERSION
            return ok(
                {
                    "protocolVersion": proto,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
                }
            )
        if method == "ping":
            return ok({})
        if method == "tools/list":
            return ok({"tools": TOOLS})
        if method == "tools/call":
            params = msg.get("params") or {}
            name = params.get("name")
            arguments = params.get("arguments") or {}
            tool_names = {t["name"] for t in TOOLS}
            if name not in tool_names:
                return ok(_text_result(f"未知工具：{name}", True))
            try:
                data = _run_tool(str(name), arguments)
                return ok(_text_result(json.dumps(data, ensure_ascii=False), False))
            except Exception as exc:  # 工具失败通过 isError 返回，不让服务崩溃
                return ok(_text_result(f"{type(exc).__name__}: {exc}", True))
        if method == "resources/list":
            return ok({"resources": []})
        if method == "prompts/list":
            return ok({"prompts": []})
        return err(-32601, f"Method not found: {method}")
    except Exception as exc:  # pragma: no cover
        return err(-32603, f"Internal error: {exc}")


def main() -> int:
    # 重要：stdout 只写协议 JSON，避免第三方库打印污染
    for stream in (sys.stdout, sys.stdin):
        try:
            stream.reconfigure(encoding="utf-8")
        except Exception:
            pass
    for raw in sys.stdin:
        line = raw.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}) + "\n")
            sys.stdout.flush()
            continue
        if isinstance(msg, list):
            # 兼容 JSON-RPC 批量消息
            replies = [r for m in msg if isinstance(m, dict) and (r := handle_message(m)) is not None]
            if replies:
                sys.stdout.write(json.dumps(replies, ensure_ascii=False) + "\n")
                sys.stdout.flush()
            continue
        if not isinstance(msg, dict):
            continue
        reply = handle_message(msg)
        if reply is not None:
            sys.stdout.write(json.dumps(reply, ensure_ascii=False) + "\n")
            sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
