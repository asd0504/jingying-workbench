"""视频生成页：离线 Wan 2.1 文生视频与在线火山方舟 Seedance 双模式。"""

from __future__ import annotations

import os
import time
from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from app.engines import api_settings, video_gen
from app.engines.common import CancelledError
from app.engines.model_manager import format_gb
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


class VideoGenPage(BaseTaskPage):
    """豆包 Seedance 风格排版：左侧提示词与参数，右侧结果预览与任务历史。"""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.mode = "offline"
        self._latest_path = ""
        self._last_result: dict | None = None
        self._last_params: dict = {}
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
                "视频生成",
                "在线 / 离线双模式：离线本地使用 Wan 2.1 T2V-1.3B（首版仅文生视频，480p · 5 秒 · 16fps · 无声）；"
                "在线使用火山方舟 Seedance，并预留其他 Provider。模型不随安装包分发，仅在首次生成且未就绪时引导下载。",
            )[0]
        )

        mode_row = QHBoxLayout()
        self.mode_group = QButtonGroup(self)
        self.mode_group.setExclusive(True)
        self.offline_btn = QPushButton("离线本地（Wan 2.1）")
        self.offline_btn.setObjectName("toolBtn")
        self.offline_btn.setCheckable(True)
        self.online_btn = QPushButton("在线云端（Seedance）")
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
            "描述主体、动作、场景、镜头运动与光线，例如：清晨薄雾中的竹林小径，镜头缓慢向前推进…（离线模型建议使用英文提示词）"
        )
        self.prompt_edit.setFixedHeight(112)
        self.prompt_edit.textChanged.connect(self.refresh_actions)
        left.body.addWidget(self.prompt_edit)

        left.body.addWidget(section_label("负向提示词（离线生效）"))
        self.negative_edit = QPlainTextEdit()
        self.negative_edit.setPlaceholderText("不希望出现的画面元素，例如：模糊、抖动、畸形手指、文字水印")
        self.negative_edit.setFixedHeight(58)
        left.body.addWidget(self.negative_edit)

        left.body.addWidget(section_label("生成参数"))
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(6)

        grid.addWidget(QLabel("模型"), 0, 0)
        self.model_combo = QComboBox()
        self.model_combo.addItem("Wan 2.1 T2V-1.3B（离线）", "wan21-t2v-1.3b")
        self.model_combo.setToolTip("安装包不包含权重；未下载时点击生成会弹出模型选择与下载窗口")
        grid.addWidget(self.model_combo, 0, 1, 1, 3)
        self.model_manage_btn = QPushButton("管理模型…")
        self.model_manage_btn.setObjectName("secondaryBtn")
        self.model_manage_btn.setToolTip("打开模型选择与下载弹窗，下载或校验离线视频模型")
        self.model_manage_btn.clicked.connect(self._manage_offline_model)
        grid.addWidget(self.model_manage_btn, 0, 4)

        grid.addWidget(QLabel("画幅比例"), 1, 0)
        self.ratio_combo = QComboBox()
        grid.addWidget(self.ratio_combo, 1, 1)
        grid.addWidget(QLabel("分辨率"), 1, 2)
        self.resolution_combo = QComboBox()
        grid.addWidget(self.resolution_combo, 1, 3, 1, 2)

        grid.addWidget(QLabel("时长"), 2, 0)
        self.duration_combo = QComboBox()
        self.duration_combo.addItem("5 秒", 5)
        grid.addWidget(self.duration_combo, 2, 1)
        self.duration_spin = QSpinBox()
        self.duration_spin.setRange(*video_gen.ONLINE_DURATION_RANGE)
        self.duration_spin.setValue(5)
        self.duration_spin.setSuffix(" 秒")
        grid.addWidget(self.duration_spin, 2, 1)
        grid.addWidget(QLabel("帧率"), 2, 2)
        self.fps_combo = QComboBox()
        grid.addWidget(self.fps_combo, 2, 3)

        grid.addWidget(QLabel("步数"), 3, 0)
        self.steps_spin = QSpinBox()
        self.steps_spin.setRange(5, 60)
        self.steps_spin.setValue(video_gen.DEFAULT_STEPS)
        grid.addWidget(self.steps_spin, 3, 1)
        grid.addWidget(QLabel("CFG"), 3, 2)
        self.cfg_spin = QDoubleSpinBox()
        self.cfg_spin.setRange(1.0, 15.0)
        self.cfg_spin.setSingleStep(0.5)
        self.cfg_spin.setValue(video_gen.DEFAULT_GUIDANCE)
        grid.addWidget(self.cfg_spin, 3, 3, 1, 2)

        grid.addWidget(QLabel("种子"), 4, 0)
        self.seed_spin = QSpinBox()
        self.seed_spin.setRange(-1, 2_147_483_647)
        self.seed_spin.setValue(-1)
        self.seed_spin.setToolTip("-1 表示每次随机；固定种子便于复现结果")
        grid.addWidget(self.seed_spin, 4, 1)
        self.audio_check = QCheckBox("生成声音（在线部分模型支持）")
        grid.addWidget(self.audio_check, 4, 2, 1, 3)
        left.body.addLayout(grid)

        self.param_hint = QLabel("")
        self.param_hint.setObjectName("hintLabel")
        self.param_hint.setWordWrap(True)
        left.body.addWidget(self.param_hint)

        action_row = QHBoxLayout()
        self.generate_btn = QPushButton("开始生成视频")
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

        # 右侧：结果预览与历史
        right.body.addWidget(section_label("生成结果"))
        self.preview_label = QLabel("尚未生成视频。\n生成完成后可在这里播放并打开所在位置。")
        self.preview_label.setObjectName("infoLabel")
        self.preview_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview_label.setWordWrap(True)
        self.preview_label.setMinimumHeight(150)
        self.preview_label.setFrameShape(QFrame.Shape.Box)
        right.body.addWidget(self.preview_label)

        preview_actions = QHBoxLayout()
        self.play_btn = QPushButton("播放视频")
        self.play_btn.setObjectName("secondaryBtn")
        self.play_btn.clicked.connect(self._play_latest)
        self.open_btn = QPushButton("打开所在位置")
        self.open_btn.setObjectName("secondaryBtn")
        self.open_btn.clicked.connect(self._open_latest)
        self.regen_btn = QPushButton("重新生成")
        self.regen_btn.setObjectName("secondaryBtn")
        self.regen_btn.clicked.connect(self._on_generate)
        preview_actions.addWidget(self.play_btn)
        preview_actions.addWidget(self.open_btn)
        preview_actions.addWidget(self.regen_btn)
        right.body.addLayout(preview_actions)

        right.body.addWidget(section_label("任务历史"))
        self.history_list = QListWidget()
        self.history_list.setToolTip("双击历史记录可播放对应视频")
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
            _set_combo_items(self.ratio_combo, list(video_gen.OFFLINE_RATIOS.keys()), "16:9")
            _set_combo_items(self.resolution_combo, ["480p"], "480p")
            self.duration_combo.setVisible(True)
            self.duration_spin.setVisible(False)
            _set_combo_items(self.fps_combo, ["16 fps"], "16 fps")
            self.audio_check.setVisible(False)
            self.model_combo.setVisible(True)
            self.model_manage_btn.setVisible(True)
            self.steps_spin.setEnabled(True)
            self.cfg_spin.setEnabled(True)
            vram = "6GB 显存会启用逐层 offload，耗时可能较长（约 5–20 分钟）；"
            self.param_hint.setText(
                f"离线首版仅 Wan 2.1 文生视频（480p / 5 秒 / 16fps / 无声）。{vram}生成前会确认模型已就绪，生成结束后自动释放显存。"
            )
        else:
            self.mode_hint.setText("在线云端：调用已配置的 Provider，按量计费；首次生成前会确认费用。")
            _set_combo_items(self.ratio_combo, list(video_gen.ONLINE_RATIOS), "16:9")
            _set_combo_items(self.resolution_combo, list(video_gen.ONLINE_RESOLUTIONS), "720p")
            self.duration_combo.setVisible(False)
            self.duration_spin.setVisible(True)
            _set_combo_items(self.fps_combo, ["24 fps"], "24 fps")
            self.audio_check.setVisible(True)
            self.model_combo.setVisible(True)
            self.model_manage_btn.setVisible(False)
            self.steps_spin.setEnabled(False)
            self.cfg_spin.setEnabled(False)
            self._refresh_online_model_combo()
            self.param_hint.setText(
                "在线模式参数（比例 / 时长 4–30 秒 / 分辨率 / 声音）会提交给所选 Provider；取消只停止本地等待，云端任务可能继续计费。"
            )
        self.refresh_actions()

    def _refresh_online_model_combo(self) -> None:
        try:
            cfg = api_settings.load_service_config("video")
            preset = api_settings.get_provider("video", cfg.get("provider", "volcengine_ark"))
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

    def on_page_shown(self) -> None:
        if self.mode == "online":
            self._refresh_online_model_combo()

    def _manage_offline_model(self) -> None:
        if self._busy:
            return
        key = ensure_model_ready(self, "video", force_dialog=True)
        if key:
            self._set_status("离线视频模型已就绪，可以开始生成。")

    def current_params(self) -> dict:
        ratio = self.ratio_combo.currentText() or "16:9"
        try:
            resolution = self.resolution_combo.currentText() or ("480p" if self.mode == "offline" else "720p")
        except Exception:  # noqa: BLE001
            resolution = "480p"
        fps = 16 if self.mode == "offline" else 24
        duration = 5 if self.mode == "offline" else int(self.duration_spin.value())
        seed = int(self.seed_spin.value())
        return {
            "mode": self.mode,
            "prompt": self.prompt_edit.toPlainText().strip(),
            "negative_prompt": self.negative_edit.toPlainText().strip(),
            "ratio": ratio,
            "resolution": resolution,
            "duration": duration,
            "fps": fps,
            "audio": bool(self.audio_check.isChecked() and self.mode == "online"),
            "steps": int(self.steps_spin.value()),
            "guidance": float(self.cfg_spin.value()),
            "seed": seed if seed >= 0 else None,
        }

    # ---------------- 生成 ----------------
    def _on_generate(self) -> None:
        if self._busy:
            return
        params = self.current_params()
        if not params["prompt"]:
            self._set_status("请先输入画面描述（提示词）。")
            QMessageBox.information(self, "缺少提示词", "请先输入视频画面描述（提示词）再生成。")
            return
        if params["mode"] == "offline":
            key = ensure_model_ready(self, "video")
            if not key:
                self._set_status("已取消：离线视频模型尚未下载。")
                return
            self._last_params = params
            self._start_job(params)
        else:
            cfg = api_settings.load_service_config("video")
            ok, msg = video_gen.online_video_ready(cfg)
            if not ok:
                self._set_status(msg)
                QMessageBox.information(
                    self,
                    "在线视频服务未配置",
                    f"{msg}\n\n请到「API 与 MCP」页的「视频生成服务」中配置 Provider、Base URL、模型 ID 与 API Key。",
                )
                return
            if not self._fee_confirmed:
                preset = api_settings.get_provider("video", cfg.get("provider", "volcengine_ark"))
                answer = QMessageBox.question(
                    self,
                    "确认在线生成费用",
                    f"即将调用「{preset['name']}」在线生成视频（模型：{cfg.get('model')}）。\n\n"
                    "在线生成按服务商规则计费，可能产生费用；取消本地等待后云端任务仍可能继续计费。\n"
                    "确认继续本次会话的在线生成吗？",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                )
                if answer != QMessageBox.StandardButton.Yes:
                    self._set_status("已取消在线生成（未确认费用）。")
                    return
                self._fee_confirmed = True
            self._last_params = params
            self._start_job(params, cfg=cfg)

    def _start_job(self, params: dict, cfg: dict | None = None) -> None:
        def job(progress, cancel):
            if cancel.is_set():
                raise CancelledError("已取消")
            on_prog = wrap_progress(progress)
            if params["mode"] == "offline":
                return video_gen.generate_local_video(
                    params["prompt"],
                    negative_prompt=params["negative_prompt"],
                    ratio=params["ratio"],
                    resolution=params["resolution"],
                    duration=params["duration"],
                    fps=params["fps"],
                    steps=params["steps"],
                    guidance=params["guidance"],
                    seed=params["seed"],
                    progress_cb=on_prog,
                    cancel_event=cancel,
                )
            return video_gen.generate_online_video(
                params["prompt"],
                negative_prompt=params["negative_prompt"],
                ratio=params["ratio"],
                resolution=params["resolution"],
                duration=params["duration"],
                fps=params["fps"],
                audio=params["audio"],
                seed=params["seed"],
                progress_cb=on_prog,
                cancel_event=cancel,
                config=cfg,
            )

        def done(result: dict) -> None:
            self._last_result = result
            path = str(result.get("path") or "")
            self._latest_path = path
            name = Path(path).name if path else "（无输出路径）"
            if result.get("mode") == "offline":
                meta = f"{result.get('width')}×{result.get('height')} · {result.get('fps')}fps · {result.get('frames')} 帧 · 种子 {result.get('seed')}"
            else:
                meta = f"{result.get('ratio')} · {result.get('resolution')} · {result.get('duration')} 秒 · {result.get('fps')}fps"
            self.preview_label.setText(f"✓ 生成完成\n{name}\n{meta}\n耗时 {result.get('seconds', 0)} 秒")
            self._add_history(result)
            self._set_status(f"视频已保存：{path}")
            self.refresh_actions()

        self.start_job(job, done)

    def _add_history(self, result: dict) -> None:
        path = str(result.get("path") or "")
        mode_label = "离线" if result.get("mode") == "offline" else "在线"
        ts = time.strftime("%H:%M:%S")
        item = QListWidgetItem(f"[{mode_label}] {ts} · {Path(path).name}")
        item.setData(Qt.ItemDataRole.UserRole, path)
        item.setToolTip(path)
        self.history_list.insertItem(0, item)

    def _on_history_activated(self, item: QListWidgetItem) -> None:
        path = str(item.data(Qt.ItemDataRole.UserRole) or "")
        if path:
            self._play_path(path)

    def _play_latest(self) -> None:
        if self._latest_path:
            self._play_path(self._latest_path)

    def _play_path(self, path: str) -> None:
        if not os.path.exists(path):
            self._set_status("文件不存在，可能已被移动或删除。")
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    def _open_latest(self) -> None:
        if self._latest_path and os.path.exists(self._latest_path):
            try:
                open_in_explorer(self._latest_path)
            except Exception as exc:  # noqa: BLE001
                self._set_status(f"打开位置失败：{exc}")

    # ---------------- 状态 ----------------
    def controls_for_busy(self) -> list:
        return [
            self.offline_btn, self.online_btn, self.prompt_edit, self.negative_edit,
            self.model_combo, self.model_manage_btn, self.ratio_combo, self.resolution_combo,
            self.duration_combo, self.duration_spin, self.fps_combo, self.steps_spin,
            self.cfg_spin, self.seed_spin, self.audio_check, self.generate_btn,
        ]

    def refresh_actions(self) -> None:
        busy = getattr(self, "_busy", False)
        has_video = bool(self._latest_path) and os.path.exists(self._latest_path)
        if hasattr(self, "play_btn"):
            self.play_btn.setEnabled(has_video and not busy)
            self.open_btn.setEnabled(has_video and not busy)
            self.regen_btn.setEnabled(not busy and bool(self.prompt_edit.toPlainText().strip()))
        if hasattr(self, "generate_btn"):
            self.generate_btn.setEnabled(not busy)
        offline = self.mode == "offline"
        if hasattr(self, "model_manage_btn"):
            self.model_manage_btn.setEnabled(not busy and offline)