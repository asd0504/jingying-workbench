"""视频生成引擎：离线本地 Wan 2.1 T2V-1.3B（文生视频）与在线火山方舟 Seedance。

- 离线：diffusers `WanPipeline`，权重按需下载到模型目录；生成结束立即释放显存与内存。
- 在线：火山方舟视频生成任务式 API（创建任务 → 轮询 → 下载到本地），其余 Provider 为预留位。
- 模型不随安装包分发，也不自动下载；未就绪时由页面弹出统一模型选择弹窗。
"""

from __future__ import annotations

import gc
import os
import re
import subprocess
import threading
import time
from pathlib import Path

import httpx

from app.engines import content_safety
from app.engines.common import CancelledError

LOCAL_VIDEO_MODEL_KEY = "wan21-t2v-1.3b"

OFFLINE_RATIOS: dict[str, tuple[int, int]] = {
    "16:9": (832, 480),
    "9:16": (480, 832),
    "1:1": (480, 480),
    "4:3": (640, 480),
    "3:4": (480, 640),
}
ONLINE_RATIOS = ["16:9", "9:16", "1:1", "4:3", "3:4", "21:9", "adaptive"]
ONLINE_RESOLUTIONS = ["480p", "720p", "1080p"]
OFFLINE_DURATIONS = [5]
ONLINE_DURATION_RANGE = (4, 30)
DEFAULT_STEPS = 25
DEFAULT_GUIDANCE = 5.0
DEFAULT_FPS = 16

_PIPELINE_FACTORY = None  # 测试可注入：factory(model_dir, dtype) -> pipeline


def _emit(progress_cb, pct: int, msg: str) -> None:
    if progress_cb is not None:
        progress_cb(max(0, min(100, int(pct))), msg)


def check_cancel(cancel_event) -> None:
    if cancel_event is not None and cancel_event.is_set():
        raise CancelledError("已取消")


def video_output_dir(base: str | os.PathLike[str] | None = None) -> Path:
    if base:
        out = Path(base)
    else:
        from app.runtime import paths as runtime_paths

        out = Path(runtime_paths.outputs_dir()) / "video_gen"
    out.mkdir(parents=True, exist_ok=True)
    return out


def slugify_prompt(prompt: str, limit: int = 16) -> str:
    s = re.sub(r"[\\/:*?\"<>|\r\n\t]+", " ", prompt or "").strip()
    s = re.sub(r"\s+", "_", s)
    return (s[:limit].strip("_") or "video")


def unique_output_path(out_dir: Path, prompt: str, suffix: str = ".mp4") -> Path:
    stamp = time.strftime("%Y%m%d_%H%M%S")
    base = f"{slugify_prompt(prompt)}_{stamp}"
    path = out_dir / f"{base}{suffix}"
    i = 2
    while path.exists():
        path = out_dir / f"{base}_{i}{suffix}"
        i += 1
    return path


def snap_frames(num_frames: int) -> int:
    """Wan 需要 4n+1 帧（不足时向上取整到最近的 4n+1）。"""
    n = max(5, int(num_frames))
    return 4 * ((n - 1 + 3) // 4) + 1


def offline_dimensions(ratio: str, resolution: str = "480p") -> tuple[int, int]:
    if ratio not in OFFLINE_RATIOS:
        ratio = "16:9"
    w, h = OFFLINE_RATIOS[ratio]
    if resolution == "720p":
        w, h = w * 3 // 2, h * 3 // 2
        w, h = (w // 16) * 16, (h // 16) * 16
    return w, h


def local_model_ready() -> bool:
    try:
        from app.engines.model_manager import is_ready

        return is_ready(LOCAL_VIDEO_MODEL_KEY)
    except Exception:  # noqa: BLE001
        return False


def _build_wan_pipeline(model_dir: Path, dtype):
    from diffusers import WanPipeline

    if _PIPELINE_FACTORY is not None:
        return _PIPELINE_FACTORY(str(model_dir), dtype)
    pipe = WanPipeline.from_pretrained(
        str(model_dir),
        torch_dtype=dtype,
        local_files_only=True,
    )
    import torch

    if torch.cuda.is_available():
        # 6–8GB 显存无法整体容纳 T5 编码器，使用逐层 offload 避免 OOM
        vram_gb = torch.cuda.get_device_properties(0).total_memory / (1024**3)
        if vram_gb < 15.0:
            pipe.enable_sequential_cpu_offload()
        else:
            pipe.to("cuda")
    else:
        pipe.to("cpu")
    vae = getattr(pipe, "vae", None)
    for name in ("enable_tiling", "enable_slicing"):
        fn = getattr(vae, name, None)
        if callable(fn):
            try:
                fn()
            except Exception:  # noqa: BLE001
                pass
    return pipe


def _array_to_rgb_bytes(frame) -> bytes:
    """把 diffusers 输出帧（PIL / ndarray）转成 rgb24 原始字节。"""
    try:
        import numpy as np

        if hasattr(frame, "convert"):
            img = frame.convert("RGB")
            return img.tobytes()
        arr = np.asarray(frame)
        if arr.dtype != np.uint8:
            arr = np.clip(arr * 255.0 if arr.max() <= 1.0 else arr, 0, 255).astype(np.uint8)
        if arr.ndim == 3 and arr.shape[-1] != 3 and arr.shape[0] == 3:
            arr = arr.transpose(1, 2, 0)
        return arr.tobytes()
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"无法解析生成帧：{exc}") from exc


def _frames_to_mp4(frames, fps: int, out_path: Path, cancel_event=None, progress_cb=None) -> None:
    """用 ffmpeg 将帧序列编码为 H.264 MP4（无音轨）。"""
    from app.runtime.ffmpeg import find_ffmpeg

    if not frames:
        raise RuntimeError("模型没有返回任何视频帧。")
    ffmpeg = find_ffmpeg()
    first = frames[0]
    raw0 = _array_to_rgb_bytes(first)
    w = h = 0
    try:
        if hasattr(first, "convert") and hasattr(first, "size"):
            w, h = first.size
        else:
            import numpy as np

            arr = np.asarray(first)
            h, w = int(arr.shape[0]), int(arr.shape[1])
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"无法获取生成帧尺寸：{exc}") from exc
    w -= w % 2
    h -= h % 2
    tmp = out_path.with_suffix(out_path.suffix + ".part.mp4")
    cmd = [
        ffmpeg, "-y", "-loglevel", "error",
        "-f", "rawvideo", "-vcodec", "rawvideo",
        "-s", f"{w}x{h}", "-pix_fmt", "rgb24", "-r", str(int(fps)), "-i", "-",
        "-an", "-c:v", "libx264", "-preset", "medium", "-crf", "18",
        "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(tmp),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    total = len(frames)
    try:
        for i, frame in enumerate(frames):
            check_cancel(cancel_event)
            if i == 0:
                buf = raw0
            else:
                buf = _array_to_rgb_bytes(frame)
            proc.stdin.write(buf)
            if progress_cb is not None and (i % max(1, total // 20) == 0 or i == total - 1):
                progress_cb(i + 1, total)
        proc.stdin.close()
        stderr = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
        code = proc.wait(timeout=300)
        if code != 0:
            raise RuntimeError(f"FFmpeg 编码失败（{code}）：{stderr[:300]}")
        os.replace(tmp, out_path)
    except BaseException:
        try:
            if proc.poll() is None:
                proc.kill()
        except Exception:  # noqa: BLE001
            pass
        tmp.unlink(missing_ok=True)
        raise


def unload_local_video() -> None:
    gc.collect()
    try:
        import torch

        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except Exception:  # noqa: BLE001
        pass


def generate_local_video(
    prompt: str,
    *,
    negative_prompt: str = "",
    ratio: str = "16:9",
    resolution: str = "480p",
    duration: int = 5,
    fps: int = DEFAULT_FPS,
    steps: int = DEFAULT_STEPS,
    guidance: float = DEFAULT_GUIDANCE,
    seed: int | None = None,
    output_dir: str | os.PathLike[str] | None = None,
    progress_cb=None,
    cancel_event=None,
) -> dict:
    """离线 Wan 2.1 文生视频。返回 {path, seed, width, height, fps, frames, seconds}。"""
    prompt = (prompt or "").strip()
    if not prompt:
        raise ValueError("请先输入视频画面描述（提示词）。")
    content_safety.ensure_prompt_allowed(prompt)
    from app.engines.model_manager import is_ready, model_path

    if _PIPELINE_FACTORY is None:
        if not is_ready(LOCAL_VIDEO_MODEL_KEY):
            raise ValueError("Wan 2.1 文生视频模型尚未下载，请先在弹窗中下载并校验。")
    model_dir = model_path(LOCAL_VIDEO_MODEL_KEY)
    width, height = offline_dimensions(ratio, resolution)
    num_frames = snap_frames(int(duration) * int(fps))
    steps = max(1, min(80, int(steps)))
    check_cancel(cancel_event)
    t0 = time.perf_counter()
    out_path = unique_output_path(video_output_dir(output_dir), prompt)
    _emit(progress_cb, 2, "正在加载 Wan 2.1 模型（6GB 显存使用逐层 offload，首次较慢）…")

    try:
        import torch

        dtype = torch.float16 if torch.cuda.is_available() else torch.float32
    except Exception:  # noqa: BLE001
        torch = None  # type: ignore[assignment]
        dtype = None

    pipe = None
    try:
        check_cancel(cancel_event)
        pipe = _build_wan_pipeline(model_dir, dtype)
        _emit(progress_cb, 12, "模型已加载，正在编码提示词…")
        check_cancel(cancel_event)

        if seed is None or int(seed) < 0:
            seed = int(torch.randint(0, 2**31 - 1, (1,)).item()) if torch is not None else int(time.time()) % (2**31)
        seed = int(seed)
        generator = None
        if torch is not None:
            try:
                generator = torch.Generator(device="cpu").manual_seed(seed)
            except Exception:  # noqa: BLE001
                generator = None

        state = {"step": 0, "total": steps}

        def on_step_end(pipe_obj, step, timestep, callback_kwargs):
            state["step"] = int(step) + 1
            if cancel_event is not None and cancel_event.is_set():
                try:
                    pipe_obj._interrupt = True  # noqa: SLF001
                except Exception:  # noqa: BLE001
                    pass
            pct = 20 + int(65 * min(1.0, state["step"] / max(1, state["total"])))
            _emit(progress_cb, pct, f"正在采样 {state['step']}/{state['total']} 步…")
            return callback_kwargs

        kwargs = dict(
            prompt=prompt,
            negative_prompt=negative_prompt or "",
            height=height,
            width=width,
            num_frames=num_frames,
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
        frames = list(getattr(result, "frames", [None])[0] or [])
        if not frames:
            raise RuntimeError("Wan 2.1 没有返回视频帧。")
        content_review = "prompt_rule"
        if _PIPELINE_FACTORY is None and content_safety.safety_model_files_ready():
            try:
                rev = content_safety.review_frames_if_available(frames)
                if rev.get("available"):
                    content_review = "prompt_rule+sd15_safety_checker"
                    if int(rev.get("flagged_count", 0)) > 0:
                        raise content_safety.ContentBlockedError(
                            "生成视频帧未通过模型本体内容审查（SD1.5 safety_checker），已拦截且未保存。"
                        )
            except content_safety.ContentBlockedError:
                raise
            except Exception:  # noqa: BLE001
                content_review = "prompt_rule"
        _emit(progress_cb, 88, f"采样完成，正在编码视频（{len(frames)} 帧）…")

        def encode_progress(done: int, total: int) -> None:
            _emit(progress_cb, 90 + int(9 * done / max(1, total)), f"正在封装 MP4：{done}/{total} 帧")

        _frames_to_mp4(frames, fps, out_path, cancel_event=cancel_event, progress_cb=encode_progress)
        check_cancel(cancel_event)
        elapsed = round(time.perf_counter() - t0, 1)
        _emit(progress_cb, 100, f"视频生成完成 · {elapsed:.1f}s · {out_path.name}")
        return {
            "path": str(out_path),
            "seed": seed,
            "width": width,
            "height": height,
            "fps": int(fps),
            "frames": num_frames,
            "seconds": elapsed,
            "mode": "offline",
            "content_review": content_review,
        }
    except CancelledError:
        try:
            out_path.unlink(missing_ok=True)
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
        unload_local_video()


# ---------------- 在线视频（火山方舟 Seedance 任务式 API） ----------------

def _headers(api_key: str) -> dict:
    return {"Authorization": f"Bearer {api_key.strip()}", "Content-Type": "application/json"}


def online_video_ready(config: dict | None = None, api_key: str | None = None) -> tuple[bool, str]:
    from app.engines import api_settings

    cfg = config or api_settings.load_service_config("video")
    preset = api_settings.get_provider("video", cfg.get("provider", "volcengine_ark"))
    if preset.get("reserved"):
        return False, f"「{preset['name']}」为预留 Provider，首版仅火山方舟 Seedance 已接通。"
    key = api_key if api_key is not None else api_settings.get_service_api_key("video")
    if not (key or "").strip():
        return False, "尚未配置视频服务 API Key，请到「API 与 MCP」页填写。"
    if not (cfg.get("model") or "").strip():
        return False, "尚未配置视频模型 ID，请到「API 与 MCP」页填写。"
    if not (cfg.get("base_url") or preset.get("base_url") or "").strip():
        return False, "尚未配置视频服务 Base URL。"
    return True, "在线视频服务已配置。"


def online_video_payload(
    prompt: str,
    *,
    model: str,
    ratio: str = "16:9",
    resolution: str = "720p",
    duration: int = 5,
    fps: int = 24,
    audio: bool = False,
    seed: int | None = None,
) -> dict:
    payload: dict = {
        "model": model,
        "content": [{"type": "text", "text": prompt.strip()}],
        "ratio": ratio,
        "resolution": resolution,
        "duration": int(duration),
        "watermark": False,
    }
    if audio:
        payload["generate_audio"] = True
    if seed is not None and int(seed) >= 0:
        payload["seed"] = int(seed)
    return payload


def _extract_video_url(data: dict) -> str:
    content = data.get("content")
    if isinstance(content, dict):
        url = content.get("video_url") or content.get("url")
        if url:
            return str(url)
    if isinstance(content, list):
        for item in content:
            if isinstance(item, dict):
                url = item.get("video_url") or item.get("url")
                if url:
                    return str(url)
    for key in ("video_url", "url"):
        if data.get(key):
            return str(data[key])
    return ""


def _extract_error(data: dict) -> str:
    err = data.get("error")
    if isinstance(err, dict):
        return str(err.get("message") or err.get("code") or err)
    if isinstance(err, str) and err:
        return err
    return str(data.get("message") or data.get("status") or "未知错误")


def generate_online_video(
    prompt: str,
    *,
    negative_prompt: str = "",
    ratio: str = "16:9",
    resolution: str = "720p",
    duration: int = 5,
    fps: int = 24,
    audio: bool = False,
    seed: int | None = None,
    output_dir: str | os.PathLike[str] | None = None,
    progress_cb=None,
    cancel_event=None,
    config: dict | None = None,
    api_key: str | None = None,
    poll_interval: float = 3.0,
    timeout: float = 1800.0,
) -> dict:
    """在线视频生成：创建任务 → 轮询 → 下载到本地 outputs/video_gen/。"""
    from app.engines import api_settings

    prompt = (prompt or "").strip()
    if not prompt:
        raise ValueError("请先输入视频画面描述（提示词）。")
    content_safety.ensure_prompt_allowed(prompt)
    cfg = config or api_settings.load_service_config("video")
    preset = api_settings.get_provider("video", cfg.get("provider", "volcengine_ark"))
    if preset.get("reserved"):
        raise ValueError(f"「{preset['name']}」为预留 Provider：当前版本仅接入火山方舟 Seedance，请到配置页切换 Provider。")
    key = (api_key if api_key is not None else api_settings.get_service_api_key("video") or "").strip()
    if not key:
        raise ValueError("尚未配置视频服务 API Key，请到「API 与 MCP」页填写并保存。")
    base = api_settings.normalize_base_url(cfg.get("base_url") or preset.get("base_url") or "")
    model = (cfg.get("model") or preset.get("default_model") or "").strip()
    if not model:
        raise ValueError("尚未填写视频模型 ID。")
    if preset.get("adapter") != "ark_video":
        raise ValueError(f"Provider「{preset['name']}」适配器尚未实现，当前仅支持火山方舟 Seedance。")

    tasks_url = f"{base}/contents/generations/tasks"
    payload = online_video_payload(
        prompt, model=model, ratio=ratio, resolution=resolution, duration=duration, fps=fps, audio=audio, seed=seed
    )
    t0 = time.perf_counter()
    _emit(progress_cb, 2, "正在提交在线视频生成任务…")
    check_cancel(cancel_event)
    try:
        resp = httpx.post(tasks_url, headers=_headers(key), json=payload, timeout=60.0)
    except httpx.TimeoutException as exc:
        raise ValueError("提交任务超时，请检查网络或稍后重试。") from exc
    except httpx.HTTPError as exc:
        raise ValueError(f"网络错误：{exc}") from exc
    if resp.status_code >= 400:
        raise ValueError(f"创建视频任务失败（HTTP {resp.status_code}）：{resp.text[:300]}")
    try:
        data = resp.json()
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"任务响应不是合法 JSON：{resp.text[:200]}") from exc
    task_id = str(data.get("id") or data.get("task_id") or "").strip()
    if not task_id:
        raise ValueError(f"任务响应缺少任务 ID：{str(data)[:200]}")

    _emit(progress_cb, 6, f"任务已创建（{task_id[:12]}…），正在排队…")
    poll_url = f"{tasks_url}/{task_id}"
    video_url = ""
    deadline = time.monotonic() + float(timeout)
    last_status = ""
    while True:
        check_cancel(cancel_event)
        if time.monotonic() > deadline:
            raise ValueError("在线视频生成超时，请稍后在服务商控制台查看任务结果。")
        if poll_interval > 0:
            slept = 0.0
            while slept < poll_interval:
                check_cancel(cancel_event)
                time.sleep(min(0.25, poll_interval - slept))
                slept += 0.25
        check_cancel(cancel_event)
        try:
            r = httpx.get(poll_url, headers=_headers(key), timeout=45.0)
        except httpx.TimeoutException:
            continue
        except httpx.HTTPError as exc:
            raise ValueError(f"查询任务时网络错误：{exc}") from exc
        if r.status_code >= 400:
            raise ValueError(f"查询视频任务失败（HTTP {r.status_code}）：{r.text[:300]}")
        try:
            info = r.json()
        except Exception as exc:  # noqa: BLE001
            raise ValueError(f"任务查询响应不是合法 JSON：{r.text[:200]}") from exc
        status = str(info.get("status") or "").lower()
        if status != last_status:
            last_status = status
        elapsed = time.monotonic() - (deadline - float(timeout))
        if status in ("queued", "pending", "submitted", "waiting"):
            _emit(progress_cb, 8 + int(min(15, elapsed / max(1.0, timeout) * 60)), "服务端排队中…")
            continue
        if status in ("running", "processing", "generating", "in_progress"):
            pct = 25 + int(min(60, elapsed / max(1.0, timeout) * 180))
            _emit(progress_cb, pct, "服务端生成中…（可取消本地等待，但云端任务可能继续计费）")
            continue
        if status in ("succeeded", "success", "completed", "done"):
            video_url = _extract_video_url(info)
            if not video_url:
                raise ValueError(f"任务已完成但未返回视频地址：{str(info)[:240]}")
            break
        if status in ("failed", "error", "cancelled", "canceled", "expired"):
            raise ValueError(f"在线视频任务失败：{_extract_error(info)}")
        _emit(progress_cb, 30, f"任务状态：{status or '未知'}…")

    out_path = unique_output_path(video_output_dir(output_dir), prompt)
    part = out_path.with_suffix(out_path.suffix + ".part")
    _emit(progress_cb, 88, "生成完成，正在下载视频到本地…")
    try:
        with httpx.stream("GET", video_url, timeout=180.0, follow_redirects=True) as stream:
            if stream.status_code >= 400:
                raise ValueError(f"下载生成视频失败（HTTP {stream.status_code}）")
            total = int(stream.headers.get("content-length") or 0)
            done = 0
            with open(part, "wb") as f:
                for chunk in stream.iter_bytes(1024 * 256):
                    check_cancel(cancel_event)
                    if chunk:
                        f.write(chunk)
                        done += len(chunk)
                        pct = 88 + int(11 * min(1.0, done / total)) if total else 92
                        _emit(progress_cb, pct, f"正在下载视频… {done / 1024 / 1024:.1f} MB")
        os.replace(part, out_path)
    except CancelledError:
        part.unlink(missing_ok=True)
        raise
    except Exception:
        part.unlink(missing_ok=True)
        raise
    elapsed = round(time.perf_counter() - t0, 1)
    _emit(progress_cb, 100, f"在线视频生成完成 · {elapsed:.1f}s · {out_path.name}")
    return {
        "path": str(out_path),
        "seed": seed,
        "ratio": ratio,
        "resolution": resolution,
        "duration": int(duration),
        "fps": int(fps),
        "task_id": task_id,
        "seconds": elapsed,
        "mode": "online",
        "remote_url": video_url,
        "content_review": "prompt_rule+provider",
    }