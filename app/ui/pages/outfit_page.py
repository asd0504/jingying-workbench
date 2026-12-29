"""AI 换装页：仅限 AI 生成图，蒙版 + 文字描述做服装局部重绘（离线 SD1.5 Inpainting）。"""

from __future__ import annotations

import subprocess
import sys
import threading
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from app.engines.common import CancelledError
from app.engines.image_ops import (
    SUPPORTED_IMAGE_SUFFIXES,
    default_output_path,
    load_image,
    save_image,
)
from app.engines.model_manager import download_model, format_gb
from app.engines.outfit import (
    active_model_key,
    detect_ai_image,
    inpaint_outfit,
    model_dir,
    model_info_name,
    missing_model_files,
    model_ready,
    outfit_defaults,
)
from app.runtime.gpu_profile import active_profile
from app.ui.canvas import ImageCanvas
from app.ui.pages.shared import BaseTaskPage, MainCard, SideCard, open_in_explorer, section_label
from app.ui.recent import add_recent


class OutfitPage(BaseTaskPage):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.image_path: str | None = None
        self.image_rgb = None
        self.image_alpha = None
        self.image_format = ""
        self.preview_rgb = None
        self.preview_meta: dict | None = None
        self._last_output: str | None = None
        self.last_dir = Path.home() / "Pictures"
        self._build_ui()
        self._refresh_model_status()
        self.refresh_actions()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(22, 16, 22, 16)
        outer.setSpacing(12)

        head = QWidget()
        hl = QVBoxLayout(head)
        hl.setContentsMargins(4, 2, 4, 6)
        hl.setSpacing(2)
        t = QLabel("AI 换装")
        t.setObjectName("pageTitle")
        d = QLabel("仅限 AI 生成图：确认图片 → 涂抹需要更换的衣服区域 → 输入服装描述 → 本地 SD1.5 重绘（蒙版外保持原图）。")
        d.setObjectName("pageDesc")
        d.setWordWrap(True)
        hl.addWidget(t)
        hl.addWidget(d)
        outer.addWidget(head)

        body = QHBoxLayout()
        body.setSpacing(14)
        outer.addLayout(body, 1)

        left = MainCard()
        self.canvas = ImageCanvas()
        self.canvas.content_changed.connect(self._on_canvas_changed)
        left.body.addWidget(self.canvas, 1)
        self.hint_label = QLabel("请先打开一张 AI 生成的人物图片。")
        self.hint_label.setObjectName("hintLabel")
        self.hint_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        left.body.addWidget(self.hint_label)
        body.addWidget(left, 1)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFixedWidth(344)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        side = SideCard(width=326)
        scroll.setWidget(side)
        body.addWidget(scroll)

        side.body.addWidget(section_label("当前素材"))
        self.info_label = QLabel("未选择文件")
        self.info_label.setObjectName("infoLabel")
        self.info_label.setWordWrap(True)
        self.info_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        side.body.addWidget(self.info_label)
        self.open_btn = QPushButton("打开 AI 生成图片")
        self.open_btn.setObjectName("primaryBtn")
        self.open_btn.clicked.connect(self._pick_file)
        side.body.addWidget(self.open_btn)

        self.ai_gate_check = QCheckBox("我确认这是 AI 生成的图片")
        self.ai_gate_check.setToolTip("非 AI 生成图（真人照片等）不适用本模块，请勿用于伪造真人服装")
        self.ai_gate_check.toggled.connect(self._on_ai_gate_changed)
        side.body.addWidget(self.ai_gate_check)
        self.ai_hint_label = QLabel("")
        self.ai_hint_label.setObjectName("hintLabel")
        self.ai_hint_label.setWordWrap(True)
        side.body.addWidget(self.ai_hint_label)

        side.body.addWidget(section_label("衣物蒙版"))
        tools = QGridLayout()
        tools.setHorizontalSpacing(6)
        tools.setVerticalSpacing(6)
        self.tool_brush_btn = QPushButton("画笔")
        self.tool_rect_btn = QPushButton("矩形")
        self.tool_eraser_btn = QPushButton("橡皮擦")
        self._tool_group = QButtonGroup(self)
        self._tool_group.setExclusive(True)
        for i, (btn, tool, tip) in enumerate(
            [
                (self.tool_brush_btn, "brush", "涂抹要更换的衣服区域（也可用矩形）"),
                (self.tool_rect_btn, "rect", "拖拽框选整块衣物区域"),
                (self.tool_eraser_btn, "eraser", "擦除多余蒙版"),
            ]
        ):
            btn.setObjectName("toolBtn")
            btn.setCheckable(True)
            btn.setToolTip(tip)
            self._tool_group.addButton(btn)
            btn.clicked.connect(lambda checked=False, t=tool: self.canvas.set_tool(t))
            tools.addWidget(btn, 0, i)
        self.tool_brush_btn.setChecked(True)
        side.body.addLayout(tools)

        op_row = QHBoxLayout()
        op_row.setSpacing(6)
        self.undo_btn = QPushButton("撤销")
        self.undo_btn.setObjectName("toolBtn")
        self.undo_btn.clicked.connect(self.canvas.undo)
        self.clear_btn = QPushButton("清空蒙版")
        self.clear_btn.setObjectName("toolBtn")
        self.clear_btn.clicked.connect(self.canvas.clear_annotations)
        op_row.addWidget(self.undo_btn)
        op_row.addWidget(self.clear_btn)
        side.body.addLayout(op_row)

        side.body.addWidget(section_label("服装描述"))
        self.preset_combo = QComboBox()
        self.preset_combo.addItem("选择常用服装填充…", "")
        for label, prompt in [
            ("白色衬衫 + 深色长裤", "白色衬衫 + 深色长裤"),
            ("黑色修身连衣裙", "黑色修身连衣裙"),
            ("学院风制服", "学院风制服"),
            ("汉服古风长裙", "汉服古风长裙"),
            ("休闲卫衣 + 牛仔裤", "白色卫衣 + 蓝色牛仔裤"),
            ("职业西装", "黑色职业西装"),
            ("晚礼服", "红色晚礼服"),
        ]:
            self.preset_combo.addItem(label, prompt)
        self.preset_combo.activated.connect(self._on_preset)
        side.body.addWidget(self.preset_combo)
        self.prompt_edit = QPlainTextEdit()
        self.prompt_edit.setPlaceholderText("输入服装描述，例如：白色衬衫 + 黑色长裤；支持中文常用服装词，英文更准确")
        self.prompt_edit.setFixedHeight(58)
        self.prompt_edit.textChanged.connect(self._on_prompt_changed)
        side.body.addWidget(self.prompt_edit)

        form = QFormLayout()
        form.setHorizontalSpacing(8)
        form.setVerticalSpacing(6)
        self.steps_spin = QSpinBox()
        self.steps_spin.setRange(10, 40)
        self.steps_spin.setValue(24)
        self.steps_spin.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self.cfg_spin = QDoubleSpinBox()
        self.cfg_spin.setRange(1.0, 15.0)
        self.cfg_spin.setSingleStep(0.5)
        self.cfg_spin.setValue(7.0)
        self.seed_spin = QSpinBox()
        self.seed_spin.setRange(-1, 2_000_000_000)
        self.seed_spin.setValue(-1)
        self.seed_spin.setToolTip("-1 表示每次随机种子")
        self.seed_spin.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        for sp in (self.steps_spin, self.seed_spin):
            sp.setAlignment(Qt.AlignmentFlag.AlignRight)
        form.addRow("重绘步数", self.steps_spin)
        form.addRow("引导 CFG", self.cfg_spin)
        form.addRow("随机种子", self.seed_spin)
        side.body.addLayout(form)
        self._apply_profile_defaults()

        self.show_orig_btn = QPushButton("查看原图对比")
        self.show_orig_btn.setCheckable(True)
        self.show_orig_btn.setObjectName("toolBtn")
        self.show_orig_btn.toggled.connect(self._on_show_orig)
        side.body.addWidget(self.show_orig_btn)

        self.preview_btn = QPushButton("生成换装预览")
        self.preview_btn.setObjectName("secondaryBtn")
        self.preview_btn.clicked.connect(self._on_preview)
        side.body.addWidget(self.preview_btn)
        self.export_btn = QPushButton("导出换装图片")
        self.export_btn.setObjectName("primaryBtn")
        self.export_btn.clicked.connect(self._on_export)
        side.body.addWidget(self.export_btn)
        self.open_out_btn = QPushButton("打开输出位置")
        self.open_out_btn.setObjectName("toolBtn")
        self.open_out_btn.setEnabled(False)
        self.open_out_btn.clicked.connect(self._open_output)
        side.body.addWidget(self.open_out_btn)

        self.progress_bar = self.make_progress_bar()
        side.body.addWidget(self.progress_bar)
        side.body.addLayout(self.make_status_area())

        side.body.addWidget(section_label("模型"))
        self.model_status_label = QLabel("")
        self.model_status_label.setObjectName("hintLabel")
        self.model_status_label.setWordWrap(True)
        side.body.addWidget(self.model_status_label)
        self.model_btn = QPushButton("下载 / 检查 SD1.5 模型")
        self.model_btn.setObjectName("toolBtn")
        self.model_btn.clicked.connect(self._on_model_action)
        side.body.addWidget(self.model_btn)
        side.body.addStretch(1)

    # ---------- 模型与显卡档位 ----------
    def _apply_profile_defaults(self) -> None:
        try:
            defaults = outfit_defaults()
        except Exception:  # noqa: BLE001
            return
        self.steps_spin.setRange(4, 40)
        self.steps_spin.setValue(int(defaults["steps"]))
        self.cfg_spin.setValue(float(defaults["guidance"]))

    def on_page_shown(self) -> None:
        """从设置页切回时，模型选择/档位可能已变化。"""
        self._apply_profile_defaults()
        self._refresh_model_status()
        self.refresh_actions()

    def _refresh_model_status(self) -> None:
        key = active_model_key()
        defaults = outfit_defaults()
        model_name = model_info_name(key)
        if model_ready(key):
            lcm_text = "LCM-LoRA 已启用" if defaults.get("lcm") else "未启用 LCM 加速"
            self.model_status_label.setText(
                f"换装模型：{model_name} 已就绪（{model_dir(key)}）。\n"
                f"显卡档位：{defaults['tier_label']} · 推荐 {defaults['max_side']}px · {lcm_text}。"
            )
            self.model_btn.setText("换装模型已就绪")
            self.model_btn.setEnabled(False)
        else:
            missing = missing_model_files(key)
            try:
                from scripts.download_models import model_info

                size_text = format_gb(model_info(key)["size"])
            except Exception:  # noqa: BLE001
                size_text = "约 2.1GB"
            self.model_status_label.setText(
                f"换装模型：{model_name} 未就绪（缺少 {len(missing)} 个文件，约 {size_text}）。\n"
                "模型不会自动下载：可在「设置与模型」页按需选择下载，或点下方按钮下载当前换装模型。"
            )
            self.model_btn.setText(f"下载当前换装模型（约 {size_text}）")
            self.model_btn.setEnabled(not self._busy)

    def _on_model_action(self) -> None:
        if self._busy:
            return
        key = active_model_key()
        if model_ready(key):
            self._refresh_model_status()
            return
        model_name = model_info_name(key)

        def job(progress, cancel):
            progress(0, 100, f"正在按需下载 {model_name}，请保持网络畅通…")
            download_model(
                key,
                progress_cb=lambda pct, total, msg: progress(int(pct), int(total), str(msg)),
                cancel_event=cancel,
            )
            return "模型下载完成"

        def done(_):
            self._apply_profile_defaults()
            self._refresh_model_status()
            self._set_status(f"{model_name} 已就绪，可以开始换装。")
            self.refresh_actions()

        self.start_job(job, done)

    # ---------- 素材 ----------
    def controls_for_busy(self) -> list:
        return [
            self.open_btn,
            self.ai_gate_check,
            self.tool_brush_btn,
            self.tool_rect_btn,
            self.tool_eraser_btn,
            self.undo_btn,
            self.clear_btn,
            self.preset_combo,
            self.prompt_edit,
            self.steps_spin,
            self.cfg_spin,
            self.seed_spin,
            self.show_orig_btn,
            self.preview_btn,
            self.export_btn,
            self.open_out_btn,
            self.model_btn,
        ]

    def _open_output(self) -> None:
        if self._last_output:
            try:
                open_in_explorer(self._last_output)
            except Exception as exc:  # noqa: BLE001
                self._set_status(f"打开输出位置失败：{exc}")

    def _pick_file(self) -> None:
        pattern = " ".join(f"*{e}" for e in sorted(SUPPORTED_IMAGE_SUFFIXES))
        path, _ = QFileDialog.getOpenFileName(
            self, "选择 AI 生成的图片", str(self.last_dir), f"图片文件 ({pattern});;所有文件 (*)"
        )
        if path:
            self.load_path(path)

    def load_path(self, path: str) -> None:
        if self._busy:
            return
        try:
            rgb, alpha, fmt = load_image(path)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "打开图片失败", str(exc))
            return
        self._reset_state(keep_ui=True)
        self.image_path = str(path)
        self.image_rgb = rgb
        self.image_alpha = alpha
        self.image_format = fmt
        self.last_dir = Path(path).parent
        self._last_output = None
        self.open_out_btn.setEnabled(False)
        add_recent(str(path))
        self.canvas.set_mode("image")
        self.canvas.set_tool("brush")
        self.tool_brush_btn.setChecked(True)
        self.canvas.set_image(rgb, reset_annotations=True)
        h, w = rgb.shape[:2]
        likely, evidence = detect_ai_image(path)
        self.ai_gate_check.blockSignals(True)
        self.ai_gate_check.setChecked(likely)
        self.ai_gate_check.blockSignals(False)
        if likely:
            self.ai_hint_label.setText("检测到 AI 生成线索：" + "；".join(evidence))
        else:
            self.ai_hint_label.setText("未检测到 AI 元数据线索；请自行确认图片为 AI 生成并勾选上方确认。")
        extra = " · 含透明通道" if alpha is not None else ""
        self.info_label.setText(f"{Path(path).name}\n{w} × {h} 像素 · {fmt or 'IMAGE'}{extra}")
        self.hint_label.setText("用画笔或矩形涂抹要更换的衣服区域（尽量贴合衣物，不要涂到脸/头发/背景），然后输入服装描述。")
        self._set_status("图片已载入，请确认 AI 图并涂抹衣物蒙版。")
        self.refresh_actions()

    def _reset_state(self, keep_ui: bool = False) -> None:
        self.image_path = None
        self.image_rgb = None
        self.image_alpha = None
        self.image_format = ""
        self.preview_rgb = None
        self.preview_meta = None
        self.canvas.clear_all()
        if not keep_ui:
            self.info_label.setText("未选择文件")
            self.ai_hint_label.setText("")
            self.hint_label.setText("请先打开一张 AI 生成的人物图片。")
            self.status_label.setText("")

    def _on_preset(self, idx: int) -> None:
        text = self.preset_combo.itemData(idx) or ""
        if text:
            self.prompt_edit.setPlainText(text)

    def _on_ai_gate_changed(self, checked: bool) -> None:
        self.refresh_actions()
        if checked and self.image_rgb is not None and not self.canvas.has_annotations():
            self._set_status("已确认 AI 图，请涂抹要更换的衣服区域。")

    def _on_prompt_changed(self) -> None:
        # 描述变化后，已有预览仍可对比，但导出前会重新生成
        self._set_status("服装描述已更新，生成预览后生效。")
        self.refresh_actions()

    def _on_canvas_changed(self) -> None:
        self.preview_rgb = None
        self.preview_meta = None
        self.show_orig_btn.blockSignals(True)
        self.show_orig_btn.setChecked(False)
        self.show_orig_btn.blockSignals(False)
        if self.image_rgb is not None:
            self.canvas.set_image(self.image_rgb, reset_annotations=False)
            self.canvas.set_show_overlay(True)
        self._set_status("衣物蒙版已更新，点击「生成换装预览」查看效果。")
        self.refresh_actions()

    def _on_show_orig(self, checked: bool) -> None:
        if self.image_rgb is None:
            return
        if checked:
            self.canvas.set_image(self.image_rgb, reset_annotations=False)
            self.canvas.set_show_overlay(True)
            self._set_status("正在查看原图（再次点击切回换装结果）。")
        else:
            if self.preview_rgb is not None:
                self.canvas.set_image(self.preview_rgb, reset_annotations=False)
                self.canvas.set_show_overlay(False)
                self._set_status("正在查看换装预览。")
            else:
                self._show_original()

    def _show_original(self) -> None:
        if self.image_rgb is not None:
            self.canvas.set_image(self.image_rgb, reset_annotations=False)
            self.canvas.set_show_overlay(True)

    def refresh_actions(self) -> None:
        loaded = self.image_rgb is not None
        has_mask = loaded and self.canvas.has_annotations()
        has_prompt = bool(self.prompt_edit.toPlainText().strip())
        gate = self.ai_gate_check.isChecked()
        can_generate = loaded and has_mask and has_prompt and gate and not self._busy and model_ready()
        self.preview_btn.setEnabled(can_generate)
        self.export_btn.setEnabled(can_generate)
        self.open_btn.setEnabled(not self._busy)
        if hasattr(self, "open_out_btn"):
            self.open_out_btn.setEnabled(bool(self._last_output) and not self._busy)
        self.show_orig_btn.setEnabled(loaded and self.preview_rgb is not None and not self._busy)
        self.undo_btn.setEnabled(loaded and not self._busy and (has_mask or bool(self.canvas._undo)))
        self.clear_btn.setEnabled(has_mask and not self._busy)
        for btn in (self.tool_brush_btn, self.tool_rect_btn, self.tool_eraser_btn):
            btn.setEnabled(loaded and not self._busy)
        try:
            self.model_btn.setEnabled(not self._busy and not model_ready())
        except Exception:
            pass

    def _job_args(self):
        if self.image_rgb is not None:
            rgb = self.image_rgb.copy()
        else:
            raise ValueError("缺少图片")
        mask = self.canvas.get_mask()
        if mask is None or not mask.any():
            raise ValueError("请在图片上涂抹要更换的衣服区域。")
        if not self.ai_gate_check.isChecked():
            raise ValueError("请先勾选确认「这是 AI 生成的图片」。")
        text = self.prompt_edit.toPlainText().strip()
        if not text:
            raise ValueError("请输入服装描述。")
        defaults = outfit_defaults()
        if defaults["model_key"] == "sdxl-inpaint" and not defaults["supports_sdxl"]:
            raise ValueError(
                "SDXL Inpainting 需要 CUDA 且显存 ≥ 8GB；当前档位不满足，请在设置页改用 SD1.5 或 RealisticVision。"
            )
        if not model_ready():
            raise ValueError(
                f"换装模型「{defaults['model_name']}」未就绪，请在设置页按需下载。"
            )
        return {
            "rgb": rgb,
            "mask": mask,
            "user_text": text,
            "steps": int(self.steps_spin.value()),
            "guidance": float(self.cfg_spin.value()),
            "seed": int(self.seed_spin.value()) if int(self.seed_spin.value()) >= 0 else None,
        }

    def _on_preview(self) -> None:
        if self._busy:
            return
        try:
            args = self._job_args()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.information(self, "无法生成", str(exc))
            return

        def job(progress, cancel):
            if cancel.is_set():
                raise CancelledError("已取消")

            def cb(pct, msg=""):
                progress(int(pct), 100, str(msg or ""))

            return inpaint_outfit(
                args["rgb"],
                args["mask"],
                args["user_text"],
                steps=args["steps"],
                guidance=args["guidance"],
                seed=args["seed"],
                progress_cb=cb,
                cancel_event=cancel,
            )

        def done(payload):
            self.preview_rgb = payload["rgb"]
            self.preview_meta = payload
            self.show_orig_btn.blockSignals(True)
            self.show_orig_btn.setChecked(False)
            self.show_orig_btn.blockSignals(False)
            self.canvas.set_image(self.preview_rgb, reset_annotations=False)
            self.canvas.set_show_overlay(False)
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(100)
            self._set_status(f"换装预览完成（seed={payload['seed']}，{payload['size'][0]}×{payload['size'][1]} 推理）。")
            self.refresh_actions()

        self.start_job(job, done)
        self._set_status(f"正在加载/执行本地换装（{outfit_defaults()['model_name']}）…")

    def _on_export(self) -> None:
        if self._busy or self.image_rgb is None or not self.image_path:
            return
        try:
            args = self._job_args()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.information(self, "无法生成", str(exc))
            return
        initial = default_output_path(self.image_path, "_outfit", ".png")
        path, _ = QFileDialog.getSaveFileName(self, "导出换装结果", str(initial), "PNG 图片 (*.png);;JPEG 图片 (*.jpg *.jpeg)")
        if not path:
            return
        out = Path(path)
        if out.suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp"):
            out = out.with_suffix(".png")
        try:
            if out.resolve() == Path(self.image_path).resolve():
                QMessageBox.warning(self, "不能覆盖原图", "请另存为新文件，原图不会被修改。")
                return
        except OSError:
            pass

        def job(progress, cancel):
            if cancel.is_set():
                raise CancelledError("已取消")

            def cb(pct, msg=""):
                progress(int(pct), 100, str(msg or ""))

            result = inpaint_outfit(
                args["rgb"],
                args["mask"],
                args["user_text"],
                steps=args["steps"],
                guidance=args["guidance"],
                seed=args["seed"],
                progress_cb=cb,
                cancel_event=cancel,
            )
            saved = save_image(out, result["rgb"], alpha=self.image_alpha, quality=95)
            return {"saved": str(saved), "payload": result}

        def done(payload):
            result = payload["payload"]
            self.preview_rgb = result["rgb"]
            self.preview_meta = result
            self.show_orig_btn.blockSignals(True)
            self.show_orig_btn.setChecked(False)
            self.show_orig_btn.blockSignals(False)
            self.canvas.set_image(self.preview_rgb, reset_annotations=False)
            self.canvas.set_show_overlay(False)
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(100)
            self._set_status(f"已导出：{payload['saved']}（seed={result['seed']}）")
            self._last_output = str(payload["saved"])
            self.refresh_actions()

        self.start_job(job, done)
        self._set_status(f"正在执行本地换装（{outfit_defaults()['model_name']}）…")