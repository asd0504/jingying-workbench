"""文生图引擎：离线 SD1.5 基础模型（+ 可选 LCM-LoRA 加速）与在线 Seedream / OpenAI 兼容图片接口。"""

from __future__ import annotations

import base64
import gc
import os
import threading
import time
from pathlib import Path

import httpx

from app.engines import content_safety
from app.engines.common import CancelledError

LOCAL_IMAGE_MODEL_KEY = "sd15-base"
LCM_LORA_KEY = "lcm-lora-sdv1-5"

OFFLINE_IMAGE_SIZES: dict[str, tuple[int, int]] = {
    "1:1（512×512）": (512, 512),
    "3:4（512×768）": (512, 768),
    "4:3（768×512）": (768, 512),
    "16:9（768×432）": (768, 432),
    "9:16（432×768）": (432, 768),
}
ONLINE_IMAGE_SIZES: dict[str, str] = {
    "1:1（1024×1024）": "1024x1024",
    "16:9（1280×720）": "1280x720",
    "9:16（720×1280）": "720x1280",
    "4:3（1152×864）": "1152x864",
    "3:4（864×1152）": "864x1152",
}
DEFAULT_OFFLINE_STEPS = 20
DEFAULT_LCM_STEPS = 6
DEFAULT_OFFLINE_CFG = 7.0
DEFAULT_LCM_CFG = 1.5

_PIPELINE_FACTORY = None  # 测试可注入：factory(model_dir, lcm_dir, dtype, use_lcm) -> pipeline


def _emit(progress_cb, pct: int, msg: str) -> None:
    if progress_cb is not None:
        progress_cb(max(0, min(100, int(pct))), msg)


def check_cancel(cancel_event) -> None:
    if cancel_event is not None and cancel_event.is_set():
        raise CancelledError("已取消")


def image_output_dir(base: str | os.PathLike[str] | None = None) -> Path:
    if base:
        out = Path(base)
    else:
        from app.runtime import paths as runtime_paths

        out = Path(runtime_paths.outputs_dir()) / "text2img"
    out.mkdir(parents=True, exist_ok=True)
    return out


def slugify_prompt(prompt: str, limit: int = 16) -> str:
    import re

    s = re.sub(r"[\\/:*?\"<>|\r\n\t]+", " ", prompt or "").strip()
    s = re.sub(r"\s+", "_", s)
    return (s[:limit].strip("_") or "image")


def unique_image_path(out_dir: Path, prompt: str, index: int = 1) -> Path:
    stamp = time.strftime("%Y%m%d_%H%M%S")
    base = slugify_prompt(prompt)
    suffix = "" if index <= 1 else f"_{index}"
    path = out_dir / f"{base}_{stamp}{suffix}.png"
    n = 2
    while path.exists():
        path = out_dir / f"{base}_{stamp}{suffix}_{n}.png"
        n += 1
    return path


def lcm_available() -> bool:
    try:
        from app.engines.model_manager import is_ready

        return is_ready(LCM_LORA_KEY)
    except Exception:  # noqa: BLE001
        return False


def local_model_ready() -> bool:
    try:
        from app.engines.model_manager import is_ready

        return is_ready(LOCAL_IMAGE_MODEL_KEY)
    except Exception:  # noqa: BLE001
        return False


def _build_sd_pipeline(model_dir: Path, lcm_dir: Path | None, dtype, use_lcm: bool):
    from diffusers import StableDiffusionPipeline

    if _PIPELINE_FACTORY is not None:
        return _PIPELINE_FACTORY(str(model_dir), str(lcm_dir) if lcm_dir else "", dtype, bool(use_lcm))
    sc_dir = model_dir / "safety_checker"
    fe_dir = model_dir / "feature_extractor"
    if not (sc_dir / "config.json").exists() or not (sc_dir / "model.fp16.safetensors").exists():
        raise ValueError(
            "模型本体内容审查文件（safety_checker）缺失，无法保证生成内容安全；"
            "请在文生图模型弹窗中重新下载 SD1.5 基础模型。"
        )
    from diffusers import StableDiffusionSafetyChecker
    from transformers import CLIPImageProcessor

    safety_checker = StableDiffusionSafetyChecker.from_pretrained(
        str(sc_dir), variant="fp16", torch_dtype=dtype, local_files_only=True
    )
    feature_extractor = CLIPImageProcessor.from_pretrained(str(fe_dir), local_files_only=True)
    pipe = StableDiffusionPipeline.from_pretrained(
        str(model_dir),
        torch_dtype=dtype,
        variant="fp16",
        local_files_only=True,
        safety_checker=safety_checker,
        feature_extractor=feature_extractor,
        requires_safety_checker=True,
    )
    if use_lcm:
        if lcm_dir is None or not lcm_dir.exists():
            raise ValueError("LCM-LoRA 加速包尚未下载，请先下载或关闭 LCM 加速开关。")
        from diffusers.schedulers import LCMScheduler

        pipe.load_lora_weights(str(lcm_dir), weight_name="pytorch_lora_weights.safetensors")
        try:
            pipe.fuse_lora()
        except Exception:  # noqa: BLE001
            pass
        pipe.scheduler = LCMScheduler.from_config(pipe.scheduler.config)
    pipe.enable_vae_slicing()
    import torch

    if torch.cuda.is_available():
        vram_gb = torch.cuda.get_device_properties(0).total_memory / (1024**3)
        if vram_gb < 7.5:
            pipe.enable_model_cpu_offload()
        else:
            pipe.to("cuda")
    else:
        pipe.to("cpu")
    return pipe


def unload_local_image() -> None:
    gc.collect()
    try:
        import torch

        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except Exception:  # noqa: BLE001
        pass


def generate_local_images(
    prompt: str,
    *,
    negative_prompt: str = "",
    ratio: str = "1:1（512×512）",
    count: int = 1,
    steps: int | None = None,
    guidance: float | None = None,
    seed: int | None = None,
    use_lcm: bool = True,
    output_dir: str | os.PathLike[str] | None = None,
    progress_cb=None,
    cancel_event=None,
) -> dict:
    """离线 SD1.5 文生图。返回 {paths, seed, width, height, steps, guidance, lcm, seconds, mode}。"""
    prompt = (prompt or "").strip()
    if not prompt:
        raise ValueError("请先输入画面描述（提示词）。")
    prompt_review = content_safety.ensure_prompt_allowed(prompt)
    count = max(1, min(4, int(count)))
    from app.engines.model_manager import is_ready, model_path

    if _PIPELINE_FACTORY is None and not is_ready(LOCAL_IMAGE_MODEL_KEY):
        raise ValueError("SD1.5 文生图基础模型尚未下载，请先在弹窗中下载并校验。")
    lcm_dir = model_path(LCM_LORA_KEY) if lcm_available() else None
    use_lcm = bool(use_lcm and lcm_dir is not None and lcm_dir.exists())
    if steps is None:
        steps = DEFAULT_LCM_STEPS if use_lcm else DEFAULT_OFFLINE_STEPS
    if guidance is None:
        guidance = DEFAULT_LCM_CFG if use_lcm else DEFAULT_OFFLINE_CFG
    width, height = OFFLINE_IMAGE_SIZES.get(ratio, (512, 512))
    steps = max(1, min(60, int(steps)))
    out_dir = image_output_dir(output_dir)
    t0 = time.perf_counter()
    _emit(progress_cb, 2, "正在加载 SD1.5 文生图模型…")
    check_cancel(cancel_event)

    try:
        import torch

        dtype = torch.float16 if torch.cuda.is_available() else torch.float32
    except Exception:  # noqa: BLE001
        torch = None  # type: ignore[assignment]
        dtype = None

    pipe = None
    created: list[Path] = []
    try:
        pipe = _build_sd_pipeline(model_path(LOCAL_IMAGE_MODEL_KEY), lcm_dir, dtype, use_lcm)
        _emit(progress_cb, 12, "模型已加载，正在生成图片…")
        results: list[str] = []
        base_seed = int(seed) if seed is not None and int(seed) >= 0 else (
            int(torch.randint(0, 2**31 - 1, (1,)).item()) if torch is not None else int(time.time()) % (2**31)
        )
        for idx in range(count):
            check_cancel(cancel_event)
            img_seed = base_seed + idx
            generator = None
            if torch is not None:
                try:
                    generator = torch.Generator(device="cpu").manual_seed(img_seed)
                except Exception:  # noqa: BLE001
                    generator = None
            state = {"step": 0}

            def on_step_end(pipe_obj, step, timestep, callback_kwargs):
                state["step"] = int(step) + 1
                if cancel_event is not None and cancel_event.is_set():
                    try:
                        pipe_obj._interrupt = True  # noqa: SLF001
                    except Exception:  # noqa: BLE001
                        pass
                frac = (idx + state["step"] / max(1, steps)) / count
                pct = 15 + int(75 * frac)
                _emit(progress_cb, pct, f"正在生成第 {idx + 1}/{count} 张 · 采样 {state['step']}/{steps} 步…")
                return callback_kwargs

            kwargs = dict(
                prompt=prompt,
                negative_prompt=negative_prompt or "",
                width=width,
                height=height,
                num_inference_steps=steps,
                guidance_scale=float(guidance),
            )
            if generator is not None:
                kwargs["generator"] = generator
            try:
                result = pipe(callback_on_step_end=on_step_end, **kwargs)
            except TypeError as exc:
                if "callback_on_step_end" not in str(exc):
                    raise
                result = pipe(**kwargs)
            check_cancel(cancel_event)
            images = list(getattr(result, "images", []) or [])
            if not images:
                raise RuntimeError("SD1.5 没有返回图片。")
            nsfw_flags = getattr(result, "nsfw_content_detected", None)
            if nsfw_flags is not None and any(bool(f) for f in nsfw_flags):
                _emit(progress_cb, 100, "生成结果未通过 SD1.5 安全审查，已拦截。")
                raise content_safety.ContentBlockedError(
                    f"第 {idx + 1} 张生成结果未通过模型本体内容审查（SD1.5 safety_checker），已拦截且未保存。"
                )
            out_path = unique_image_path(out_dir, prompt, idx + 1)
            images[0].save(out_path, format="PNG")
            created.append(out_path)
            results.append(str(out_path))
        elapsed = round(time.perf_counter() - t0, 1)
        _emit(progress_cb, 100, f"文生图完成 · {elapsed:.1f}s · {len(results)} 张")
        return {
            "paths": results,
            "seed": base_seed,
            "width": width,
            "height": height,
            "steps": steps,
            "guidance": float(guidance),
            "lcm": use_lcm,
            "seconds": elapsed,
            "mode": "offline",
            "content_review": "prompt_rule+sd15_safety_checker" if _PIPELINE_FACTORY is None else str(prompt_review.get("mode", "rule")),
        }
    except CancelledError:
        for p in created:
            try:
                p.unlink(missing_ok=True)
            except Exception:  # noqa: BLE001
                pass
        raise
    finally:
        try:
            if pipe is not None:
                del pipe
        except Exception:  # noqa: BLE001
            pass
        pipe = None
        unload_local_image()


# ---------------- 在线文生图（Seedream / OpenAI 兼容 /images/generations） ----------------

def _headers(api_key: str) -> dict:
    return {"Authorization": f"Bearer {api_key.strip()}", "Content-Type": "application/json"}


def online_image_ready(config: dict | None = None, api_key: str | None = None) -> tuple[bool, str]:
    from app.engines import api_settings

    cfg = config or api_settings.load_service_config("image")
    preset = api_settings.get_provider("image", cfg.get("provider", "volcengine_ark"))
    if preset.get("reserved"):
        return False, f"「{preset['name']}」为预留 Provider，首版仅火山方舟 Seedream 与 OpenAI 兼容接口已接通。"
    key = api_key if api_key is not None else api_settings.get_service_api_key("image")
    if not (key or "").strip():
        return False, "尚未配置文生图服务 API Key，请到「API 与 MCP」页填写。"
    if not (cfg.get("model") or "").strip():
        return False, "尚未配置文生图模型 ID，请到「API 与 MCP」页填写。"
    if not (cfg.get("base_url") or preset.get("base_url") or "").strip():
        return False, "尚未配置文生图服务 Base URL。"
    return True, "在线文生图服务已配置。"


def online_image_payload(
    prompt: str,
    *,
    model: str,
    size: str = "1024x1024",
    count: int = 1,
    adapter: str = "ark_image",
    seed: int | None = None,
) -> dict:
    payload: dict = {"model": model, "prompt": prompt.strip(), "size": size}
    if count > 1 and adapter != "ark_image":
        payload["n"] = int(count)
    if adapter == "ark_image":
        payload["response_format"] = "url"
        payload["watermark"] = False
        if seed is not None and int(seed) >= 0:
            payload["seed"] = int(seed)
    return payload


def _save_image_bytes(data: bytes, path_png: Path) -> Path:
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        path_png.write_bytes(data)
        return path_png
    if data[:2] == b"\xff\xd8":
        jpg = path_png.with_suffix(".jpg")
        jpg.write_bytes(data)
        return jpg
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        webp = path_png.with_suffix(".webp")
        webp.write_bytes(data)
        return webp
    path_png.write_bytes(data)
    return path_png


def _extract_image_items(data: dict) -> list[dict]:
    items = data.get("data")
    if isinstance(items, list):
        return [it for it in items if isinstance(it, dict)]
    if isinstance(data.get("images"), list):
        return [it for it in data["images"] if isinstance(it, dict)]
    return []


def generate_online_images(
    prompt: str,
    *,
    negative_prompt: str = "",
    size: str = "1024x1024",
    count: int = 1,
    seed: int | None = None,
    output_dir: str | os.PathLike[str] | None = None,
    progress_cb=None,
    cancel_event=None,
    config: dict | None = None,
    api_key: str | None = None,
    timeout: float = 180.0,
) -> dict:
    """在线文生图：请求 /images/generations，支持 url 或 b64_json 响应并保存到 outputs/text2img/。"""
    from app.engines import api_settings

    prompt = (prompt or "").strip()
    if not prompt:
        raise ValueError("请先输入画面描述（提示词）。")
    prompt_review = content_safety.ensure_prompt_allowed(prompt)
    count = max(1, min(4, int(count)))
    cfg = config or api_settings.load_service_config("image")
    preset = api_settings.get_provider("image", cfg.get("provider", "volcengine_ark"))
    if preset.get("reserved"):
        raise ValueError(f"「{preset['name']}」为预留 Provider：当前版本仅支持火山方舟 Seedream 与 OpenAI 兼容图片接口。")
    adapter = str(preset.get("adapter") or "")
    if adapter not in ("ark_image", "openai_image"):
        raise ValueError(f"Provider「{preset['name']}」适配器尚未实现。")
    key = (api_key if api_key is not None else api_settings.get_service_api_key("image") or "").strip()
    if not key:
        raise ValueError("尚未配置文生图服务 API Key，请到「API 与 MCP」页填写并保存。")
    base = api_settings.normalize_base_url(cfg.get("base_url") or preset.get("base_url") or "")
    model = (cfg.get("model") or preset.get("default_model") or "").strip()
    if not model:
        raise ValueError("尚未填写文生图模型 ID。")
    url = f"{base}/images/generations"
    out_dir = image_output_dir(output_dir)
    t0 = time.perf_counter()
    saved: list[str] = []
    created: list[Path] = []
    output_review = "prompt_rule"
    base_seed = int(seed) if seed is not None and int(seed) >= 0 else int(time.time()) % (2**31)
    _emit(progress_cb, 3, "正在请求在线文生图服务…")

    try:
        for idx in range(count):
            check_cancel(cancel_event)
            _emit(progress_cb, 5 + int(80 * idx / count), f"正在生成第 {idx + 1}/{count} 张…")
            payload = online_image_payload(
                prompt, model=model, size=size, count=1, adapter=adapter,
                seed=(base_seed + idx) if adapter == "ark_image" else None,
            )
            if negative_prompt.strip() and adapter == "ark_image":
                # Seedream 暂无独立负向提示词字段，不强行拼接以免干扰画面描述
                pass
            try:
                resp = httpx.post(url, headers=_headers(key), json=payload, timeout=timeout)
            except httpx.TimeoutException as exc:
                raise ValueError(f"在线文生图请求超时（>{timeout:.0f}s）。") from exc
            except httpx.HTTPError as exc:
                raise ValueError(f"网络错误：{exc}") from exc
            if resp.status_code >= 400:
                raise ValueError(f"在线文生图失败（HTTP {resp.status_code}）：{resp.text[:300]}")
            try:
                data = resp.json()
            except Exception as exc:  # noqa: BLE001
                raise ValueError(f"文生图响应不是合法 JSON：{resp.text[:200]}") from exc
            items = _extract_image_items(data)
            if not items:
                raise ValueError(f"文生图响应缺少图片数据：{str(data)[:240]}")
            item = items[0]
            raw: bytes
            if item.get("b64_json"):
                try:
                    raw = base64.b64decode(item["b64_json"])
                except Exception as exc:  # noqa: BLE001
                    raise ValueError("返回的 b64_json 无法解码。") from exc
            elif item.get("url"):
                check_cancel(cancel_event)
                try:
                    dl = httpx.get(str(item["url"]), timeout=180.0, follow_redirects=True)
                except httpx.HTTPError as exc:
                    raise ValueError(f"下载生成图片失败：{exc}") from exc
                if dl.status_code >= 400:
                    raise ValueError(f"下载生成图片失败（HTTP {dl.status_code}）")
                raw = dl.content
            else:
                raise ValueError(f"图片响应项缺少 url / b64_json：{str(item)[:200]}")
            check_cancel(cancel_event)
            if content_safety.safety_model_files_ready():
                try:
                    from PIL import Image
                    import io as _io

                    with Image.open(_io.BytesIO(raw)) as _im:
                        review = content_safety.review_images_if_available([_im.convert("RGB")])
                    if review.get("available"):
                        output_review = "sd15_safety_checker"
                        if review.get("flagged_count", 0) > 0:
                            raise content_safety.ContentBlockedError(
                                f"第 {idx + 1} 张在线生成图片未通过模型本体内容审查（SD1.5 safety_checker），已拦截且未保存。"
                            )
                except content_safety.ContentBlockedError:
                    raise
                except Exception:  # noqa: BLE001
                    pass
            out_path = _save_image_bytes(raw, unique_image_path(out_dir, prompt, idx + 1))
            created.append(out_path)
            saved.append(str(out_path))
        elapsed = round(time.perf_counter() - t0, 1)
        _emit(progress_cb, 100, f"在线文生图完成 · {elapsed:.1f}s · {len(saved)} 张")
        return {
            "paths": saved,
            "seed": base_seed,
            "size": size,
            "seconds": elapsed,
            "mode": "online",
            "provider": preset["id"],
            "content_review": f"prompt_rule+{output_review}" if output_review != "prompt_rule" else "prompt_rule",
        }
    except CancelledError:
        for p in created:
            try:
                p.unlink(missing_ok=True)
            except Exception:  # noqa: BLE001
                pass
        raise