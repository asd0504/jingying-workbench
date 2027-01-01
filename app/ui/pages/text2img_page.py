"""文生图页：离线 SD1.5 基础模型（+ 可选 LCM-LoRA）与在线 Seedream / OpenAI 兼容接口。"""

from __future__ import annotations

import os
import time
from pathlib import Path

from PySide6.QtCore import QSettings, Qt, QUrl
from PySide6.QtGui import QDesktopServices, QPixmap
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
)

from app.engines import api_settings, sd_cpp, text2img
from app.engines.common import CancelledError
from app.engines.model_manager import format_gb, model_status
from app.ui.model_dialog import ensure_model_ready
from app.ui.pages.shared import (
    BaseTaskPage,
    MainCard,
    header_block,
    open_in_explorer,
    section_label,
    wrap_progress,
)


def _set_combo_items(combo: QComboBox, items: list[str], prefer: str = "") -> None:
    current = prefer or combo.currentText()
    combo.blockSignals(True)
    combo.clear()
    combo.addItems(items)
    if current in items:
        combo.setCurrentIndex(items.index(current))
    combo.blockSignals(False)


class Text2ImgPage(BaseTaskPage):
    """左侧提示词与参数，右侧生成结果预览与历史记录。"""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.mode = "offline"
        self._latest_paths: list[str] = []
        self._fee_confirmed = False
        self._build_ui()
        self._apply_mode("offline")
        self.refresh_actions()

    # ---------------- UI ----------------
    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(20, 14, 20, 16)
        outer.setSpacing(10)
        outer.addWidget(
            header_block(
                "文生图",
                "在线 / 离线双模式：离线使用 SD1.5 基础模型（可选 LCM-LoRA 4–8 步加速），在线支持火山方舟 Seedream 与 "
                "OpenAI 兼容图片接口并预留其他 Provider。模型不随安装包分发，仅在首次生成且未就绪时引导下载。",
            )[0]
        )

        mode_row = QHBoxLayout()
        self.mode_group = QButtonGroup(self)
        self.mode_group.setExclusive(True)
        self.offline_btn = QPushButton("离线本地（SD1.5）")
        self.offline_btn.setObjectName("toolBtn")
        self.offline_btn.setCheckable(True)
        self.online_btn = QPushButton("在线云端（Seedream / OpenAI 兼容）")
        self.online_btn.setObjectName("toolBtn")
        self.online_btn.setCheckable(True)
        self.mode_group.addButton(self.offline_btn)
        self.mode_group.addButton(self.online_btn)
        self.offline_btn.clicked.connect(lambda: self._apply_mode("offline"))
        self.online_btn.clicked.connect(lambda: self._apply_mode("online"))
        mode_row.addWidget(QLabel("运行模式"))
        mode_row.addWidget(self.offline_btn)
        mode_row.addWidget(self.online_btn)
        self.mode_hint = QLabel("")
        self.mode_hint.setObjectName("hintLabel")
        self.mode_hint.setWordWrap(True)
        mode_row.addWidget(self.mode_hint, 1)
        outer.addLayout(mode_row)

        body = QHBoxLayout()
        body.setSpacing(12)
        outer.addLayout(body, 1)
        left = MainCard()
        left.setMinimumWidth(430)
        right = MainCard()
        body.addWidget(left, 3)
        body.addWidget(right, 2)

        left.body.addWidget(section_label("画面描述"))
        self.prompt_edit = QPlainTextEdit()
        self.prompt_edit.setPlaceholderText(
            "描述画面主体、场景、构图、光线与风格，例如：a cozy wooden cabin in a snowy pine forest, soft morning light, highly detailed（离线 SD1.5 建议使用英文提示词）"
        )
        self.prompt_edit.setFixedHeight(112)
        self.prompt_edit.textChanged.connect(self.refresh_actions)
        left.body.addWidget(self.prompt_edit)

        left.body.addWidget(section_label("负向提示词（离线生效）"))
        self.negative_edit = QPlainTextEdit()
        self.negative_edit.setPlaceholderText("不希望出现的内容，例如：lowres, blurry, bad anatomy, extra fingers, watermark, text")
        self.negative_edit.setFixedHeight(58)
        left.body.addWidget(self.negative_edit)

        left.body.addWidget(section_label("生成参数"))
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(6)

        grid.addWidget(QLabel("模型"), 0, 0)
        self.model_combo = QComboBox()
        self.model_combo.addItem("SD1.5 文生图基础模型（离线）", "sd15-base")
        grid.addWidget(self.model_combo, 0, 1, 1, 3)
        self.model_manage_btn = QPushButton("管理模型…")
        self.model_manage_btn.setObjectName("secondaryBtn")
        self.model_manage_btn.setToolTip("打开模型选择与下载弹窗，下载或校验离线文生图模型")
        self.model_manage_btn.clicked.connect(self._manage_offline_model)
        grid.addWidget(self.model_manage_btn, 0, 4)

        grid.addWidget(QLabel("画面比例"), 1, 0)
        self.size_combo = QComboBox()
        grid.addWidget(self.size_combo, 1, 1)
        grid.addWidget(QLabel("生成张数"), 1, 2)
        self.count_spin = QSpinBox()
        self.count_spin.setRange(1, 4)
        self.count_spin.setValue(1)
        grid.addWidget(self.count_spin, 1, 3)

        grid.addWidget(QLabel("采样步数"), 2, 0)
        self.steps_spin = QSpinBox()
        self.steps_spin.setRange(1, 60)
        self.steps_spin.setValue(text2img.DEFAULT_LCM_STEPS)
        grid.addWidget(self.steps_spin, 2, 1)
        grid.addWidget(QLabel("CFG"), 2, 2)
        self.cfg_spin = QDoubleSpinBox()
        self.cfg_spin.setRange(1.0, 20.0)
        self.cfg_spin.setSingleStep(0.5)
        self.cfg_spin.setValue(text2img.DEFAULT_LCM_CFG)
        grid.addWidget(self.cfg_spin, 2, 3)

        grid.addWidget(QLabel("种子"), 3, 0)
        self.seed_spin = QSpinBox()
        self.seed_spin.setRange(-1, 2_147_483_647)
        self.seed_spin.setValue(-1)
        self.seed_spin.setToolTip("-1 表示每次随机；固定种子便于复现结果")
        grid.addWidget(self.seed_spin, 3, 1)
        left.body.addLayout(grid)

        lcm_row = QHBoxLayout()
        self.lcm_check = QCheckBox("启用 LCM-LoRA 加速（4–8 步）")
        self.lcm_check.setToolTip("需要先下载约 128 MB 的 LCM-LoRA 加速包；未下载时会在下载后自动启用")
        self.lcm_check.toggled.connect(self._on_lcm_toggled)
        self.lcm_btn = QPushButton("下载 / 检查 LCM 加速包…")
        self.lcm_btn.setObjectName("secondaryBtn")
        self.lcm_btn.clicked.connect(self._manage_lcm)
        lcm_row.addWidget(self.lcm_check)
        lcm_row.addStretch(1)
        lcm_row.addWidget(self.lcm_btn)
        left.body.addLayout(lcm_row)

        # 可选外部后端：stable-diffusion.cpp（GGUF / 低显存 / CPU）
        self.external_row = QHBoxLayout()
        self.external_row.setSpacing(6)
        self.external_check = QCheckBox("使用外部 stable-diffusion.cpp")
        self.external_check.setToolTip("需要先在「模型部署」页配置 sd.exe，并在此选择本地 GGUF/ckpt 模型文件；不走内置 SD1.5 下载与 safety_checker。")
        self.external_check.toggled.connect(lambda _c: self.refresh_actions())
        self.external_model_edit = QLineEdit(str(QSettings("JingYing", "JingYingWorkbench").value("backends/sdCppModel", "") or ""))
        self.external_model_edit.setPlaceholderText("外部模型文件路径（.gguf / .ckpt / .safetensors）")
        self.external_model_edit.setToolTip("stable-diffusion.cpp 使用的本地模型文件；应用不会自动下载它")
        self.external_browse_btn = QPushButton("选择模型…")
        self.external_browse_btn.setObjectName("secondaryBtn")
        self.external_browse_btn.clicked.connect(self._choose_external_model)
        self.external_row.addWidget(self.external_check)
        self.external_row.addWidget(self.external_model_edit, 1)
        self.external_row.addWidget(self.external_browse_btn)
        left.body.addLayout(self.external_row)

        self.param_hint = QLabel("")
        self.param_hint.setObjectName("hintLabel")
        self.param_hint.setWordWrap(True)
        left.body.addWidget(self.param_hint)

        action_row = QHBoxLayout()
        self.generate_btn = QPushButton("开始生成图片")
        self.generate_btn.setObjectName("primaryBtn")
        self.generate_btn.setProperty("primary", True)
        self.generate_btn.clicked.connect(self._on_generate)
        action_row.addWidget(self.generate_btn)
        action_row.addStretch(1)
        left.body.addLayout(action_row)

        self.progress_bar = self.make_progress_bar()
        left.body.addWidget(self.progress_bar)
        left.body.addLayout(self.make_status_area())
        left.body.addStretch(1)

        right.body.addWidget(section_label("生成结果"))
        self.preview_label = QLabel("尚未生成图片。\n生成完成后会在这里预览，并支持打开所在位置。")
        self.preview_label.setObjectName("infoLabel")
        self.preview_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview_label.setWordWrap(True)
        self.preview_label.setMinimumHeight(250)
        right.body.addWidget(self.preview_label, 1)

        preview_actions = QHBoxLayout()
        self.open_btn = QPushButton("打开所在位置")
        self.open_btn.setObjectName("secondaryBtn")
        self.open_btn.clicked.connect(self._open_latest)
        self.regen_btn = QPushButton("重新生成")
        self.regen_btn.setObjectName("secondaryBtn")
        self.regen_btn.clicked.connect(self._on_generate)
        preview_actions.addWidget(self.open_btn)
        preview_actions.addWidget(self.regen_btn)
        preview_actions.addStretch(1)
        right.body.addLayout(preview_actions)

        right.body.addWidget(section_label("生成历史"))
        self.history_list = QListWidget()
        self.history_list.setToolTip("双击历史记录可重新预览")
        self.history_list.itemDoubleClicked.connect(self._on_history_activated)
        right.body.addWidget(self.history_list, 1)

    # ---------------- 模式与参数 ----------------
    def _apply_mode(self, mode: str) -> None:
        self.mode = mode if mode in ("offline", "online") else "offline"
        offline = self.mode == "offline"
        self.offline_btn.setChecked(offline)
        self.online_btn.setChecked(not offline)
        if offline:
            self.mode_hint.setText("离线本地：本机显卡推理，不产生云端费用；模型按需下载。")
            _set_combo_items(self.size_combo, list(text2img.OFFLINE_IMAGE_SIZES.keys()), "1:1（512×512）")
            self.model_combo.setVisible(True)
            self.model_manage_btn.setVisible(True)
            self._refresh_offline_model_combo()
            self.lcm_check.setVisible(True)
            self.lcm_btn.setVisible(True)
            self.external_check.setVisible(True)
            self.external_model_edit.setVisible(True)
            self.external_browse_btn.setVisible(True)
            self._sync_lcm_state(reset_defaults=False)
            self.steps_spin.setEnabled(True)
            self.cfg_spin.setEnabled(True)
            self.param_hint.setText(
                "离线首版 SD1.5（FP16，约 2.1 GB）+ 可选 LCM-LoRA；6GB 显存自动启用 CPU offload，生成结束释放显存。"
                "提示词建议英文，单张 512×512 通常 10–60 秒。"
            )
        else:
            self.mode_hint.setText("在线云端：调用已配置的 Provider，按量计费；首次生成前会确认费用。")
            _set_combo_items(self.size_combo, list(text2img.ONLINE_IMAGE_SIZES.keys()), "1:1（1024×1024）")
            self.model_combo.setVisible(True)
            self.model_manage_btn.setVisible(False)
            self._refresh_online_model_combo()
            self.lcm_check.setVisible(False)
            self.lcm_btn.setVisible(False)
            self.external_check.setVisible(False)
            self.external_model_edit.setVisible(False)
            self.external_browse_btn.setVisible(False)
            self.steps_spin.setEnabled(False)
            self.cfg_spin.setEnabled(False)
            self.param_hint.setText(
                "在线模式将提示词、尺寸与张数提交给所选 Provider；Seedream / OpenAI 兼容接口按服务商规则计费。"
            )
        self.refresh_actions()

    def _refresh_offline_model_combo(self) -> None:
        self.model_combo.blockSignals(True)
        self.model_combo.clear()
        st = model_status("sd15-base", deep=False)
        tag = "已就绪" if st["ok"] else "未下载"
        self.model_combo.addItem(f"SD1.5 文生图基础模型（{tag} · {format_gb(st['size'])}）", "sd15-base")
        self.model_combo.blockSignals(False)

    def _refresh_online_model_combo(self) -> None:
        try:
            cfg = api_settings.load_service_config("image")
            preset = api_settings.get_provider("image", cfg.get("provider", "volcengine_ark"))
            label = f"{preset['name']} · {cfg.get('model') or '未设置模型'}"
            if preset.get("reserved"):
                label += "（预留，未接通）"
            self.model_combo.blockSignals(True)
            self.model_combo.clear()
            self.model_combo.addItem(label, cfg.get("provider", "volcengine_ark"))
            self.model_combo.blockSignals(False)
        except Exception as exc:  # noqa: BLE001
            self.model_combo.blockSignals(True)
            self.model_combo.clear()
            self.model_combo.addItem(f"读取配置失败：{exc}", "")
            self.model_combo.blockSignals(False)

    def _sync_lcm_state(self, reset_defaults: bool = False) -> None:
        lcm_ok = text2img.lcm_available()
        self.lcm_check.setEnabled(lcm_ok)
        if not lcm_ok:
            self.lcm_check.blockSignals(True)
            self.lcm_check.setChecked(False)
            self.lcm_check.blockSignals(False)
            self.lcm_check.setText("LCM-LoRA 未下载（点击右侧按钮下载后可用）")
            self.lcm_btn.setText("下载 LCM 加速包…")
            if reset_defaults or self.steps_spin.value() == text2img.DEFAULT_LCM_STEPS:
                self.steps_spin.setValue(text2img.DEFAULT_OFFLINE_STEPS)
                self.cfg_spin.setValue(text2img.DEFAULT_OFFLINE_CFG)
            return
        self.lcm_check.blockSignals(True)
        self.lcm_check.setChecked(True)
        self.lcm_check.blockSignals(False)
        self.lcm_check.setText("启用 LCM-LoRA 加速（4–8 步，已就绪）")
        self.lcm_btn.setText("已就绪（点击检查）")
        if reset_defaults or (self.steps_spin.value() == text2img.DEFAULT_OFFLINE_STEPS and self.cfg_spin.value() >= 6.0):
            self.steps_spin.setValue(text2img.DEFAULT_LCM_STEPS)
            self.cfg_spin.setValue(text2img.DEFAULT_LCM_CFG)

    def _on_lcm_toggled(self, checked: bool) -> None:
        self.steps_spin.setValue(text2img.DEFAULT_LCM_STEPS if checked else text2img.DEFAULT_OFFLINE_STEPS)
        self.cfg_spin.setValue(text2img.DEFAULT_LCM_CFG if checked else text2img.DEFAULT_OFFLINE_CFG)

    def on_page_shown(self) -> None:
        if self.mode == "online":
            self._refresh_online_model_combo()
        else:
            self._refresh_offline_model_combo()
            self._sync_lcm_state(reset_defaults=False)

    def _manage_offline_model(self) -> None:
        if self._busy:
            return
        key = ensure_model_ready(self, "text2img", force_dialog=True)
        self._refresh_offline_model_combo()
        if key:
            self._set_status("离线文生图基础模型已就绪，可以开始生成。")

    def _manage_lcm(self) -> None:
        if self._busy:
            return
        if text2img.lcm_available():
            self._sync_lcm_state(reset_defaults=False)
            self._set_status("LCM-LoRA 加速包已就绪，可勾选启用 4–8 步加速。")
            return
        key = ensure_model_ready(self, "accelerator", force_dialog=True)
        self._sync_lcm_state(reset_defaults=True)
        if key:
            self._set_status("LCM-LoRA 已下载并启用，采样步数与 CFG 已切换到加速默认值。")

    def _choose_external_model(self) -> None:
        cur = self.external_model_edit.text().strip()
        start = str(Path(cur).parent) if cur else str(Path.home())
        path, _ = QFileDialog.getOpenFileName(
            self, "选择 stable-diffusion.cpp 模型文件", start,
            "模型文件 (*.gguf *.ckpt *.safetensors *.bin);;所有文件 (*)",
        )
        if path:
            self.external_model_edit.setText(path)
            QSettings("JingYing", "JingYingWorkbench").setValue("backends/sdCppModel", path)

    def current_params(self) -> dict:
        size_label = self.size_combo.currentText()
        seed = int(self.seed_spin.value())
        return {
            "mode": self.mode,
            "prompt": self.prompt_edit.toPlainText().strip(),
            "negative_prompt": self.negative_edit.toPlainText().strip(),
            "size_label": size_label,
            "count": int(self.count_spin.value()),
            "steps": int(self.steps_spin.value()),
            "guidance": float(self.cfg_spin.value()),
            "seed": seed if seed >= 0 else None,
            "use_lcm": bool(self.lcm_check.isChecked()),
            "external_backend": bool(self.mode == "offline" and self.external_check.isChecked()),
            "external_model": self.external_model_edit.text().strip(),
        }

    # ---------------- 生成 ----------------
    def _on_generate(self) -> None:
        if self._busy:
            return
        params = self.current_params()
        if not params["prompt"]:
            self._set_status("请先输入画面描述（提示词）。")
            QMessageBox.information(self, "缺少提示词", "请先输入画面描述（提示词）再生成。")
            return
        if params["mode"] == "offline":
            if params.get("external_backend"):
                try:
                    sd_cpp.resolve_sd_cpp_executable()
                except Exception as exc:  # noqa: BLE001
                    QMessageBox.information(self, "外部后端未配置", f"{exc}\n\n请先到「模型部署」页选择 sd.exe 路径并保存。")
                    return
                if not params.get("external_model") or not Path(params["external_model"]).is_file():
                    QMessageBox.information(self, "缺少外部模型", "请先选择 stable-diffusion.cpp 使用的本地模型文件（.gguf / .ckpt 等）。")
                    return
                self._start_job(params)
                return
            key = ensure_model_ready(self, "text2img")
            if not key:
                self._set_status("已取消：离线文生图基础模型尚未下载。")
                return
            self._start_job(params)
        else:
            cfg = api_settings.load_service_config("image")
            ok, msg = text2img.online_image_ready(cfg)
            if not ok:
                self._set_status(msg)
                QMessageBox.information(
                    self,
                    "在线文生图服务未配置",
                    f"{msg}\n\n请到「API 与 MCP」页的「文生图服务」中配置 Provider、Base URL、模型 ID 与 API Key。",
                )
                return
            if not self._fee_confirmed:
                preset = api_settings.get_provider("image", cfg.get("provider", "volcengine_ark"))
                answer = QMessageBox.question(
                    self,
                    "确认在线生成费用",
                    f"即将调用「{preset['name']}」在线生成 {params['count']} 张图片（模型：{cfg.get('model')}）。\n\n"
                    "在线生成按服务商规则计费，可能产生费用。确认继续本次会话的在线生成吗？",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                )
                if answer != QMessageBox.StandardButton.Yes:
                    self._set_status("已取消在线生成（未确认费用）。")
                    return
                self._fee_confirmed = True
            self._start_job(params, cfg=cfg)

    def _start_job(self, params: dict, cfg: dict | None = None) -> None:
        def job(progress, cancel):
            if cancel.is_set():
                raise CancelledError("已取消")
            on_prog = wrap_progress(progress)
            if params["mode"] == "offline":
                if params.get("external_backend"):
                    width, height = text2img.OFFLINE_IMAGE_SIZES.get(params["size_label"], (512, 512))
                    out_dir = text2img.image_output_dir()
                    paths: list[str] = []
                    t0 = time.perf_counter()
                    for idx in range(max(1, int(params["count"]))):
                        if cancel.is_set():
                            raise CancelledError("已取消")
                        progress(int(90 * idx / max(1, int(params["count"]))), f"外部后端生成第 {idx + 1}/{params['count']} 张…")
                        seed = (params["seed"] + idx) if params["seed"] is not None else None
                        res = sd_cpp.generate_image(
                            params["prompt"],
                            model=params["external_model"],
                            output_dir=out_dir,
                            negative_prompt=params["negative_prompt"],
                            width=width, height=height, steps=params["steps"], seed=seed,
                            cancel_event=cancel,
                        )
                        paths.extend(res.get("paths", []))
                    elapsed = round(time.perf_counter() - t0, 1)
                    return {
                        "paths": paths, "seed": params["seed"], "width": width, "height": height,
                        "steps": params["steps"], "seconds": elapsed, "mode": "external_sd_cpp",
                        "backend": "stable-diffusion.cpp", "content_review": "prompt_rule",
                    }
                return text2img.generate_local_images(
                    params["prompt"],
                    negative_prompt=params["negative_prompt"],
                    ratio=params["size_label"],
                    count=params["count"],
                    steps=params["steps"],
                    guidance=params["guidance"],
                    seed=params["seed"],
                    use_lcm=params["use_lcm"],
                    progress_cb=on_prog,
                    cancel_event=cancel,
                )
            online_size = text2img.ONLINE_IMAGE_SIZES.get(params["size_label"], "1024x1024")
            return text2img.generate_online_images(
                params["prompt"],
                negative_prompt=params["negative_prompt"],
                size=online_size,
                count=params["count"],
                seed=params["seed"],
                progress_cb=on_prog,
                cancel_event=cancel,
                config=cfg,
            )

        def done(result: dict) -> None:
            paths = [str(p) for p in result.get("paths", []) if p]
            self._latest_paths = paths
            if paths:
                self._show_preview(paths[0])
            mode_label = {"offline": "离线", "external_sd_cpp": "外部 sd.cpp 后端"}.get(result.get("mode"), "在线")
            detail = f"{mode_label} · {result.get('seconds', 0)} 秒 · 种子 {result.get('seed')}"
            if result.get("width"):
                detail += f" · {result.get('width')}×{result.get('height')} · {result.get('steps')} 步"
            self._add_history(result, detail)
            self._set_status(f"图片已保存（{len(paths)} 张）：{', '.join(paths)}")
            self.refresh_actions()

        self.start_job(job, done)

    def _show_preview(self, path: str) -> None:
        pm = QPixmap(path)
        if pm.isNull():
            self.preview_label.setPixmap(QPixmap())
            self.preview_label.setText(f"已生成：{Path(path).name}\n（无法预览该图片格式，可打开所在位置查看）")
            return
        target_w = max(260, self.preview_label.width() - 16)
        target_h = max(220, self.preview_label.height() - 16)
        scaled = pm.scaled(
            target_w, target_h,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self.preview_label.setText("")
        self.preview_label.setPixmap(scaled)

    def _add_history(self, result: dict, detail: str) -> None:
        paths = [str(p) for p in result.get("paths", []) if p]
        if not paths:
            return
        ts = time.strftime("%H:%M:%S")
        names = Path(paths[0]).name + (f" 等 {len(paths)} 张" if len(paths) > 1 else "")
        item = QListWidgetItem(f"{ts} · {names}\n{detail}")
        item.setData(Qt.ItemDataRole.UserRole, paths)
        item.setToolTip("\n".join(paths))
        pm = QPixmap(paths[0])
        if not pm.isNull():
            item.setIcon(pm.scaled(48, 48, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        self.history_list.insertItem(0, item)

    def _on_history_activated(self, item: QListWidgetItem) -> None:
        paths = item.data(Qt.ItemDataRole.UserRole) or []
        if isinstance(paths, list) and paths:
            self._latest_paths = [str(p) for p in paths]
            self._show_preview(self._latest_paths[0])
            self.refresh_actions()

    def _open_latest(self) -> None:
        if self._latest_paths and os.path.exists(self._latest_paths[0]):
            try:
                open_in_explorer(self._latest_paths[0])
            except Exception as exc:  # noqa: BLE001
                self._set_status(f"打开位置失败：{exc}")

    # ---------------- 状态 ----------------
    def controls_for_busy(self) -> list:
        return [
            self.offline_btn, self.online_btn, self.prompt_edit, self.negative_edit,
            self.model_combo, self.model_manage_btn, self.size_combo, self.count_spin,
            self.steps_spin, self.cfg_spin, self.seed_spin, self.lcm_check, self.lcm_btn,
            self.external_check, self.external_model_edit, self.external_browse_btn,
            self.generate_btn,
        ]

    def refresh_actions(self) -> None:
        busy = getattr(self, "_busy", False)
        has_img = bool(self._latest_paths) and any(os.path.exists(p) for p in self._latest_paths)
        if hasattr(self, "open_btn"):
            self.open_btn.setEnabled(has_img and not busy)
            self.regen_btn.setEnabled(not busy and bool(self.prompt_edit.toPlainText().strip()))
        if hasattr(self, "generate_btn"):
            self.generate_btn.setEnabled(not busy)
        offline = self.mode == "offline"
        if hasattr(self, "model_manage_btn"):
            self.model_manage_btn.setEnabled(not busy and offline)
        if hasattr(self, "lcm_btn"):
            self.lcm_btn.setEnabled(not busy and offline)
            self.lcm_check.setEnabled(not busy and offline and text2img.lcm_available())
        if hasattr(self, "external_check"):
            self.external_check.setEnabled(not busy and offline)
            self.external_model_edit.setEnabled(not busy and offline and self.external_check.isChecked())
            self.external_browse_btn.setEnabled(not busy and offline and self.external_check.isChecked())