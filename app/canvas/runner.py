"""创意画布单链执行器（v0.12 M4）。

- 仅执行 primary_chain 校验通过的单链；
- 逐节点按拓扑顺序在调用线程（通常是 Worker 线程）中执行；
- inpaint_lama / upscale / outfit 走内容寻址缓存，命中时跳过引擎；
- 节点状态（queued/running/done/failed/idle）与 cache_key 写回 Graph；
- 取消通过 threading.Event + CancelledError（app.engines.common）约定。
"""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any, Callable

import numpy as np

from app.canvas import io as cio
from app.canvas.cache import CACHEABLE_TYPES, CacheStore, compute_cache_key
from app.canvas.model import NODE_TYPES, Graph, GraphError, Node, primary_chain
from app.engines.common import CancelledError

ProgressThree = Callable[[int, int, str], None]
EngineFn = Callable[[Node, dict[str, Any], "RunContext"], Any]


class RunnerError(RuntimeError):
    pass


class RunContext:
    def __init__(
        self,
        graph: Graph,
        project_dir: Path,
        cache_dir: Path,
        cancel_event: threading.Event | None,
        progress_cb: Callable[[int, str], None] | None = None,
    ) -> None:
        self.graph = graph
        self.project_dir = project_dir
        self.cache_dir = cache_dir
        self.cancel_event = cancel_event
        self._progress_cb = progress_cb

    def progress(self, done: int, msg: str = "") -> None:
        if self._progress_cb is not None:
            self._progress_cb(max(0, min(100, int(done))), str(msg))

    def check_cancel(self) -> None:
        if self.cancel_event is not None and self.cancel_event.is_set():
            raise CancelledError("已取消")

    def asset_path(self, asset_id: str) -> Path:
        if not asset_id:
            raise ValueError("节点尚未选择输入文件")
        try:
            asset = self.graph.asset(str(asset_id))
        except GraphError as exc:
            raise ValueError(f"资源不存在：{asset_id}") from exc
        return cio.resolve_asset(self.project_dir, asset)


# ---------------- 图片读写辅助 ----------------
def load_rgb(path: str | Path) -> np.ndarray:
    from PIL import Image

    with Image.open(path) as im:
        return np.asarray(im.convert("RGB"), dtype=np.uint8).copy()


def load_mask(path: str | Path, size: tuple[int, int] | None = None) -> np.ndarray:
    import cv2
    from PIL import Image

    with Image.open(path) as im:
        arr = np.asarray(im.convert("L"), dtype=np.uint8).copy()
    if size is not None:
        w, h = size
        if (arr.shape[1], arr.shape[0]) != (w, h):
            arr = cv2.resize(arr, (w, h), interpolation=cv2.INTER_NEAREST)
    return arr


def _save_rgb(arr: np.ndarray, path: Path) -> None:
    from PIL import Image

    a = np.ascontiguousarray(arr)
    if a.dtype != np.uint8:
        a = np.clip(a, 0, 255).astype(np.uint8)
    Image.fromarray(a, mode="RGB").save(path, format="PNG")


# ---------------- 权重签名 ----------------
def weight_signature(node: Node) -> str:
    key = node.params.get("model_key") if isinstance(node.params, dict) else None
    if not key:
        return ""
    try:
        from app.engines.model_manager import model_path

        p = Path(model_path(str(key)))
        if p.is_file():
            st = p.stat()
            return f"{key}:{st.st_size}:{int(st.st_mtime)}"
    except Exception:  # noqa: BLE001
        pass
    return str(key)


# ---------------- 默认引擎实现（延迟 import 重依赖） ----------------
def _engine_image_input(node: Node, inputs: dict[str, Any], ctx: RunContext) -> dict[str, Any]:
    path = ctx.asset_path(str(node.params.get("asset_id") or ""))
    if not path.is_file():
        raise FileNotFoundError(f"输入图不存在：{path}")
    ctx.progress(50, "读取输入图…")
    return {"image": load_rgb(path)}


def _engine_mask_edit(node: Node, inputs: dict[str, Any], ctx: RunContext) -> dict[str, Any]:
    import cv2

    img = inputs.get("image")
    if img is None:
        raise ValueError("蒙版编辑节点缺少上游图片输入")
    h, w = img.shape[:2]
    mask_id = str(node.params.get("mask_asset_id") or "")
    if mask_id:
        mask = load_mask(ctx.asset_path(mask_id), (w, h))
    else:
        mask = np.zeros((h, w), dtype=np.uint8)
    return {"image": img, "mask": mask}


def _engine_inpaint_lama(node: Node, inputs: dict[str, Any], ctx: RunContext) -> dict[str, Any]:
    import cv2

    img = inputs.get("image")
    mask = inputs.get("mask")
    if img is None:
        raise ValueError("去水印/修复节点缺少图片输入")
    if mask is None:
        raise ValueError("去水印/修复节点缺少蒙版输入（请先连接蒙版编辑节点的 mask 输出）")
    ctx.check_cancel()
    ctx.progress(10, "加载 LaMa 模型…")
    from app.engines.lama import LamaEngine, find_lama_model

    model_path = find_lama_model()
    if not Path(model_path).is_file():
        raise FileNotFoundError(f"LaMa 模型不存在：{model_path}，请先在「模型部署」中下载")
    dilate = int(node.params.get("dilate", 4) or 0)
    if dilate > 0 and np.any(mask):
        k = 2 * dilate + 1
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
        mask = cv2.dilate((mask > 127).astype(np.uint8) * 255, kernel)
    engine = _LAMA_CACHE.get(str(model_path))
    if engine is None:
        engine = LamaEngine(model_path)
        _LAMA_CACHE[str(model_path)] = engine
    ctx.check_cancel()
    ctx.progress(30, "正在局部修复…")
    out = engine.inpaint_array(img, mask)
    ctx.progress(95, "修复完成")
    return {"image": out}


_LAMA_CACHE: dict[str, Any] = {}


def _engine_upscale(node: Node, inputs: dict[str, Any], ctx: RunContext) -> dict[str, Any]:
    img = inputs.get("image")
    if img is None:
        raise ValueError("超分节点缺少图片输入")
    from app.engines.model_manager import model_path
    from app.engines.superres import upscale_image_file

    model_key = str(node.params.get("model_key") or "real-esrgan-x4plus")
    arch = "x4plus" if model_key == "real-esrgan-x4plus" else "x4v3"
    weights = Path(model_path(model_key))
    if not weights.is_file():
        raise FileNotFoundError(f"超分权重不存在：{weights}，请先在「模型部署」中下载")
    scale = int(node.params.get("scale", 4) or 4)
    tmp_dir = ctx.cache_dir / "tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    stamp = f"{node.id}_{int(time.time() * 1000)}"
    tmp_in = tmp_dir / f"{stamp}_in.png"
    tmp_out = tmp_dir / f"{stamp}_out.png"
    _save_rgb(img, tmp_in)
    try:
        ctx.check_cancel()
        upscale_image_file(
            tmp_in,
            tmp_out,
            weights_path=str(weights),
            arch=arch,
            out_scale=None if scale == 4 else float(scale),
            progress_cb=lambda done, msg="": ctx.progress(int(done), msg or "超分中…"),
            cancel_event=ctx.cancel_event,
        )
        ctx.check_cancel()
        return {"image": load_rgb(tmp_out)}
    finally:
        for p in (tmp_in, tmp_out):
            try:
                p.unlink(missing_ok=True)
            except OSError:
                pass


def _engine_outfit(node: Node, inputs: dict[str, Any], ctx: RunContext) -> dict[str, Any]:
    img = inputs.get("image")
    mask = inputs.get("mask")
    if img is None:
        raise ValueError("AI 换装节点缺少图片输入")
    if mask is None:
        raise ValueError("AI 换装节点缺少蒙版输入")
    prompt = str(node.params.get("prompt") or "").strip()
    if not prompt:
        raise ValueError("请输入服装描述（例如：白色衬衫、黑色连衣裙）")
    ctx.check_cancel()
    from app.engines.outfit import detect_ai_image, inpaint_outfit

    # 沿用现有合规限制：只处理 AI 生成图
    tmp_dir = ctx.cache_dir / "tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    tmp_path = tmp_dir / f"{node.id}_{int(time.time() * 1000)}_ai.png"
    _save_rgb(img, tmp_path)
    try:
        ok, reasons = detect_ai_image(tmp_path)
    finally:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
    if not ok:
        detail = "；".join(reasons) if reasons else "未检测到 AI 生成元数据"
        raise ValueError(f"AI 换装仅支持 AI 生成图：{detail}")
    ctx.progress(5, "加载换装模型…")
    res = inpaint_outfit(
        img,
        mask,
        prompt,
        steps=int(node.params.get("steps", 20) or 20),
        seed=int(node.params.get("seed", -1)),
        progress_cb=lambda done, msg="": ctx.progress(int(done), msg or "换装中…"),
        cancel_event=ctx.cancel_event,
    )
    ctx.check_cancel()
    return {"image": res["rgb"]}


def _engine_export(node: Node, inputs: dict[str, Any], ctx: RunContext) -> dict[str, Any]:
    from PIL import Image

    img = inputs.get("image")
    if img is None:
        raise ValueError("导出节点缺少图片输入")
    fmt = str(node.params.get("format") or "png").lower()
    if fmt not in ("png", "jpg"):
        fmt = "png"
    raw_name = str(node.params.get("filename") or "output.png").strip() or "output.png"
    name = Path(raw_name.replace("\\", "/")).name or "output.png"
    stem = Path(name).stem or "output"
    dst = ctx.project_dir / "exports" / f"{stem}.{fmt}"
    dst.parent.mkdir(parents=True, exist_ok=True)
    arr = np.ascontiguousarray(img)
    if arr.dtype != np.uint8:
        arr = np.clip(arr, 0, 255).astype(np.uint8)
    im = Image.fromarray(arr, mode="RGB")
    if fmt == "jpg":
        im.save(dst, format="JPEG", quality=95)
    else:
        im.save(dst, format="PNG")
    ctx.progress(100, f"已导出：{dst.name}")
    return {"image": img, "path": str(dst)}


DEFAULT_ENGINES: dict[str, EngineFn] = {
    "image_input": _engine_image_input,
    "mask_edit": _engine_mask_edit,
    "inpaint_lama": _engine_inpaint_lama,
    "upscale": _engine_upscale,
    "outfit": _engine_outfit,
    "export": _engine_export,
}


def _normalize_result(result: Any) -> dict[str, Any]:
    if result is None:
        return {}
    if isinstance(result, dict):
        return result
    if isinstance(result, np.ndarray):
        return {"image": result}
    raise RunnerError(f"引擎返回了不支持的结果类型：{type(result).__name__}")


def run_chain(
    graph: Graph,
    project_dir: str | Path,
    *,
    progress: ProgressThree | None = None,
    cancel_event: threading.Event | None = None,
    engines: dict[str, EngineFn] | None = None,
    cache_store: CacheStore | None = None,
    limit_mb: int = 2048,
) -> dict[str, Any]:
    """按单链顺序执行 graph；返回执行报告（失败时 ok=False 并停止后续节点；取消时抛 CancelledError）。"""
    pdir = Path(project_dir)
    pdir.mkdir(parents=True, exist_ok=True)

    def emit(done: int, total: int, msg: str) -> None:
        if progress is not None:
            progress(int(done), int(total), str(msg))

    # 校验单链结构
    try:
        order = primary_chain(graph)
    except GraphError as exc:
        return {"ok": False, "order": [], "outputs": {}, "results": {}, "cached": [], "failed_node": None, "error": str(exc)}

    engine_map = dict(DEFAULT_ENGINES)
    if engines:
        engine_map.update(engines)
    cache = cache_store or CacheStore(pdir / "cache", limit_mb)

    total = len(order)
    for nid in order:
        node = graph.node(nid)
        node.status = "queued"
        node.params.pop("error", None)
    emit(0, 100, "开始执行…")

    outputs: dict[str, dict[str, Any]] = {}
    cached_ids: list[str] = []

    for idx, node_id in enumerate(order):
        node = graph.node(node_id)
        spec = NODE_TYPES[node.type]
        base_pct = 100.0 * idx / max(1, total)
        span_pct = 100.0 / max(1, total)

        if cancel_event is not None and cancel_event.is_set():
            node.status = "idle"
            raise CancelledError("已取消")

        node.status = "running"
        node.params.pop("error", None)
        emit(int(base_pct), 100, f"正在执行：{node.title or spec.label}")

        # 收集输入
        inputs: dict[str, Any] = {}
        upstream_keys: dict[str, str] = {}
        for e in graph.edges:
            if e.dst != node_id:
                continue
            src_out = outputs.get(e.src)
            if src_out is None:
                msg = f"上游节点 {e.src} 没有可用输出"
                node.status = "failed"
                node.params["error"] = msg
                return {"ok": False, "order": order, "outputs": outputs, "results": {}, "cached": cached_ids, "failed_node": node_id, "error": msg}
            inputs[e.dst_port] = src_out["ports"].get(e.src_port)
            upstream_keys[e.dst_port] = str(src_out.get("cache_key") or "")

        fn = engine_map.get(node.type)
        if fn is None:
            msg = f"暂不支持执行节点类型：{node.type}"
            node.status = "failed"
            node.params["error"] = msg
            return {"ok": False, "order": order, "outputs": outputs, "results": {}, "cached": cached_ids, "failed_node": node_id, "error": msg}

        cacheable = node.type in CACHEABLE_TYPES
        key = ""
        result: dict[str, Any] | None = None
        if cacheable:
            key = compute_cache_key(node.type, node.params, upstream_keys, weight_signature(node))
            hit = cache.get(key)
            if hit is not None:
                try:
                    result = {"image": load_rgb(hit), "path": str(hit)}
                    cached_ids.append(node_id)
                    emit(int(base_pct + span_pct), 100, f"缓存命中：{node.title or spec.label}")
                except Exception:  # noqa: BLE001 - 缓存损坏则重新计算
                    result = None
                    key = compute_cache_key(node.type, node.params, upstream_keys, weight_signature(node))

        if result is None:
            def node_progress(done: int, msg: str = "", _base=base_pct, _span=span_pct, _title=node.title or spec.label) -> None:
                emit(int(_base + _span * max(0, min(100, int(done))) / 100.0), 100, f"{_title}：{msg}" if msg else _title)

            ctx = RunContext(graph, pdir, cache.cache_dir, cancel_event, node_progress)
            try:
                raw = fn(node, inputs, ctx)
            except CancelledError:
                node.status = "idle"
                raise
            except Exception as exc:  # noqa: BLE001 - 节点失败阻断下游
                msg = str(exc) or exc.__class__.__name__
                node.status = "failed"
                node.params["error"] = msg
                for later in order[idx + 1 :]:
                    graph.node(later).status = "idle"
                emit(int(base_pct), 100, f"失败：{node.title or spec.label}——{msg}")
                return {"ok": False, "order": order, "outputs": outputs, "results": {}, "cached": cached_ids, "failed_node": node_id, "error": msg}
            if cancel_event is not None and cancel_event.is_set():
                node.status = "idle"
                raise CancelledError("已取消")
            result = _normalize_result(raw)
            if cacheable and isinstance(result.get("image"), np.ndarray) and key:
                try:
                    hit_path = cache.put(key, result["image"], node_type=node.type, meta={"node": node_id})
                    if "path" not in result:
                        result["path"] = str(hit_path)
                except Exception:  # noqa: BLE001 - 写缓存失败不影响结果
                    pass

        node.cache_key = key
        node.status = "done"
        graph.touch()
        outputs[node_id] = {"ports": result, "cache_key": key, "cached": node_id in cached_ids}
        emit(int(base_pct + span_pct), 100, f"已完成：{node.title or spec.label}")

        # 导出节点记录导出路径
    results: dict[str, str] = {}
    for nid in order:
        out = outputs.get(nid, {}).get("ports", {})
        if isinstance(out.get("path"), str):
            results[nid] = out["path"]
    failed_node = None
    error = ""
    return {
        "ok": True,
        "order": order,
        "outputs": outputs,
        "results": results,
        "cached": cached_ids,
        "failed_node": failed_node,
        "error": error,
    }
