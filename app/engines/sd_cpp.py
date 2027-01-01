"""stable-diffusion.cpp 外部后端适配：用命令行调用 sd.exe 生成图片（GGUF / 低显存 / CPU）。

应用安装包不包含该二进制与模型；用户在「模型部署」页配置 sd.exe 路径并自行准备模型文件。
命令参数按 stable-diffusion.cpp 官方 CLI：-m 模型 -p 提示词 -n 负向提示词 -W/-H 尺寸
--steps 步数 --seed 种子 -o 输出路径。
"""

from __future__ import annotations

import subprocess
import time
from pathlib import Path

from app.engines import content_safety, deploy
from app.engines.common import CancelledError


def resolve_sd_cpp_executable(path: str | None = None) -> str:
    exe = (path or deploy.saved_backend_path("sd_cpp") or "").strip()
    if exe:
        p = Path(exe)
        if p.is_file():
            return str(p)
        if p.is_dir():
            for name in ("sd.exe", "stable-diffusion.exe", "sd-cli.exe", "sd"):
                if (p / name).exists():
                    return str(p / name)
    found = deploy._guess_executable("sd_cpp")  # noqa: SLF001
    if found:
        return found
    raise ValueError("尚未配置 stable-diffusion.cpp 可执行文件路径，请在「模型部署」页选择 sd.exe 后保存。")


def build_command(
    *,
    exe: str,
    model: str,
    prompt: str,
    negative_prompt: str = "",
    width: int = 512,
    height: int = 512,
    steps: int = 20,
    seed: int | None = None,
    output: str,
) -> list[str]:
    cmd = [str(exe), "-m", str(model), "-p", str(prompt)]
    if negative_prompt.strip():
        cmd += ["-n", negative_prompt.strip()]
    cmd += ["-W", str(int(width)), "-H", str(int(height)), "--steps", str(int(steps)), "-o", str(output)]
    if seed is not None:
        cmd += ["--seed", str(int(seed))]
    return cmd


def generate_image(
    prompt: str,
    *,
    model: str,
    output_dir: str | Path,
    negative_prompt: str = "",
    width: int = 512,
    height: int = 512,
    steps: int = 20,
    seed: int | None = None,
    exe: str | None = None,
    timeout: float = 1800.0,
    progress_cb=None,
    cancel_event=None,
) -> dict:
    """调用外部 stable-diffusion.cpp 生成单张图片。"""
    prompt = (prompt or "").strip()
    if not prompt:
        raise ValueError("请先输入画面描述（提示词）。")
    content_safety.ensure_prompt_allowed(prompt)
    if cancel_event is not None and cancel_event.is_set():
        raise CancelledError("已取消")
    executable = resolve_sd_cpp_executable(exe)
    model_path = Path(model)
    if not model_path.is_file():
        raise ValueError(f"外部模型文件不存在：{model_path}")
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    out_path = out_dir / f"sd_cpp_{stamp}.png"
    n = 2
    while out_path.exists():
        out_path = out_dir / f"sd_cpp_{stamp}_{n}.png"
        n += 1
    cmd = build_command(
        exe=executable, model=str(model_path), prompt=prompt, negative_prompt=negative_prompt,
        width=width, height=height, steps=steps, seed=seed, output=str(out_path),
    )
    if progress_cb is not None:
        progress_cb(5, "正在调用 stable-diffusion.cpp 生成图片…")
    t0 = time.perf_counter()
    try:
        proc = subprocess.run(
            cmd, capture_output=True, text=True, timeout=timeout,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired as exc:
        raise ValueError(f"stable-diffusion.cpp 生成超时（>{timeout:.0f}s）") from exc
    except OSError as exc:
        raise ValueError(f"无法启动 stable-diffusion.cpp：{exc}") from exc
    if cancel_event is not None and cancel_event.is_set():
        try:
            out_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise CancelledError("已取消")
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()[-400:]
        raise ValueError(f"stable-diffusion.cpp 退出码 {proc.returncode}：{detail}")
    if not out_path.exists():
        # 某些版本输出文件名后缀不同，回退查找刚生成的 png
        candidates = sorted(out_dir.glob("sd_cpp_*.png"), key=lambda p: p.stat().st_mtime)
        if candidates:
            out_path = candidates[-1]
        else:
            raise ValueError("stable-diffusion.cpp 未生成输出图片。")
    elapsed = round(time.perf_counter() - t0, 1)
    if progress_cb is not None:
        progress_cb(100, f"外部后端生成完成 · {elapsed:.1f}s")
    return {
        "paths": [str(out_path)], "width": int(width), "height": int(height),
        "steps": int(steps), "seconds": elapsed, "mode": "external_sd_cpp", "backend": "stable-diffusion.cpp",
        "content_review": "prompt_rule",
    }


__all__ = ["build_command", "generate_image", "resolve_sd_cpp_executable"]