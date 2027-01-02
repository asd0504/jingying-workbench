"""设置与模型页：显卡档位 / 按需模型下载 / 模型目录 / 临时目录 / 诊断 / 应用内更新。"""

from __future__ import annotations

import os
import platform
import shutil
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QSettings, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from app.engines.model_manager import (
    download_model,
    format_gb,
    model_path,
    model_status_all,
    models_dir,
    outfit_model_key,
    set_outfit_model,
)
from app.runtime.paths import PROJECT_ROOT, local_appdata_dir, set_saved_model_dir
from app.ui.pages.shared import (
    BaseTaskPage,
    MainCard,
    SideCard,
    header_block,
    open_in_explorer,
    section_label,
)
from app.ui.prefs import APP, ORG, SETTINGS_KEY_TEMP
from app.ui.recent import recent_files

MODEL_BLOCKS = [
    (
        "lama",
        "LaMa 去水印模型",
        "图片 / 视频去水印（局部补全），约 197 MB。必装基础模型，不会自动下载。",
        "去水印",
    ),
    (
        "sd15-inpaint",
        "SD1.5 Inpainting（AI 换装默认底座）",
        "仅用于 AI 生成图的服装局部重绘，FP16 共 13 个文件，约 2.0 GB。",
        "AI 换装",
    ),
    (
        "lcm-lora-sdv1-5",
        "LCM-LoRA 加速包（可选）",
        "安装后 SD1.5 / RealisticVision 换装自动启用 4–8 步加速，约 128 MB；低显存档推荐。",
        "低显存加速",
    ),
    (
        "realisticvision-inpaint",
        "RealisticVision V5.1 写实换装包（可选）",
        "写实向 SD1.5 Inpainting，约 2.0 GB；中/高档可选，在设置页切换为换装模型。",
        "写实换装",
    ),
    (
        "sdxl-inpaint",
        "SDXL Inpainting 高质包（可选，实验性）",
        "约 6.9 GB；仅 ≥8GB 显存（如 RTX 5060 桌面端/5060 Laptop）可用，开启 CPU offload，速度较慢。",
        "高质换装",
    ),
    (
        "sd15-base",
        "SD1.5 文生图基础模型（离线文生图 + 内容审查）",
        "标准 4 通道 UNet，FP16 约 2.7 GB；含模型本体 safety_checker（约 580 MB）用于生成内容审查；搭配可选 LCM-LoRA 可 4–8 步出图。",
        "文生图 / 内容审查",
    ),
    (
        "wan21-t2v-1.3b",
        "Wan 2.1 T2V-1.3B 文生视频模型（离线视频生成）",
        "官方 Diffusers fp32 分片，约 26.9 GiB（含 T5 编码器）；6GB 显存靠逐层 offload 运行，耗时较长。",
        "视频生成",
    ),
    (
        "real-esrgan-x4plus",
        "Real-ESRGAN x4plus（AI 超分 · 通用写实）",
        "单文件约 64 MiB，BSD-3-Clause；细节与纹理增强更明显，4GB 显存自动使用小分块与 FP16，速度慢于 x4v3。",
        "AI 超分",
    ),
    (
        "real-esrgan-x4v3",
        "Real-ESRGAN x4v3（AI 超分 · 轻量快速）",
        "单文件约 4.7 MiB，BSD-3-Clause；通用轻量超分，速度快、显存占用低，适合 4–6GB 显存与批量处理。",
        "AI 超分",
    ),
    (
        "rapidocr-v4",
        "RapidOCR PP-OCRv4（OCR 自动选区 / 隐私打码）",
        "3 个 ONNX 模型约 16.2 MB，Apache-2.0；用于自动识别文字水印候选框与手机号/证件号等敏感文字，CPU 运行。",
        "OCR / 隐私打码",
    ),
    (
        "yunet-face",
        "YuNet 人脸检测与关键点（隐私打码 / 人脸增强）",
        "单文件约 227 KB，Apache-2.0（OpenCV Zoo）；用于隐私打码人脸检测和 CodeFormer 对齐，CPU 运行，按需下载。",
        "隐私打码 / 人脸增强",
    ),
    (
        "codeformer-v010",
        "CodeFormer v0.1.0（授权人脸增强 · 实验）",
        "单文件约 359 MiB，NTU S-Lab License 1.0，仅允许非商用研究/个人使用；用于已授权老照片或低清人脸增强，不是马赛克还原。",
        "人脸增强（非商用）",
    ),
]

UPDATER_SETTINGS_KEY_URL = "updateManifestUrl"
UPDATER_SETTINGS_KEY_AUTO = "updateAutoCheck"
UPDATER_SETTINGS_KEY_LAST = "updateLastCheck"


class SettingsPage(BaseTaskPage):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._download_key: str | None = None
        self._status_labels: dict[str, QLabel] = {}
        self._path_labels: dict[str, QLabel] = {}
        self._security_labels: dict[str, QLabel] = {}
        self._action_buttons: list[QPushButton] = []
        self._update_result: dict | None = None
        self._build_ui()
        self._init_shortcut_controls()
        self.refresh_model_status(deep=False)
        self._refresh_profile_section()
        self._refresh_outfit_selector()
        self._refresh_update_controls()
        self._refresh_github_state()
        if getattr(sys, "frozen", False):
            QTimer.singleShot(2500, self.maybe_auto_check)

    # ---------------- 快捷键（v0.16.0） ----------------
    def _shortcut_manager(self):
        win = self.window()
        return getattr(win, "shortcut_manager", None)

    def _init_shortcut_controls(self) -> None:
        mgr = self._shortcut_manager()
        if mgr is not None:
            try:
                mgr.changed.connect(self._sync_shortcut_controls)
            except Exception:  # noqa: BLE001
                pass
        self._sync_shortcut_controls()

    def _sync_shortcut_controls(self) -> None:
        mgr = self._shortcut_manager()
        enabled = True if mgr is None else bool(mgr.enabled)
        self.shortcuts_enabled_check.blockSignals(True)
        self.shortcuts_enabled_check.setChecked(enabled)
        self.shortcuts_enabled_check.blockSignals(False)
        self.shortcuts_manage_btn.setEnabled(mgr is not None)
        self.shortcuts_hint.setText(
            "按 F1 可随时打开「快捷键一览」。默认已为全局与各页主操作绑定快捷键；"
            "支持按动作改键、冲突检测与恢复默认。单键（R / B / E）在输入框聚焦时不会抢字。"
            + ("" if enabled else " 当前快捷键已关闭，按钮与页面功能不受影响。")
        )

    def _on_shortcuts_toggled(self, checked: bool) -> None:
        mgr = self._shortcut_manager()
        if mgr is not None:
            mgr.set_enabled(bool(checked))

    def _on_open_shortcuts(self) -> None:
        mgr = self._shortcut_manager()
        if mgr is None:
            return
        win = self.window()
        if hasattr(win, "_open_shortcuts_dialog"):
            win._open_shortcuts_dialog()
            return
        from app.ui.shortcut_dialog import ShortcutDialog

        dlg = getattr(self, "_shortcut_dialog", None)
        if dlg is not None:
            try:
                if dlg.isVisible():
                    dlg.raise_()
                    dlg.activateWindow()
                    return
            except RuntimeError:
                self._shortcut_dialog = None
        dlg = ShortcutDialog(mgr, self)
        self._shortcut_dialog = dlg
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    def on_page_shown(self) -> None:
        self._sync_shortcut_controls()

    # ---------------- UI ----------------
    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(22, 16, 22, 16)
        outer.setSpacing(12)
        outer.addWidget(
            header_block(
                "设置与模型",
                "管理显卡档位、按需下载本地模型（不默认下载）、模型目录、临时目录、运行诊断与应用内更新；素材与模型处理均在本机完成。",
            )[0]
        )

        # 整页使用单一纵向滚动区，左右卡片上下排列，避免窄窗口固定双栏造成文字裁切/重叠
        body = QVBoxLayout()
        body.setSpacing(14)
        outer.addLayout(body, 1)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        wrap = QWidget()
        wrap.setObjectName("scrollBody")
        col = QVBoxLayout(wrap)
        col.setContentsMargins(0, 0, 6, 6)
        col.setSpacing(14)
        scroll.setWidget(wrap)
        body.addWidget(scroll, 1)
        left = MainCard()
        col.addWidget(left)

        # 显卡档位与换装模型选择
        left.body.addWidget(section_label("显卡档位与换装模型"))
        self.gpu_profile_label = QLabel("")
        self.gpu_profile_label.setObjectName("infoLabel")
        self.gpu_profile_label.setWordWrap(True)
        self.gpu_profile_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        left.body.addWidget(self.gpu_profile_label)

        prof_row = QHBoxLayout()
        prof_row.setSpacing(8)
        prof_row.addWidget(QLabel("档位覆盖"))
        self.gpu_profile_combo = QComboBox()
        self.gpu_profile_combo.setToolTip("默认按实际显存自动分档；也可手动覆盖（OOM 时引擎仍会自动降分辨率）")
        for label, value in [
            ("自动（按显卡检测）", "auto"),
            ("4GB 档（≤ 4.5 GB）", "v4"),
            ("6GB 档（5–7.5 GB）", "v6"),
            ("8GB 档（7.5–10.5 GB）", "v8"),
            ("12GB 档（10.5–13.5 GB）", "v12"),
            ("16GB 档（13.5–20 GB）", "v16"),
            ("24GB+ 档（> 20 GB）", "v24"),
            ("低档（旧版兼容）", "low"),
            ("中档（旧版兼容）", "mid"),
            ("高档（旧版兼容）", "high"),
        ]:
            self.gpu_profile_combo.addItem(label, value)
        self.gpu_profile_combo.currentIndexChanged.connect(self._on_profile_changed)
        prof_row.addWidget(self.gpu_profile_combo, 1)
        left.body.addLayout(prof_row)

        outfit_row = QHBoxLayout()
        outfit_row.setSpacing(8)
        outfit_row.addWidget(QLabel("AI 换装模型"))
        self.outfit_combo = QComboBox()
        self.outfit_combo.setToolTip("切换前需要先下载对应模型包；只记录选择，不会自动下载")
        for label, value in [
            ("SD1.5 Inpainting（默认，约 2.0 GB）", "sd15-inpaint"),
            ("RealisticVision V5.1 写实（约 2.0 GB）", "realisticvision-inpaint"),
            ("SDXL Inpainting 高质（约 6.9 GB，仅 ≥8GB 显存）", "sdxl-inpaint"),
        ]:
            self.outfit_combo.addItem(label, value)
        self.outfit_combo.currentIndexChanged.connect(self._on_outfit_changed)
        outfit_row.addWidget(self.outfit_combo, 1)
        left.body.addLayout(outfit_row)
        self.outfit_hint = QLabel("")
        self.outfit_hint.setObjectName("hintLabel")
        self.outfit_hint.setWordWrap(True)
        left.body.addWidget(self.outfit_hint)
        left.body.addWidget(self._divider())

        # 快捷键（v0.16.0）
        left.body.addWidget(section_label("快捷键"))
        self.shortcuts_enabled_check = QCheckBox("启用全局与页面快捷键")
        self.shortcuts_enabled_check.setToolTip("关闭后所有快捷键暂不生效（F1 一览、页面跳转与各页主操作快捷键均暂停），按钮与页面功能不受影响")
        self.shortcuts_enabled_check.setChecked(True)
        self.shortcuts_enabled_check.toggled.connect(self._on_shortcuts_toggled)
        left.body.addWidget(self.shortcuts_enabled_check)
        shortcut_row = QHBoxLayout()
        shortcut_row.setSpacing(8)
        self.shortcuts_manage_btn = QPushButton("快捷键一览 / 自定义…")
        self.shortcuts_manage_btn.setToolTip("查看全部快捷键，选中动作后可修改按键（含冲突检测）并恢复默认")
        self.shortcuts_manage_btn.clicked.connect(self._on_open_shortcuts)
        shortcut_row.addWidget(self.shortcuts_manage_btn)
        shortcut_row.addStretch(1)
        left.body.addLayout(shortcut_row)
        self.shortcuts_hint = QLabel("")
        self.shortcuts_hint.setObjectName("hintLabel")
        self.shortcuts_hint.setWordWrap(True)
        left.body.addWidget(self.shortcuts_hint)
        left.body.addWidget(self._divider())

        # 模型权重
        left.body.addWidget(section_label("模型权重（按需下载，不随安装包分发）"))
        self.model_hint = QLabel(
            "模型不会在安装或启动时自动下载：由你在下方按需选择并点击下载。"
            "「校验 / 修复」会校验本地文件（有 SHA256 的做强校验），缺失或损坏的自动补齐；"
            "已通过校验的文件不会重复下载。"
        )
        self.model_hint.setObjectName("hintLabel")
        self.model_hint.setWordWrap(True)
        left.body.addWidget(self.model_hint)

        sec_row = QHBoxLayout()
        sec_row.setSpacing(8)
        self.security_all_btn = QPushButton("安全审查全部模型（深度）")
        self.security_all_btn.setToolTip("逐一检查来源白名单、许可证、清单路径、SHA256、safetensors 头部与 pickle 危险操作码")
        self.security_all_btn.clicked.connect(self._run_security_audit_all)
        sec_row.addWidget(self.security_all_btn)
        sec_row.addStretch(1)
        left.body.addLayout(sec_row)
        self.security_summary_label = QLabel(
            "安全审查说明：模型仅允许来自 hf-mirror / huggingface / modelscope 白名单 HTTPS 源；"
            "下载前必须确认许可证，下载与使用前会校验文件大小/SHA256，并静态扫描权重格式，不执行模型脚本。"
        )
        self.security_summary_label.setObjectName("hintLabel")
        self.security_summary_label.setWordWrap(True)
        self.security_summary_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        left.body.addWidget(self.security_summary_label)
        self._action_buttons.append(self.security_all_btn)

        dir_row = QHBoxLayout()
        dir_row.setSpacing(8)
        dir_row.addWidget(QLabel("模型目录"))
        self.model_dir_edit = QLineEdit(str(models_dir()))
        self.model_dir_edit.setToolTip(
            "冻结版默认 %LOCALAPPDATA%\\JingYing\\models；可改到空间充足的磁盘（如 J:\\JingYing\\models）。"
            "应用内更新不会触碰模型目录。"
        )
        self.temp_pick_btn = None  # placeholder, overwritten below
        self.model_dir_pick_btn = QPushButton("选择…")
        self.model_dir_pick_btn.clicked.connect(self._pick_model_dir)
        self.model_dir_save_btn = QPushButton("保存")
        self.model_dir_save_btn.clicked.connect(self._on_save_model_dir)
        dir_row.addWidget(self.model_dir_edit, 1)
        dir_row.addWidget(self.model_dir_pick_btn)
        dir_row.addWidget(self.model_dir_save_btn)
        left.body.addLayout(dir_row)
        dir_hint = QLabel(
            f"默认目录：{local_appdata_dir() / 'models'}（安装版）；源码运行默认：{PROJECT_ROOT / 'models'}。"
            "更换目录后需重新下载或把已有模型文件放入该目录。"
        )
        dir_hint.setObjectName("hintLabel")
        dir_hint.setWordWrap(True)
        left.body.addWidget(dir_hint)

        for key, title, desc, required_by in MODEL_BLOCKS:
            self._add_model_block(left, key=key, title=title, desc=desc, required_by=required_by)
        left.body.addStretch(1)

        # 右侧栏（自适应宽度，跟随整页滚动，不再固定 390px）
        side = SideCard(width=None)
        col.addWidget(side)
        side.body.addWidget(section_label("运行环境"))
        self.env_label = QLabel("")
        self.env_label.setObjectName("infoLabel")
        self.env_label.setWordWrap(True)
        self.env_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        side.body.addWidget(self.env_label)
        self._refresh_env_label()

        side.body.addSpacing(4)
        side.body.addWidget(section_label("临时目录"))
        self.temp_edit = QLineEdit(self.current_temp_dir())
        self.temp_edit.setCursorPosition(0)
        self.temp_edit.setToolTip(f"当前临时目录：{self.current_temp_dir()}\n批量和中间文件使用此目录；建议放在空间充足的磁盘（如 J 盘）")
        temp_row = QHBoxLayout()
        temp_row.setSpacing(8)
        self.temp_pick_btn = QPushButton("选择…")
        self.temp_pick_btn.clicked.connect(self._pick_temp_dir)
        self.temp_save_btn = QPushButton("保存")
        self.temp_save_btn.clicked.connect(self._on_save_temp_dir)
        temp_row.addWidget(self.temp_edit, 1)
        temp_row.addWidget(self.temp_pick_btn)
        temp_row.addWidget(self.temp_save_btn)
        side.body.addLayout(temp_row)
        temp_hint = QLabel("保存后当前会话立即生效，并在下次启动时自动应用。")
        temp_hint.setObjectName("hintLabel")
        temp_hint.setWordWrap(True)
        side.body.addWidget(temp_hint)

        side.body.addSpacing(4)
        side.body.addWidget(section_label("软件更新"))
        self.update_url_edit = QLineEdit(self._saved_update_url())
        self.update_url_edit.setPlaceholderText("https://…/latest.json、本地路径，或 github:owner/repo")
        self.update_url_edit.setToolTip(
            "通用方案：可配置任意 HTTPS 更新清单、本机/内网 latest.json，或 github:owner/repo（读取 Release 中的 latest.json）。"
        )
        side.body.addWidget(self.update_url_edit)
        upd_row = QHBoxLayout()
        upd_row.setSpacing(8)
        self.update_save_btn = QPushButton("保存地址")
        self.update_save_btn.clicked.connect(self._on_save_update_url)
        self.update_check_btn = QPushButton("检查更新")
        self.update_check_btn.setObjectName("primaryBtn")
        self.update_check_btn.clicked.connect(lambda: self._on_check_update(False))
        upd_row.addWidget(self.update_save_btn)
        upd_row.addWidget(self.update_check_btn)
        side.body.addLayout(upd_row)
        self.update_auto_check = QCheckBox("启动后每 24 小时自动检查更新（仅安装版）")
        self.update_auto_check.setChecked(self._saved_update_auto())
        self.update_auto_check.toggled.connect(self._on_update_auto_toggled)
        side.body.addWidget(self.update_auto_check)
        self.update_status_label = QLabel("尚未检查更新。更新只替换程序文件，不会改动模型目录与 outputs。")
        self.update_status_label.setObjectName("hintLabel")
        self.update_status_label.setWordWrap(True)
        self.update_status_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        side.body.addWidget(self.update_status_label)
        self.update_install_btn = QPushButton("下载并安装更新")
        self.update_install_btn.setObjectName("secondaryBtn")
        self.update_install_btn.setEnabled(False)
        self.update_install_btn.clicked.connect(self._on_install_update)
        side.body.addWidget(self.update_install_btn)

        side.body.addSpacing(4)
        side.body.addWidget(section_label("GitHub 接入"))
        self.github_client_id_edit = QLineEdit("")
        self.github_client_id_edit.setPlaceholderText("GitHub OAuth App Client ID（Device Flow 不需要 secret）")
        side.body.addWidget(self.github_client_id_edit)
        self.github_repo_edit = QLineEdit("")
        self.github_repo_edit.setPlaceholderText("owner/repo（例如 yourname/jingying-releases）")
        side.body.addWidget(self.github_repo_edit)
        gh_row = QHBoxLayout()
        gh_row.setSpacing(6)
        self.github_login_btn = QPushButton("登录 GitHub")
        self.github_login_btn.setObjectName("primaryBtn")
        self.github_login_btn.clicked.connect(self._on_github_login)
        self.github_check_btn = QPushButton("检查 Releases")
        self.github_check_btn.clicked.connect(self._on_github_check)
        gh_row.addWidget(self.github_login_btn)
        gh_row.addWidget(self.github_check_btn)
        side.body.addLayout(gh_row)
        gh_row2 = QHBoxLayout()
        gh_row2.setSpacing(6)
        self.github_use_btn = QPushButton("设为更新源")
        self.github_use_btn.clicked.connect(self._on_github_use_release)
        self.github_clear_btn = QPushButton("退出登录")
        self.github_clear_btn.setObjectName("dangerBtn")
        self.github_clear_btn.clicked.connect(self._on_github_clear)
        gh_row2.addWidget(self.github_use_btn)
        gh_row2.addWidget(self.github_clear_btn)
        side.body.addLayout(gh_row2)
        self.github_status_label = QLabel("GitHub 未登录。Device Flow 只需在浏览器输入验证码，Token 保存到 Windows 凭据管理器。")
        self.github_status_label.setObjectName("hintLabel")
        self.github_status_label.setWordWrap(True)
        self.github_status_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        side.body.addWidget(self.github_status_label)
        self._github_release: dict | None = None

        side.body.addSpacing(4)
        side.body.addWidget(section_label("存储与缓存"))
        from app.runtime import housekeeping as _hk

        self.storage_label = QLabel(_hk.storage_summary_text())
        self.storage_label.setObjectName("hintLabel")
        self.storage_label.setWordWrap(True)
        self.storage_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        side.body.addWidget(self.storage_label)
        self.cleanup_cache_btn = QPushButton("清理旧更新与残留缓存")
        self.cleanup_cache_btn.setToolTip("只清理 %LOCALAPPDATA%\\JingYing 下的旧更新暂存、旧备份与模型目录中未完成的 .part 分片；不删除已安装模型")
        self.cleanup_cache_btn.clicked.connect(self._on_cleanup_cache)
        side.body.addWidget(self.cleanup_cache_btn)

        side.body.addSpacing(4)
        side.body.addWidget(section_label("诊断与日志"))
        diag_row = QHBoxLayout()
        diag_row.setSpacing(8)
        self.diag_btn = QPushButton("导出诊断信息")
        self.diag_btn.setObjectName("secondaryBtn")
        self.diag_btn.clicked.connect(self._on_export_diagnostics)
        self.open_diag_dir_btn = QPushButton("打开诊断目录")
        self.open_diag_dir_btn.clicked.connect(self._open_diag_dir)
        diag_row.addWidget(self.diag_btn)
        diag_row.addWidget(self.open_diag_dir_btn)
        side.body.addLayout(diag_row)
        self.diag_label = QLabel("导出的文本包含版本、系统、GPU 档位、FFmpeg、模型状态、磁盘空间、更新配置与最近文件。")
        self.diag_label.setObjectName("hintLabel")
        self.diag_label.setWordWrap(True)
        self.diag_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        side.body.addWidget(self.diag_label)

        side.body.addSpacing(4)
        self.progress_bar = self.make_progress_bar()
        side.body.addWidget(self.progress_bar)
        side.body.addLayout(self.make_status_area())
        self._set_status("模型由你按需下载；不会自动安装大型权重。")
        side.body.addStretch(1)

        self._action_buttons.extend(
            [
                self.diag_btn,
                self.open_diag_dir_btn,
                self.temp_pick_btn,
                self.temp_save_btn,
                self.model_dir_pick_btn,
                self.model_dir_save_btn,
                self.update_save_btn,
                self.update_check_btn,
                self.update_install_btn,
                self.cleanup_cache_btn,
                self.github_login_btn,
                self.github_check_btn,
                self.github_use_btn,
                self.github_clear_btn,
            ]
        )

    def _add_model_block(self, parent_layout, *, key: str, title: str, desc: str, required_by: str) -> None:
        box = QWidget()
        lay = QVBoxLayout(box)
        lay.setContentsMargins(0, 8, 0, 8)
        lay.setSpacing(4)
        title_lbl = QLabel(title)
        title_lbl.setObjectName("sectionTitle")
        desc_lbl = QLabel(desc)
        desc_lbl.setObjectName("hintLabel")
        desc_lbl.setWordWrap(True)
        status = QLabel("检查中…")
        status.setObjectName("infoLabel")
        status.setWordWrap(True)
        status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        sec_lbl = QLabel("安全审查：检查中…")
        sec_lbl.setObjectName("hintLabel")
        sec_lbl.setWordWrap(True)
        sec_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        path_lbl = QLabel("")
        path_lbl.setObjectName("statusLabel")
        path_lbl.setWordWrap(True)
        path_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        check_btn = QPushButton("下载 / 校验")
        check_btn.setObjectName("primaryBtn")
        check_btn.setToolTip(f"按需下载并校验文件（{required_by}需要）；已通过校验的文件会跳过")
        check_btn.clicked.connect(lambda checked=False, k=key: self._run_model_job(k, force=False))
        redownload_btn = QPushButton("删除后重新下载")
        redownload_btn.setToolTip("忽略本地已有文件，重新下载并覆盖该模型")
        redownload_btn.clicked.connect(lambda checked=False, k=key: self._run_model_job(k, force=True))
        open_btn = QPushButton("打开位置")
        open_btn.clicked.connect(lambda checked=False, k=key: self._open_model_location(k))
        security_btn = QPushButton("安全审查")
        security_btn.setToolTip("对该模型执行深度安全审查（SHA256、safetensors 头校验、pickle 操作码扫描）")
        security_btn.clicked.connect(lambda checked=False, k=key: self._run_security_audit(k))
        btn_row.addWidget(check_btn)
        btn_row.addWidget(redownload_btn)
        btn_row.addWidget(security_btn)
        btn_row.addWidget(open_btn)
        btn_row.addStretch(1)
        lay.addWidget(title_lbl)
        lay.addWidget(desc_lbl)
        lay.addWidget(status)
        lay.addWidget(sec_lbl)
        lay.addWidget(path_lbl)
        lay.addLayout(btn_row)
        parent_layout.body.addWidget(box)
        parent_layout.body.addWidget(self._divider())
        self._status_labels[key] = status
        self._path_labels[key] = path_lbl
        self._security_labels[key] = sec_lbl
        self._action_buttons.extend([check_btn, redownload_btn, security_btn, open_btn])

    def _divider(self) -> QWidget:
        line = QWidget()
        line.setFixedHeight(1)
        line.setObjectName("divider")
        line.setStyleSheet("background: transparent;")
        return line

    def controls_for_busy(self) -> list:
        return list(self._action_buttons)

    # ---------------- 设置项读写 ----------------
    def current_temp_dir(self) -> str:
        return os.environ.get("TMP") or tempfile.gettempdir()

    def _saved_update_url(self) -> str:
        env = os.environ.get("JINGYING_UPDATE_URL", "").strip()
        if env:
            return env
        return str(QSettings(ORG, APP).value(UPDATER_SETTINGS_KEY_URL, "") or "").strip()

    def _saved_update_auto(self) -> bool:
        val = QSettings(ORG, APP).value(UPDATER_SETTINGS_KEY_AUTO, False)
        return str(val).strip().lower() in ("1", "true", "yes", "on")

    def update_source(self) -> str:
        return self.update_url_edit.text().strip() or os.environ.get("JINGYING_UPDATE_URL", "").strip()

    # ---------------- 显卡档位 / 换装模型 ----------------
    def _refresh_profile_section(self) -> None:
        from app.runtime.gpu_profile import active_profile

        p = active_profile()
        lines = [
            f"当前设备：{p['name']} · {p['vram_gb']:.1f} GB" + ("（CUDA）" if p["cuda"] else "（CPU）"),
            f"显存档位：{p.get('vram_label', '4GB 档')}（{p.get('vram_range', p.get('tier_range', ''))}） · 引擎档位：{p['tier_label']}档（{p['tier_range']}）",
            f"参数：LaMa 长边 {p['lama_max_side']} · 换装 {p['outfit_max_side']}px / {p['outfit_steps']} 步",
            "说明：" + "；".join(p["notes"][-2:]),
        ]
        rec = "、".join(p["recommended_models"])
        lines.append(f"内置推荐模型包：{rec}")
        cat = p.get("recommended_catalog", {})
        if cat:
            lines.append(f"{p.get('vram_label', '')}目录推荐：图像 {' / '.join(cat.get('image', [])[:2])} · 视频 {' / '.join(cat.get('video', [])[:2])} · 对话 {' / '.join(cat.get('chat', [])[:2])}")
        if not p.get("supports_sdxl"):
            lines.append("SDXL 高质包：当前设备不满足（需要 CUDA 且 ≥8GB 显存），不建议下载。")
        self.gpu_profile_label.setText("\n".join(lines))
        idx = self.gpu_profile_combo.findData(p.get("override", "auto"))
        if idx >= 0:
            self.gpu_profile_combo.blockSignals(True)
            self.gpu_profile_combo.setCurrentIndex(idx)
            self.gpu_profile_combo.blockSignals(False)

    def _on_profile_changed(self, index: int) -> None:
        value = self.gpu_profile_combo.itemData(index) or "auto"
        from app.runtime.gpu_profile import refresh_lama_profile, set_profile_override

        set_profile_override(value)
        refresh_lama_profile()
        self._refresh_profile_section()
        self.refresh_model_status(deep=False)
        self._refresh_outfit_selector()
        try:
            self.outfit_page_defaults_changed()
        except Exception:  # noqa: BLE001
            pass
        self._set_status("显卡档位已更新，下次推理立即生效（已加载的换装模型会自动按新档位重载）。")

    def outfit_page_defaults_changed(self) -> None:
        """通知 AI 换装页刷新默认步数/状态（若主窗口存在）。"""
        win = self.window()
        page = getattr(win, "outfit_page", None)
        if page is not None and hasattr(page, "on_page_shown"):
            page._apply_profile_defaults()  # noqa: SLF001
            page._refresh_model_status()  # noqa: SLF001

    def _refresh_outfit_selector(self) -> None:
        key = outfit_model_key()
        idx = self.outfit_combo.findData(key)
        if idx >= 0:
            self.outfit_combo.blockSignals(True)
            self.outfit_combo.setCurrentIndex(idx)
            self.outfit_combo.blockSignals(False)
        statuses = {s["key"]: s for s in model_status_all(deep=False)}
        st = statuses.get(key, {})
        if st.get("ok"):
            self.outfit_hint.setText(f"当前换装模型：{st.get('name', key)}（已就绪）。")
        else:
            self.outfit_hint.setText(
                f"当前换装模型：{st.get('name', key)}（未下载）。可在下方对应模型块点击「下载 / 校验」；不会自动下载。"
            )

    def _on_outfit_changed(self, index: int) -> None:
        key = self.outfit_combo.itemData(index) or "sd15-inpaint"
        if key == outfit_model_key():
            return
        if key == "sdxl-inpaint":
            from app.runtime.gpu_profile import active_profile

            if not active_profile().get("supports_sdxl"):
                QMessageBox.warning(
                    self,
                    "显存不足",
                    "SDXL Inpainting 需要 CUDA 且显存 ≥ 8GB；当前显卡档位不满足，已保持原模型。",
                )
                self._refresh_outfit_selector()
                return
        set_outfit_model(key)
        self._refresh_outfit_selector()
        self.refresh_model_status(deep=False)
        self.outfit_page_defaults_changed()
        self._set_status("换装模型已切换；若尚未下载对应模型包，请先点击「下载 / 校验」。")

    # ---------------- 模型目录 / 模型状态 ----------------
    def set_model_dir(self, path: str | os.PathLike[str]) -> str:
        p = Path(path).expanduser()
        p.mkdir(parents=True, exist_ok=True)
        resolved = str(p.resolve())
        os.environ["JINGYING_MODEL_DIR"] = resolved
        set_saved_model_dir(resolved)
        self.model_dir_edit.setText(resolved)
        self.refresh_model_status(deep=False)
        return resolved

    def _pick_model_dir(self) -> None:
        folder = QFileDialog.getExistingDirectory(
            self, "选择模型目录", self.model_dir_edit.text().strip() or str(models_dir())
        )
        if folder:
            self.model_dir_edit.setText(folder)

    def _on_save_model_dir(self) -> None:
        path = self.model_dir_edit.text().strip()
        if not path:
            self._set_status("模型目录不能为空。")
            return
        try:
            saved = self.set_model_dir(path)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "模型目录不可用", str(exc))
            return
        self._set_status(f"模型目录已保存：{saved}（更新不会触碰该目录）")

    def _refresh_env_label(self) -> None:
        from app import __version__

        try:
            from app.runtime.ffmpeg import find_ffmpeg
            from app.runtime.gpu_profile import profile_summary

            summary = profile_summary()
            ffmpeg_path = find_ffmpeg()
        except Exception as exc:  # noqa: BLE001
            summary = f"探测失败：{exc}"
            ffmpeg_path = "未找到"
        self.env_label.setText(
            f"净影工作台 v{__version__}\n"
            f"Python {sys.version.split()[0]} · {platform.system()} {platform.release()}\n"
            f"{summary}\n"
            f"FFmpeg：{ffmpeg_path}\n"
            f"模型目录：{models_dir()}\n"
            f"当前换装模型：{outfit_model_key()}"
        )

    def refresh_model_status(self, deep: bool = False) -> list[dict]:
        statuses = model_status_all(deep=deep)
        by_key = {s["key"]: s for s in statuses}
        active_outfit = outfit_model_key()
        for key, status in by_key.items():
            lbl = self._status_labels.get(key)
            path_lbl = self._path_labels.get(key)
            if lbl is not None:
                if status["ok"]:
                    mark = "✓ 已就绪"
                elif status.get("optional") and key != active_outfit:
                    mark = "○ 未安装（可选，按需下载）"
                else:
                    mark = "✗ 需要处理"
                lbl.setText(f"{mark} · {status['detail']}")
            if path_lbl is not None:
                size_text = f"完整大小约 {format_gb(status['size'])}"
                extra = " · 当前换装底座" if key == active_outfit else ""
                path_lbl.setText(f"{size_text}{extra} · 路径：{status['path']}")
            sec_lbl = self._security_labels.get(key)
            if sec_lbl is not None:
                try:
                    from app.engines.model_security import audit_model

                    sec = audit_model(key, deep=False)
                    mark = {"passed": "✓ 通过", "warning": "⚠ 有提示", "blocked": "✗ 未通过"}.get(
                        sec.get("verdict", ""), str(sec.get("verdict", ""))
                    )
                    sec_lbl.setText(f"安全审查：{mark}（点击「安全审查」执行完整 SHA256 与静态扫描）")
                except Exception as exc:  # noqa: BLE001
                    sec_lbl.setText(f"安全审查：检查失败：{exc}")
        self._refresh_env_label()
        self._refresh_outfit_selector()
        return statuses

    def _open_model_location(self, key: str) -> None:
        p = model_path(key)
        info_layout_file = key == "lama"
        target = p.parent if info_layout_file else p
        try:
            target.mkdir(parents=True, exist_ok=True)
            open_in_explorer(target)
        except Exception as exc:  # noqa: BLE001
            self._set_status(f"打开位置失败：{exc}")

    def _run_model_job(self, key: str, force: bool = False) -> None:
        if self._busy:
            return
        from scripts.download_models import model_info
        from app.engines.model_security import accept_license, audit_model, license_acknowledged

        self._download_key = key
        info = model_info(key)
        name = info["name"]
        sec = audit_model(key, deep=False)
        if not sec.get("safe"):
            QMessageBox.warning(self, "安全审查未通过", str(sec.get("detail", "")))
            return
        if not license_acknowledged(key):
            ans = QMessageBox.question(
                self,
                "下载前安全确认",
                f"模型：{name}\n许可证：{info.get('license', '见源仓库')}\n"
                f"下载源：仅白名单 HTTPS 镜像（hf-mirror / huggingface / modelscope）\n"
                f"安全审查：{sec.get('detail', '')}\n\n"
                "下载前将校验文件大小与 SHA256，并对权重做静态格式扫描（不执行模型脚本）。是否同意许可证并继续？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if ans != QMessageBox.StandardButton.Yes:
                return
            accept_license(key)

        def job(progress, cancel):
            download_model(
                key,
                force=force,
                progress_cb=lambda pct, total, msg: progress(int(pct), int(total), str(msg)),
                cancel_event=cancel,
            )
            return key

        def done(_result):
            self.refresh_model_status(deep=False)
            self.outfit_page_defaults_changed()
            self._set_status(f"{name} 下载/校验完成，已可离线使用。")

        self.start_job(job, done)

    def _run_security_audit(self, key: str) -> None:
        if self._busy:
            return
        from app.engines.model_security import audit_model, format_audit_report

        name = model_status(key, deep=False).get("name", key)

        def job(progress, _cancel):
            progress(0, 0, f"正在安全审查 {name}…")
            report = audit_model(key, deep=True)
            return report

        def done(report):
            text = format_audit_report(report)
            lbl = self._security_labels.get(key)
            if lbl is not None:
                lbl.setText(text.replace("\n", "；"))
            self._set_status(text.replace("\n", " "))
            QMessageBox.information(self, f"安全审查 · {name}", text)

        self.start_job(job, done)

    def _run_security_audit_all(self) -> None:
        if self._busy:
            return
        from app.engines.model_security import audit_all

        def job(progress, _cancel):
            progress(0, 0, "正在安全审查全部模型（已下载文件会计算 SHA256，可能需要几分钟）…")
            return audit_all(deep=True)

        def done(reports):
            lines: list[str] = []
            for rep in reports:
                mark = {"passed": "✓ 通过", "warning": "⚠ 有提示", "blocked": "✗ 未通过"}.get(
                    rep.get("verdict", ""), str(rep.get("verdict", ""))
                )
                lines.append(f"{rep['name']}：{mark} · {rep['detail']}")
                lbl = self._security_labels.get(rep["key"])
                if lbl is not None:
                    lbl.setText(f"安全审查：{mark} · {rep['detail']}")
            text = "\n".join(lines)
            self.security_summary_label.setText(text)
            self._set_status("已完成全部模型的安全审查。")
            QMessageBox.information(self, "模型安全审查结果", text)

        self.start_job(job, done)

    # ---------------- 应用内更新 ----------------
    def _refresh_update_controls(self) -> None:
        self.update_install_btn.setEnabled(
            bool(self._update_result and self._update_result["info"]["available"])
            and not self._busy
        )

    def _on_save_update_url(self) -> None:
        url = self.update_url_edit.text().strip()
        s = QSettings(ORG, APP)
        s.setValue(UPDATER_SETTINGS_KEY_URL, url)
        s.sync()
        if url:
            os.environ["JINGYING_UPDATE_URL"] = url
        else:
            os.environ.pop("JINGYING_UPDATE_URL", None)
        self.update_status_label.setText(
            "更新清单地址已保存。" if url else "已清空更新清单地址（自动检查不会运行）。"
        )

    def _on_update_auto_toggled(self, checked: bool) -> None:
        s = QSettings(ORG, APP)
        s.setValue(UPDATER_SETTINGS_KEY_AUTO, bool(checked))
        s.sync()

    def install_dir_for_update(self) -> Path:
        if getattr(sys, "frozen", False):
            return Path(sys.executable).resolve().parent
        return PROJECT_ROOT

    def _on_check_update(self, silent: bool = False) -> None:
        if self._busy:
            return
        source = self.update_source()
        if not source:
            msg = "请先填写 HTTPS latest.json 或本机 latest.json 路径并保存。"
            self.update_status_label.setText(msg)
            if not silent:
                self._set_status(msg)
            return
        from app.runtime.updater import check_for_update, load_manifest_from_source, plan_update

        install_dir = self.install_dir_for_update()

        def job(progress, cancel):
            progress(0, 0, "正在读取更新清单…")
            info = check_for_update(source)
            if not info["available"]:
                return {"info": info, "plan": None, "install_dir": str(install_dir)}
            loaded = load_manifest_from_source(source)
            progress(0, 0, "正在比对本机文件（仅计算有差异的文件）…")
            plan = plan_update(info["manifest"], install_dir, loaded)
            return {"info": info, "plan": plan, "install_dir": str(install_dir)}

        def done(result):
            self._update_result = result
            try:
                s = QSettings(ORG, APP)
                s.setValue(UPDATER_SETTINGS_KEY_LAST, str(int(time.time())))
                s.sync()
            except Exception:  # noqa: BLE001
                pass
            info = result["info"]
            if not info["compatible"]:
                msg = (
                    f"发现 v{info['remote_version']}，但最低兼容版本为 {info['min_compatible_version']}；"
                    "当前版本过旧，请下载完整安装包升级。"
                )
            elif not info["newer"]:
                msg = f"当前已是最新版本 v{info['current_version']}（清单版本 v{info['remote_version']}）。"
            elif not info["available"]:
                msg = f"发现 v{info['remote_version']}，但当前不满足更新条件。"
            else:
                plan = result["plan"] or {}
                count = int(plan.get("change_count", 0))
                nbytes = int(plan.get("total_bytes", 0))
                notes = f"\n更新说明：{info['notes']}" if info.get("notes") else ""
                msg = (
                    f"发现新版本 v{info['remote_version']}（当前 v{info['current_version']}）："
                    f"需更新 {count} 个文件（{format_gb(nbytes)}），"
                    f"{plan.get('unchanged', 0)} 个文件一致无需下载。{notes}"
                )
            self.update_status_label.setText(msg)
            self._refresh_update_controls()
            if not silent:
                self._set_status(msg.split("\n")[0])

        self.start_job(job, done)

    def _on_install_update(self) -> None:
        if self._busy or not self._update_result:
            return
        info = self._update_result["info"]
        plan = self._update_result["plan"]
        if not info.get("available") or not plan:
            return
        if not plan.get("changes"):
            self.update_status_label.setText("没有需要下载的差异文件。")
            return
        source = self.update_source()
        from app.runtime.updater import (
            check_for_update,
            download_update,
            load_manifest_from_source,
            schedule_update_install,
        )
        from app.runtime.paths import updates_dir

        version = info["remote_version"]
        staging = updates_dir() / f"v{version}"
        install_dir = Path(self._update_result["install_dir"])
        manifest = info["manifest"]

        def job(progress, cancel):
            loaded = load_manifest_from_source(source)
            # 版本变化时清空旧 staging，避免混入上一版本的残留文件
            old_json = staging / "update.json"
            if old_json.exists():
                try:
                    import json

                    old_ver = json.loads(old_json.read_text(encoding="utf-8")).get("version")
                    if old_ver != version and staging.exists():
                        import shutil as _sh

                        _sh.rmtree(staging, ignore_errors=True)
                except Exception:  # noqa: BLE001
                    pass
            progress(0, max(1, int(plan.get("total_bytes", 1))), "准备下载更新文件…")
            download_update(
                manifest,
                plan,
                loaded,
                staging,
                progress_cb=lambda done_b, total_b, msg: progress(int(done_b), int(total_b), str(msg)),
                cancel_event=cancel,
            )
            return str(staging)

        def done(stage_str):
            stage = Path(stage_str)
            if not getattr(sys, "frozen", False):
                msg = (
                    f"更新已下载并校验到 {stage}（源码运行模式不自动覆盖源码，可手动应用或用于打包验证）。"
                )
                self.update_status_label.setText(msg)
                self._set_status(msg)
                return
            try:
                pid = schedule_update_install(stage, install_dir, manifest, restart=True)
            except Exception as exc:  # noqa: BLE001
                QMessageBox.warning(self, "无法启动更新程序", str(exc))
                self.update_status_label.setText(f"启动更新程序失败：{exc}")
                return
            self.update_status_label.setText(
                f"更新程序已启动（PID {pid}）：应用退出后替换文件，失败自动回滚，成功后自动重启。"
            )
            QMessageBox.information(
                self,
                "即将更新",
                "更新文件已下载并校验完成，应用将关闭以完成更新，随后自动重启。\n"
                "模型目录与 outputs 不会被改动。",
            )
            app = QApplication.instance()
            if app is not None:
                app.quit()

        self.start_job(job, done)

    def maybe_auto_check(self) -> None:
        if not getattr(sys, "frozen", False):
            return
        if self._busy or not self.update_auto_check.isChecked():
            return
        source = self._saved_update_url()
        if not source:
            return
        try:
            last = int(QSettings(ORG, APP).value(UPDATER_SETTINGS_KEY_LAST, 0) or 0)
        except Exception:  # noqa: BLE001
            last = 0
        if int(time.time()) - last < 24 * 3600:
            return
        if self.update_url_edit.text().strip() != source:
            self.update_url_edit.setText(source)
        self._on_check_update(silent=True)

    # ---------------- GitHub 接入 ----------------
    def _refresh_github_state(self) -> None:
        from app.engines import github_integration as gh

        cid = gh.saved_client_id()
        if cid and not self.github_client_id_edit.text().strip():
            self.github_client_id_edit.setText(cid)
        repo = str(QSettings(ORG, APP).value("github/repo", "") or "").strip()
        if not repo and self.update_url_edit.text().strip().startswith("github:"):
            repo = self.update_url_edit.text().strip()[len("github:"):]
        if repo and not self.github_repo_edit.text().strip():
            self.github_repo_edit.setText(repo)
        token = gh.get_token()
        if token:
            try:
                user = gh.get_authenticated_user(token)
                self.github_status_label.setText(
                    f"已登录 GitHub：{user.get('login') or '未知用户'} · Token：{gh.mask_token(token)}"
                )
            except Exception as exc:  # noqa: BLE001
                self.github_status_label.setText(
                    f"已保存 GitHub Token（{gh.mask_token(token)}），但校验失败：{exc}"
                )
        else:
            self.github_status_label.setText(
                "GitHub 未登录。Device Flow 只需在浏览器输入验证码，Token 保存到 Windows 凭据管理器。"
            )

    def _on_github_login(self) -> None:
        if self._busy:
            return
        from app.engines import github_integration as gh

        cid = self.github_client_id_edit.text().strip() or gh.saved_client_id()
        if not cid:
            self.github_status_label.setText("请先填写 GitHub OAuth App Client ID（或设置 JINGYING_GITHUB_CLIENT_ID）。")
            self._set_status("缺少 GitHub Client ID。")
            return
        gh.save_client_id(cid)
        try:
            flow = gh.start_device_flow(cid)
        except Exception as exc:  # noqa: BLE001
            self.github_status_label.setText(f"获取设备码失败：{exc}")
            self._set_status(f"GitHub 登录失败：{exc}")
            return
        code = str(flow.get("user_code", ""))
        uri = str(flow.get("verification_uri") or "https://github.com/login/device")
        try:
            QApplication.clipboard().setText(code)
        except Exception:  # noqa: BLE001
            pass
        QDesktopServices.openUrl(QUrl(uri))
        self.github_status_label.setText(
            f"浏览器已打开 {uri}，请输入验证码：{code}（已复制到剪贴板），正在等待授权…"
        )
        self._set_status("等待 GitHub 浏览器授权…")

        def job(progress, cancel):
            progress(0, 0, "等待 GitHub 授权…")
            return gh.wait_for_token(cid, flow, cancel_event=cancel)

        def done(token):
            ok = gh.save_token(str(token))
            try:
                user = gh.get_authenticated_user(str(token))
                name = user.get("login") or "GitHub 用户"
            except Exception:  # noqa: BLE001
                name = "GitHub 用户"
            suffix = "" if ok else "（Token 未能写入凭据管理器，仅本次会话有效）"
            self.github_status_label.setText(
                f"已登录 GitHub：{name} · Token：{gh.mask_token(str(token))}{suffix}"
            )
            self._set_status("GitHub 登录成功。")

        self.start_job(job, done)

    def _on_github_check(self) -> None:
        if self._busy:
            return
        from app.engines import github_integration as gh

        source = self.github_repo_edit.text().strip() or self.update_url_edit.text().strip()
        if not source:
            self.github_status_label.setText("请先填写 owner/repo 或 github:owner/repo。")
            return
        if not source.startswith("github:") and "/" in source and "github.com" not in source:
            source = "github:" + source
        try:
            owner, repo = gh.parse_repo_source(source)
        except Exception as exc:  # noqa: BLE001
            self.github_status_label.setText(f"仓库格式不正确：{exc}")
            return
        QSettings(ORG, APP).setValue("github/repo", f"{owner}/{repo}")
        QSettings(ORG, APP).sync()

        def job(progress, cancel):
            progress(0, 0, "正在查询 GitHub Releases…")
            return gh.release_summary(f"{owner}/{repo}")

        def done(info):
            self._github_release = info
            notes = (info.get("notes") or "").strip().replace("\n", " ")[:180]
            assets = len(info.get("assets") or [])
            msg = f"仓库 {owner}/{repo} 最新 Release：{info.get('tag') or info.get('version')}（{assets} 个资产）"
            if notes:
                msg += f" · {notes}"
            self.github_status_label.setText(msg)
            self._set_status("GitHub Release 查询完成。")

        self.start_job(job, done)

    def _on_github_use_release(self) -> None:
        from app.engines import github_integration as gh

        source = self.github_repo_edit.text().strip() or self.update_url_edit.text().strip()
        try:
            owner, repo = gh.parse_repo_source(source)
        except Exception as exc:  # noqa: BLE001
            self.github_status_label.setText(f"仓库格式不正确：{exc}")
            return
        url = f"github:{owner}/{repo}"
        self.update_url_edit.setText(url)
        QSettings(ORG, APP).setValue("github/repo", f"{owner}/{repo}")
        QSettings(ORG, APP).sync()
        self._on_save_update_url()
        self.github_status_label.setText(
            f"更新源已设为 {url}：检查更新时会读取该仓库 Release 中的 latest.json。"
        )

    def _on_github_clear(self) -> None:
        from app.engines import github_integration as gh

        gh.clear_token()
        self._github_release = None
        self.github_status_label.setText("已退出 GitHub 登录并清除本地 Token。")
        self._set_status("GitHub Token 已清除。")

    # ---------------- 存储与缓存 ----------------
    def _on_cleanup_cache(self) -> None:
        from app.runtime import housekeeping

        res = housekeeping.cleanup_cache()
        self.storage_label.setText(housekeeping.storage_summary_text())
        msg = f"已清理 {res['removed_count']} 项，释放 {res['freed_text']}（未触碰已安装模型与 outputs）。"
        self._set_status(msg)

    # ---------------- 临时目录 / 诊断 ----------------
    def _pick_temp_dir(self) -> None:
        folder = QFileDialog.getExistingDirectory(
            self, "选择临时目录", self.temp_edit.text().strip() or str(Path.home())
        )
        if folder:
            self.temp_edit.setText(folder)

    def _on_save_temp_dir(self) -> None:
        path = self.temp_edit.text().strip()
        if not path:
            self._set_status("临时目录不能为空。")
            return
        try:
            self.set_temp_dir(path)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "临时目录不可用", str(exc))
            return
        self._set_status(f"临时目录已保存：{path}")

    def set_temp_dir(self, path: str | os.PathLike[str]) -> str:
        p = Path(path).expanduser()
        p.mkdir(parents=True, exist_ok=True)
        resolved = str(p.resolve())
        os.environ["TMP"] = resolved
        os.environ["TEMP"] = resolved
        tempfile.tempdir = resolved
        QSettings(ORG, APP).setValue(SETTINGS_KEY_TEMP, resolved)
        self.temp_edit.setText(resolved)
        return resolved

    def export_diagnostics(self, path: str | os.PathLike[str] | None = None) -> str:
        from app import __version__
        from app.runtime.device import device_summary
        from app.runtime.ffmpeg import find_ffmpeg
        from app.runtime.gpu_profile import active_profile

        if path is None:
            out_dir = PROJECT_ROOT / "outputs" / "diagnostics"
            out_dir.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            p = out_dir / f"jingying_diagnostic_{stamp}.txt"
        else:
            p = Path(path)
            p.parent.mkdir(parents=True, exist_ok=True)
        try:
            ffmpeg_text = find_ffmpeg()
        except Exception as exc:  # noqa: BLE001
            ffmpeg_text = f"未找到（{exc}）"
        prof = active_profile()
        lines = [
            "净影工作台诊断信息",
            f"时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
            f"版本：{__version__}",
            f"系统：{platform.system()} {platform.release()} ({platform.version()})",
            f"Python：{sys.version.split()[0]}（{sys.executable}）",
            f"冻结版：{'是' if getattr(sys, 'frozen', False) else '否'}",
            f"设备：{device_summary()}",
            f"显卡档位：{prof.get('vram_label', '')}（{prof.get('vram_range', '')}，override={prof.get('override', 'auto')}）",
            f"引擎档位：{prof['tier_label']}（{prof['tier_range']}）",
            f"档位参数：LaMa 长边 {prof['lama_max_side']}，换装 {prof['outfit_max_side']}px / {prof['outfit_steps']} 步，SDXL={'可用' if prof.get('supports_sdxl') else '不可用'}",
            f"当前换装模型：{outfit_model_key()}",
            f"FFmpeg：{ffmpeg_text}",
            f"临时目录：{self.current_temp_dir()}",
            f"模型目录：{models_dir()}",
            f"更新清单：{self.update_source() or '未配置'}",
            "GitHub：" + ("已登录" if __import__("app.engines.github_integration", fromlist=["get_token"]).get_token() else "未登录"),
        ]
        try:
            from app.engines import deploy as _deploy
            from app.runtime import housekeeping as _hk

            for be in _deploy.backend_status_all(timeout=0.3):
                lines.append(f"外部后端 [{be['name']}]：{'已就绪' if be.get('installed') else '未配置'} · {be.get('detail', '')}")
            lines.append("存储占用：" + _hk.storage_summary_text().replace("\n", "；"))
        except Exception as exc:  # noqa: BLE001
            lines.append(f"外部后端/存储统计失败：{exc}")
        for status in model_status_all(deep=False):
            lines.append(
                f"模型 [{status['name']}]：{'就绪' if status['ok'] else '未就绪'} · {status['detail']} · {status['path']}"
            )
        for label, target in (("临时目录磁盘", Path(self.current_temp_dir())), ("项目磁盘", PROJECT_ROOT)):
            try:
                usage = shutil.disk_usage(target if target.exists() else target.parent)
                lines.append(f"{label}可用空间：{format_gb(usage.free)} / 总 {format_gb(usage.total)}")
            except Exception as exc:  # noqa: BLE001
                lines.append(f"{label}空间查询失败：{exc}")
        recent = recent_files()
        lines.append("最近文件：" + ("无" if not recent else ""))
        lines.extend(f"  - {item}" for item in recent)
        p.write_text("\n".join(lines) + "\n", encoding="utf-8")
        self.diag_label.setText(f"诊断信息已导出：{p}")
        return str(p)

    def _on_export_diagnostics(self) -> None:
        try:
            saved = self.export_diagnostics()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "导出失败", str(exc))
            return
        self._set_status(f"诊断信息已导出：{saved}")

    def _open_diag_dir(self) -> None:
        out_dir = PROJECT_ROOT / "outputs" / "diagnostics"
        try:
            open_in_explorer(out_dir if out_dir.exists() else out_dir.parent)
        except Exception as exc:  # noqa: BLE001
            self._set_status(f"打开诊断目录失败：{exc}")

    def refresh_actions(self) -> None:
        if hasattr(self, "update_install_btn"):
            self.update_install_btn.setEnabled(
                bool(self._update_result and self._update_result["info"].get("available"))
                and not self._busy
            )