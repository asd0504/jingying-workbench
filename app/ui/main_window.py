"""主窗口：图片 / 视频去水印一体化工作台。"""

from __future__ import annotations

import threading
import time
from pathlib import Path

from PySide6.QtCore import QPoint, QSettings, Qt, Signal
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSlider,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from app.engines.convert import media_kind
from app.engines.doc_clean import SUPPORTED_DOC_SUFFIXES
from app.engines.image_ops import (
    SUPPORTED_IMAGE_SUFFIXES,
    SUPPORTED_VIDEO_SUFFIXES,
    default_output_path,
    load_image,
    save_image,
)
from app.engines.lama import get_lama_engine
from app.engines.video_pipeline import (
    CancelledError,
    VideoOptions,
    inpaint_video_frame,
    process_video,
)
from app.runtime.device import device_summary
from app.runtime.ffmpeg import extract_frame, probe_video
from app.ui.canvas import ImageCanvas
from app.ui.pages.api_page import ApiPage
from app.ui.pages.av_page import AvSplitPage
from app.ui.pages.batch_page import BatchPage
from app.ui.pages.convert_page import ConvertPage
from app.ui.pages.doc_page import DocCleanPage
from app.ui.pages.group_page import GroupPage
from app.ui.pages.hd_page import QuickHdPage
from app.ui.pages.outfit_page import OutfitPage
from app.ui.pages.shared import open_in_explorer
from app.ui.pages.settings_page import SettingsPage
from app.ui.pages.text2img_page import Text2ImgPage
from app.ui.pages.video_page import VideoGenPage
from app.ui.model_dialog import ensure_model_ready
from app.ui.recent import add_recent, clear_recent, recent_files
from app.ui.theme import DEFAULT_THEME, THEME_NAMES, THEMES, apply_theme
from app.ui.worker import Worker

THEME_SETTINGS_ORG = "JingYing"
THEME_SETTINGS_APP = "JingYingWorkbench"


def _fmt_time(sec: float) -> str:
    sec = max(0.0, float(sec))
    m = int(sec // 60)
    s = sec - m * 60
    return f"{m:02d}:{s:04.1f}"


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("净影 · 桌面工作台")
        self.resize(1360, 860)
        self.setMinimumSize(1120, 740)
        self.setAcceptDrops(True)

        self.mode = "image"
        self.image_path: str | None = None
        self.image_rgb = None
        self.image_alpha = None
        self.image_format = ""
        self.video_path: str | None = None
        self.video_info = None
        self.video_frame_rgb = None
        self.video_time = 0.0
        self.preview_rgb = None
        self.last_dir = Path.home() / "Pictures"
        self._last_output: str | None = None

        self._busy = False
        self._worker: Worker | None = None
        self._cancel_event: threading.Event | None = None
        self._pending_success = None

        self._build_ui()
        self._init_theme()
        self._sync_mode_buttons()
        self._refresh_actions()
        self._set_status("拖入图片或视频，或在右上角点击「打开文件」。")

    # ---------- 界面搭建 ----------
    def _build_ui(self) -> None:
        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)
        shell = QHBoxLayout(root)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)

        # 左侧导航栏
        sidebar = QFrame()
        sidebar.setObjectName("sideBar")
        sidebar.setFixedWidth(200)
        sb = QVBoxLayout(sidebar)
        sb.setContentsMargins(14, 18, 12, 16)
        sb.setSpacing(6)
        brand = QLabel("净影")
        brand.setObjectName("appTitle")
        brand_sub = QLabel("桌面工作台 · 本地优先")
        brand_sub.setObjectName("appSubtitle")
        brand_sub.setWordWrap(True)
        sb.addWidget(brand)
        sb.addWidget(brand_sub)
        sb.addSpacing(14)
        self._nav_group = QButtonGroup(self)
        self._nav_group.setExclusive(True)
        self.nav_buttons: list[QPushButton] = []
        self._page_titles = [
            "去水印", "快速高清", "格式转换", "分离音视频", "AI 换装", "文稿净化",
            "批量处理", "小组联动", "设置与模型", "API 与 MCP", "视频生成", "文生图",
        ]
        nav_tips = [
            "图片 / 视频去水印",
            "Lanczos 快速放大到 1080p 等（不含 AI 超分）",
            "图片 / 音频 / 视频 / 文稿格式互转",
            "无损分离无声视频与音频",
            "仅限 AI 生成图的服装局部重绘",
            "格式修正 + 去 AI 格式与水印",
            "多文件 / 文件夹队列、暂停取消重试与工程预设",
            "局域网小组分工与同网络文件上传",
            "模型校验下载、临时目录与运行诊断",
            "接入 OpenAI 兼容 API、视频 / 文生图服务与 MCP 插件",
            "在线 / 离线双模式视频生成（离线 Wan 2.1，在线 Seedance）",
            "在线 / 离线双模式文生图（离线 SD1.5 + LCM-LoRA，在线 Seedream / OpenAI 兼容）",
        ]
        for i, (title, tip) in enumerate(zip(self._page_titles, nav_tips)):
            btn = QPushButton(title)
            btn.setObjectName("navBtn")
            btn.setCheckable(True)
            btn.setToolTip(tip)
            btn.clicked.connect(lambda checked=False, idx=i: self._switch_page(idx))
            self._nav_group.addButton(btn)
            self.nav_buttons.append(btn)
            sb.addWidget(btn)
        sb.addStretch(1)
        self.recent_btn = QPushButton("最近文件")
        self.recent_btn.setObjectName("navBtn")
        self.recent_btn.setToolTip("最近打开的文件（最多 8 个），点击直接载入")
        self.recent_btn.clicked.connect(self._show_recent_menu)
        sb.addWidget(self.recent_btn)
        sb.addSpacing(4)
        theme_caption = QLabel("界面主题")
        theme_caption.setObjectName("sectionTitle")
        sb.addWidget(theme_caption)
        self.theme_combo = QComboBox()
        self.theme_combo.setToolTip("切换整套界面配色，选择会自动记住")
        for tname in THEME_NAMES:
            self.theme_combo.addItem(tname, tname)
            self.theme_combo.setItemData(self.theme_combo.count() - 1, THEMES[tname]["desc"], Qt.ItemDataRole.ToolTipRole)
        self.theme_combo.currentIndexChanged.connect(self._on_theme_changed)
        sb.addWidget(self.theme_combo)
        sb.addSpacing(8)
        self.device_label = QLabel(device_summary())
        self.device_label.setObjectName("deviceLabel")
        self.device_label.setWordWrap(True)
        sb.addWidget(self.device_label)
        shell.addWidget(sidebar)

        self.pages = QStackedWidget()
        self.pages.setObjectName("pages")
        shell.addWidget(self.pages, 1)

        self.watermark_page = QWidget()
        self.pages.addWidget(self.watermark_page)
        outer = QVBoxLayout(self.watermark_page)
        outer.setContentsMargins(20, 14, 20, 16)
        outer.setSpacing(12)

        # 去水印页顶栏
        top = QFrame()
        top.setObjectName("topBar")
        top_layout = QHBoxLayout(top)
        top_layout.setContentsMargins(4, 0, 4, 0)
        top_layout.setSpacing(10)
        wm_title = QLabel("去水印")
        wm_title.setObjectName("pageTitle")
        top_layout.addWidget(wm_title)
        top_layout.addStretch(1)

        self.mode_image_btn = QPushButton("图片去水印")
        self.mode_image_btn.setObjectName("modeBtn")
        self.mode_image_btn.setCheckable(True)
        self.mode_image_btn.setChecked(True)
        self.mode_image_btn.clicked.connect(lambda: self._switch_mode("image"))
        self.mode_video_btn = QPushButton("视频去水印")
        self.mode_video_btn.setObjectName("modeBtn")
        self.mode_video_btn.setCheckable(True)
        self.mode_video_btn.clicked.connect(lambda: self._switch_mode("video"))
        self._mode_group = QButtonGroup(self)
        self._mode_group.setExclusive(True)
        self._mode_group.addButton(self.mode_image_btn)
        self._mode_group.addButton(self.mode_video_btn)
        top_layout.addWidget(self.mode_image_btn)
        top_layout.addWidget(self.mode_video_btn)

        self.open_btn = QPushButton("打开文件")
        self.open_btn.setObjectName("primaryBtn")
        self.open_btn.clicked.connect(self._open_dialog)
        top_layout.addSpacing(4)
        top_layout.addWidget(self.open_btn)
        outer.addWidget(top)

        # 主体
        body = QHBoxLayout()
        body.setSpacing(14)
        outer.addLayout(body, 1)

        card = QFrame()
        card.setObjectName("card")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(10, 10, 10, 10)
        card_layout.setSpacing(6)
        self.canvas = ImageCanvas()
        self.canvas.content_changed.connect(self._on_canvas_changed)
        card_layout.addWidget(self.canvas, 1)
        self.hint_label = QLabel()
        self.hint_label.setObjectName("hintLabel")
        self.hint_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        card_layout.addWidget(self.hint_label)
        body.addWidget(card, 1)

        side = QFrame()
        side.setObjectName("sideCard")
        side.setFixedWidth(318)
        side_layout = QVBoxLayout(side)
        side_layout.setContentsMargins(16, 16, 16, 14)
        side_layout.setSpacing(10)
        body.addWidget(side)

        sec1 = QLabel("当前素材")
        sec1.setObjectName("sectionTitle")
        side_layout.addWidget(sec1)
        self.info_label = QLabel("未选择文件")
        self.info_label.setObjectName("infoLabel")
        self.info_label.setWordWrap(True)
        self.info_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        side_layout.addWidget(self.info_label)

        # 工具
        tools = QGridLayout()
        tools.setHorizontalSpacing(6)
        tools.setVerticalSpacing(6)
        self.tool_rect_btn = QPushButton("矩形选区")
        self.tool_brush_btn = QPushButton("画笔")
        self.tool_eraser_btn = QPushButton("橡皮擦")
        self._tool_group = QButtonGroup(self)
        self._tool_group.setExclusive(True)
        for i, (btn, tip) in enumerate(
            [
                (self.tool_rect_btn, "拖拽框选水印区域（图片/视频）"),
                (self.tool_brush_btn, "涂抹添加修复区域（仅图片）"),
                (self.tool_eraser_btn, "擦除已有选区（仅图片）"),
            ]
        ):
            btn.setObjectName("toolBtn")
            btn.setCheckable(True)
            btn.setToolTip(tip)
            self._tool_group.addButton(btn)
            tools.addWidget(btn, 0, i)
        self.tool_rect_btn.setChecked(True)
        self.tool_rect_btn.clicked.connect(lambda: self.canvas.set_tool("rect"))
        self.tool_brush_btn.clicked.connect(lambda: self.canvas.set_tool("brush"))
        self.tool_eraser_btn.clicked.connect(lambda: self.canvas.set_tool("eraser"))
        side_layout.addLayout(tools)

        op_row = QHBoxLayout()
        op_row.setSpacing(6)
        self.undo_btn = QPushButton("撤销")
        self.undo_btn.setObjectName("toolBtn")
        self.undo_btn.clicked.connect(self.canvas.undo)
        self.clear_btn = QPushButton("清空选区")
        self.clear_btn.setObjectName("toolBtn")
        self.clear_btn.clicked.connect(self.canvas.clear_annotations)
        op_row.addWidget(self.undo_btn)
        op_row.addWidget(self.clear_btn)
        side_layout.addLayout(op_row)

        # 视频时间轴
        self.time_box = QWidget()
        time_layout = QVBoxLayout(self.time_box)
        time_layout.setContentsMargins(0, 2, 0, 0)
        time_layout.setSpacing(4)
        self.time_label = QLabel("时间 00:00.0 / 00:00.0")
        self.time_label.setObjectName("statusLabel")
        self.time_slider = QSlider(Qt.Orientation.Horizontal)
        self.time_slider.setRange(0, 1)
        self.time_slider.setSingleStep(1)
        self.time_slider.setToolTip("拖动时间轴查看不同的画面；选区沿用同一套坐标")
        self.time_slider.valueChanged.connect(self._on_slider_changed)
        self.time_slider.sliderReleased.connect(self._on_slider_released)
        time_layout.addWidget(self.time_label)
        time_layout.addWidget(self.time_slider)
        side_layout.addWidget(self.time_box)

        # 参数
        sec2 = QLabel("修复参数")
        sec2.setObjectName("sectionTitle")
        side_layout.addWidget(sec2)
        form = QFormLayout()
        form.setContentsMargins(0, 0, 0, 0)
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(8)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

        self.context_spin = QSpinBox()
        self.context_spin.setRange(32, 256)
        self.context_spin.setSingleStep(16)
        self.context_spin.setValue(96)
        self.context_spin.setSuffix(" px")
        self.context_spin.setToolTip("选区向外借用多少上下文，越大越自然但越慢")
        self.feather_spin = QSpinBox()
        self.feather_spin.setRange(0, 20)
        self.feather_spin.setValue(3)
        self.feather_spin.setSuffix(" px")
        self.feather_spin.setToolTip("修复区域边缘的羽化过渡宽度")
        self.dilate_spin = QSpinBox()
        self.dilate_spin.setRange(0, 24)
        self.dilate_spin.setValue(4)
        self.dilate_spin.setSuffix(" px")
        self.dilate_spin.setToolTip("选区向外扩张像素，覆盖水印边缘光晕")
        self.crf_spin = QSpinBox()
        self.crf_spin.setRange(12, 30)
        self.crf_spin.setValue(18)
        self.crf_spin.setToolTip("视频导出质量：数值越小画质越好、文件越大（18 推荐）")
        for sp in (self.context_spin, self.feather_spin, self.dilate_spin, self.crf_spin):
            sp.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
            sp.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.temporal_check = QCheckBox("视频时序平滑（减少闪烁）")
        self.temporal_check.setChecked(True)
        self.temporal_check.setToolTip("用光流把上一帧的修补结果对齐到当前帧，降低逐帧闪烁")

        form.addRow("上下文边距", self.context_spin)
        form.addRow("边缘羽化", self.feather_spin)
        form.addRow("边缘外扩", self.dilate_spin)
        self.crf_label = QLabel("视频 CRF")
        form.addRow(self.crf_label, self.crf_spin)
        side_layout.addLayout(form)
        side_layout.addWidget(self.temporal_check)

        # 操作
        self.show_orig_btn = QPushButton("查看原图对比")
        self.show_orig_btn.setCheckable(True)
        self.show_orig_btn.setObjectName("toolBtn")
        self.show_orig_btn.toggled.connect(self._on_show_orig_toggled)
        side_layout.addWidget(self.show_orig_btn)

        self.preview_btn = QPushButton("预览效果")
        self.preview_btn.setObjectName("secondaryBtn")
        self.preview_btn.clicked.connect(self._on_preview)
        side_layout.addWidget(self.preview_btn)

        self.export_btn = QPushButton("导出图片")
        self.export_btn.setObjectName("primaryBtn")
        self.export_btn.clicked.connect(self._on_export)
        side_layout.addWidget(self.export_btn)
        self.open_out_btn = QPushButton("打开输出位置")
        self.open_out_btn.setObjectName("toolBtn")
        self.open_out_btn.setEnabled(False)
        self.open_out_btn.clicked.connect(self._open_last_output)
        side_layout.addWidget(self.open_out_btn)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setVisible(False)
        side_layout.addWidget(self.progress_bar)

        status_row = QHBoxLayout()
        self.status_label = QLabel("")
        self.status_label.setObjectName("statusLabel")
        self.status_label.setWordWrap(True)
        self.status_label.setMinimumHeight(34)
        self.cancel_btn = QPushButton("取消")
        self.cancel_btn.setObjectName("dangerBtn")
        self.cancel_btn.setVisible(False)
        self.cancel_btn.clicked.connect(self._on_cancel)
        status_row.addWidget(self.status_label, 1)
        status_row.addWidget(self.cancel_btn, 0, Qt.AlignmentFlag.AlignTop)
        side_layout.addLayout(status_row)

        side_layout.addStretch(1)

        # 其余工作台页面
        self.hd_page = QuickHdPage(self)
        self.convert_page = ConvertPage(self)
        self.av_page = AvSplitPage(self)
        self.outfit_page = OutfitPage(self)
        self.doc_page = DocCleanPage(self)
        self.batch_page = BatchPage(self)
        self.group_page = GroupPage(self)
        self.settings_page = SettingsPage(self)
        self.api_page = ApiPage(self)
        self.video_page = VideoGenPage(self)
        self.text2img_page = Text2ImgPage(self)
        for page in (
            self.hd_page, self.convert_page, self.av_page, self.outfit_page, self.doc_page,
            self.batch_page, self.group_page, self.settings_page, self.api_page,
            self.video_page, self.text2img_page,
        ):
            self.pages.addWidget(page)
        self.nav_buttons[0].setChecked(True)
        self.pages.setCurrentIndex(0)

    # ---------- 主题 ----------
    def _init_theme(self) -> None:
        settings = QSettings(THEME_SETTINGS_ORG, THEME_SETTINGS_APP)
        saved = str(settings.value("theme", DEFAULT_THEME) or DEFAULT_THEME)
        if saved not in THEMES:
            saved = DEFAULT_THEME
        idx = self.theme_combo.findData(saved)
        if idx < 0:
            idx = 0
        self.theme_combo.blockSignals(True)
        self.theme_combo.setCurrentIndex(idx)
        self.theme_combo.blockSignals(False)
        apply_theme(saved)

    def _on_theme_changed(self, index: int) -> None:
        name = self.theme_combo.itemData(index) or DEFAULT_THEME
        if name not in THEMES:
            name = DEFAULT_THEME
        apply_theme(name)
        QSettings(THEME_SETTINGS_ORG, THEME_SETTINGS_APP).setValue("theme", name)

    def _switch_page(self, index: int) -> None:
        if index < 0 or index >= self.pages.count():
            return
        self.pages.setCurrentIndex(index)
        for i, btn in enumerate(self.nav_buttons):
            btn.blockSignals(True)
            btn.setChecked(i == index)
            btn.blockSignals(False)
        self.setWindowTitle(f"净影 · {self._page_titles[index]}")
        if index == 4:
            try:
                self.outfit_page.on_page_shown()
            except Exception:  # noqa: BLE001
                pass
        elif index == 10:
            try:
                self.video_page.on_page_shown()
            except Exception:  # noqa: BLE001
                pass
        elif index == 11:
            try:
                self.text2img_page.on_page_shown()
            except Exception:  # noqa: BLE001
                pass

    # ---------- 模式与素材 ----------
    def _sync_mode_buttons(self) -> None:
        for btn, mode in ((self.mode_image_btn, "image"), (self.mode_video_btn, "video")):
            btn.blockSignals(True)
            btn.setChecked(self.mode == mode)
            btn.blockSignals(False)
        is_image = self.mode == "image"
        self.time_box.setVisible(not is_image)
        self.temporal_check.setVisible(not is_image)
        self.crf_spin.setVisible(not is_image)
        self.crf_label.setVisible(not is_image)
        self.hint_label.setText(
            "左键拖拽框选水印区域；支持多次框选，或用画笔 / 橡皮擦微调"
            if is_image
            else "拖动下方时间轴查看画面，左键框选固定不动的水印区域（可框选多处）"
        )
        self.export_btn.setText("导出图片" if is_image else "导出视频")

    def _switch_mode(self, mode: str) -> None:
        if self._busy:
            self._sync_mode_buttons()
            return
        if mode == self.mode:
            return
        self.mode = mode
        self._reset_media_state()
        self.canvas.set_mode(mode)
        self.canvas.set_tool("rect")
        self.tool_rect_btn.setChecked(True)
        self._sync_mode_buttons()
        self._refresh_actions()
        self._set_status("请打开或拖入" + ("图片" if mode == "image" else "视频") + "文件。")

    def _reset_media_state(self) -> None:
        self.image_path = None
        self.image_rgb = None
        self.image_alpha = None
        self.image_format = ""
        self.video_path = None
        self.video_info = None
        self.video_frame_rgb = None
        self.video_time = 0.0
        self.preview_rgb = None
        self.info_label.setText("未选择文件")
        self._last_output = None
        self.open_out_btn.setEnabled(False)
        self.status_label.setText("")
        self.progress_bar.setVisible(False)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.show_orig_btn.blockSignals(True)
        self.show_orig_btn.setChecked(False)
        self.show_orig_btn.blockSignals(False)
        self.time_slider.blockSignals(True)
        self.time_slider.setRange(0, 1)
        self.time_slider.setValue(0)
        self.time_slider.blockSignals(False)
        self.time_label.setText("时间 00:00.0 / 00:00.0")

    def _open_dialog(self) -> None:
        if self._busy:
            return
        if self.mode == "image":
            file_filter = "图片文件 (*.png *.jpg *.jpeg *.webp *.bmp *.tif *.tiff);;所有文件 (*)"
        else:
            file_filter = "视频文件 (*.mp4 *.mov *.mkv *.avi *.webm *.m4v *.flv *.wmv);;所有文件 (*)"
        path, _ = QFileDialog.getOpenFileName(self, "选择素材", str(self.last_dir), file_filter)
        if path:
            self.load_path(path)

    def load_path(self, path: str) -> None:
        if self._busy:
            return
        p = Path(path)
        suffix = p.suffix.lower()
        kind = media_kind(p)
        if suffix in SUPPORTED_IMAGE_SUFFIXES:
            if hasattr(self, "pages") and self.pages.currentIndex() != 0:
                self._switch_page(0)
            if self.mode != "image":
                self.mode = "image"
                self._sync_mode_buttons()
            self._load_image(str(p))
        elif suffix in SUPPORTED_VIDEO_SUFFIXES:
            if hasattr(self, "pages") and self.pages.currentIndex() != 0:
                self._switch_page(0)
            if self.mode != "video":
                self.mode = "video"
                self._sync_mode_buttons()
            self._load_video(str(p))
        elif suffix == ".gif" or kind == "audio":
            self._switch_page(2)
            self.convert_page.load_path(str(p))
        elif suffix in (".docx", ".txt", ".md", ".markdown"):
            self._switch_page(5)
            self.doc_page.load_path(str(p))
        elif suffix in SUPPORTED_DOC_SUFFIXES or kind == "document":
            self._switch_page(2)
            self.convert_page.load_path(str(p))
        else:
            QMessageBox.information(
                self,
                "不支持的格式",
                "暂不支持该文件格式。\n"
                "支持的类型：图片（PNG/JPG/WebP/GIF 等）、视频、音频与文稿（DOCX/TXT/MD/HTML/RTF）。\n"
                "多个文件或文件夹可直接拖入主窗口，自动进入「批量处理」。",
            )

    def _build_recent_menu(self) -> QMenu:
        menu = QMenu(self)
        items = recent_files()
        if not items:
            act = menu.addAction("暂无最近文件")
            act.setEnabled(False)
            return menu
        for item in items:
            p = Path(item)
            label = f"{p.name}  ·  {p.parent.name}"
            act = menu.addAction(label)
            act.setToolTip(item)
            act.setEnabled(p.exists())
            act.triggered.connect(lambda checked=False, pp=item: self.load_path(pp))
        menu.addSeparator()
        clear_act = menu.addAction("清除最近记录")
        clear_act.triggered.connect(self._clear_recent)
        return menu

    def _show_recent_menu(self) -> None:
        menu = self._build_recent_menu()
        menu.exec(self.recent_btn.mapToGlobal(QPoint(0, self.recent_btn.height())))

    def _clear_recent(self) -> None:
        clear_recent()
        self._set_status("最近文件记录已清除。")

    def _load_image(self, path: str) -> None:
        try:
            rgb, alpha, fmt = load_image(path)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "打开图片失败", str(exc))
            return
        self._reset_media_state()
        self.canvas.set_mode("image")
        self.canvas.set_tool("rect")
        self.tool_rect_btn.setChecked(True)
        self.image_path = path
        self.image_rgb = rgb
        self.image_alpha = alpha
        self.image_format = fmt
        self.last_dir = Path(path).parent
        self.canvas.set_image(rgb, reset_annotations=True)
        h, w = rgb.shape[:2]
        extra = " · 含透明通道" if alpha is not None else ""
        self.info_label.setText(f"{Path(path).name}\n{w} × {h} 像素 · {fmt or 'IMAGE'}{extra}")
        self._sync_mode_buttons()
        self._refresh_actions()
        self._set_status("图片已载入，请框选或涂抹要移除的水印区域。")
        add_recent(path)

    def _load_video(self, path: str) -> None:
        try:
            info = probe_video(path)
            frame = extract_frame(path, 0.0, info.width, info.height)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "打开视频失败", str(exc))
            return
        self._reset_media_state()
        self.canvas.set_mode("video")
        self.canvas.set_tool("rect")
        self.tool_rect_btn.setChecked(True)
        self.video_path = path
        self.video_info = info
        self.video_frame_rgb = frame
        self.video_time = 0.0
        self.last_dir = Path(path).parent
        self.canvas.set_image(frame, reset_annotations=True)
        self.time_slider.blockSignals(True)
        self.time_slider.setRange(0, max(1, int(round(info.duration * 10))))
        self.time_slider.setValue(0)
        self.time_slider.blockSignals(False)
        self._update_time_label(0.0)
        audio = f"音频 {info.audio_codec}" if info.has_audio else "无音频"
        self.info_label.setText(
            f"{Path(path).name}\n{info.width} × {info.height} · {info.fps:.2f} fps · {info.duration:.1f}s\n{audio}"
        )
        self._sync_mode_buttons()
        self._refresh_actions()
        self._set_status("视频已载入，请框选水印区域；可拖动时间轴切换画面查看。")
        add_recent(path)

    # ---------- 时间轴 ----------
    def _update_time_label(self, t: float) -> None:
        dur = self.video_info.duration if self.video_info else 0.0
        self.time_label.setText(f"时间 {_fmt_time(t)} / {_fmt_time(dur)}")

    def _on_slider_changed(self, value: int) -> None:
        self._update_time_label(value / 10.0)

    def _on_slider_released(self) -> None:
        if self._busy or not self.video_path or not self.video_info:
            return
        t = self.time_slider.value() / 10.0
        try:
            frame = extract_frame(self.video_path, t, self.video_info.width, self.video_info.height)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "读取视频帧失败", str(exc))
            self.time_slider.blockSignals(True)
            self.time_slider.setValue(int(round(self.video_time * 10)))
            self.time_slider.blockSignals(False)
            return
        self.video_time = t
        self.video_frame_rgb = frame
        self.preview_rgb = None
        self.show_orig_btn.blockSignals(True)
        self.show_orig_btn.setChecked(False)
        self.show_orig_btn.blockSignals(False)
        self.canvas.set_image(frame, reset_annotations=False)
        self.canvas.set_show_overlay(True)
        self._update_time_label(t)
        self._refresh_actions()
        self._set_status(f"已定位到 {_fmt_time(t)}，原有选区保持不变。")

    # ---------- 界面状态 ----------
    def _on_canvas_changed(self) -> None:
        self.preview_rgb = None
        self.show_orig_btn.blockSignals(True)
        self.show_orig_btn.setChecked(False)
        self.show_orig_btn.blockSignals(False)
        self.canvas.set_show_overlay(True)
        self._show_base()
        self._refresh_actions()
        self._set_status("选区已更新，点击「预览效果」查看修复结果。")

    def _show_base(self) -> None:
        showing_orig = self.show_orig_btn.isChecked() or self.preview_rgb is None
        base = None
        if self.mode == "image":
            base = self.image_rgb if showing_orig else self.preview_rgb
        else:
            base = self.video_frame_rgb if showing_orig else self.preview_rgb
        if base is not None:
            self.canvas.set_image(base, reset_annotations=False)
        self.canvas.set_show_overlay(showing_orig)

    def _on_show_orig_toggled(self, checked: bool) -> None:
        if self.preview_rgb is None:
            self.canvas.set_show_overlay(True)
            self.show_orig_btn.blockSignals(True)
            self.show_orig_btn.setChecked(False)
            self.show_orig_btn.blockSignals(False)
            self._set_status("还没有预览结果，请先点击「预览效果」。")
            return
        self._show_base()
        self._set_status("正在查看原图（可再次点击切回预览结果）。" if checked else "正在查看修复预览。")

    def _refresh_actions(self) -> None:
        loaded = self.image_rgb is not None if self.mode == "image" else self.video_frame_rgb is not None
        has_sel = self.canvas.has_annotations()
        can = loaded and has_sel and not self._busy
        self.preview_btn.setEnabled(can)
        self.export_btn.setEnabled(can)
        self.show_orig_btn.setEnabled(self.preview_rgb is not None and not self._busy)
        self.undo_btn.setEnabled(loaded and not self._busy and (has_sel or bool(self.canvas._undo)))
        self.clear_btn.setEnabled(loaded and has_sel and not self._busy)
        is_image = self.mode == "image"
        self.tool_brush_btn.setEnabled(is_image and not self._busy)
        self.tool_eraser_btn.setEnabled(is_image and not self._busy)
        self.tool_rect_btn.setEnabled(not self._busy)
        self.time_slider.setEnabled(self.mode == "video" and loaded and not self._busy)
        if hasattr(self, "open_out_btn"):
            self.open_out_btn.setEnabled(bool(self._last_output) and not self._busy)

    def _open_last_output(self) -> None:
        if not self._last_output:
            return
        try:
            open_in_explorer(self._last_output)
        except Exception as exc:  # noqa: BLE001
            self._set_status(f"打开输出位置失败：{exc}")

    def _set_status(self, text: str) -> None:
        self.status_label.setText(text)

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        self.open_btn.setEnabled(not busy)
        self.mode_image_btn.setEnabled(not busy)
        self.mode_video_btn.setEnabled(not busy)
        for btn in getattr(self, "nav_buttons", []):
            btn.setEnabled(not busy)
        self.canvas.setEnabled(not busy)
        self.progress_bar.setVisible(busy)
        self.cancel_btn.setVisible(busy)
        if busy:
            self.progress_bar.setRange(0, 0)
            self.progress_bar.setValue(0)
            self.cancel_btn.setEnabled(True)
        self._refresh_actions()

    def _ensure_watermark_model(self) -> bool:
        """点击去水印（预览/导出）时按需检查模型：已就绪直接用，否则弹出选择下载窗口。"""
        key = ensure_model_ready(self, "watermark")
        if not key:
            self._set_status("已取消：去水印模型尚未下载。下载后可再次点击预览或导出。")
            return False
        return True

    # ---------- 预览 ----------
    def _on_preview(self) -> None:
        if self._busy or not self.canvas.has_annotations():
            return
        if not self._ensure_watermark_model():
            return
        ctx = self.context_spin.value()
        feather = float(self.feather_spin.value())
        if self.mode == "image":
            if self.image_rgb is None:
                return
            orig = self.image_rgb.copy()
            mask = self.canvas.get_mask()
            if mask is None or not mask.any():
                return

            def job(progress, cancel):
                if cancel.is_set():
                    raise CancelledError("已取消")
                progress(0, 0, "正在加载 LaMa 模型（首次略慢）…")
                engine = get_lama_engine()
                if cancel.is_set():
                    raise CancelledError("已取消")
                progress(0, 0, "正在推理修复图片…")
                t0 = time.time()
                result = engine.inpaint_array(orig, mask, context=ctx, feather=feather)
                if cancel.is_set():
                    raise CancelledError("已取消")
                progress(1, 1, f"修复完成 · {time.time() - t0:.2f}s")
                return result

            def done(result):
                self.preview_rgb = result
                self.show_orig_btn.blockSignals(True)
                self.show_orig_btn.setChecked(False)
                self.show_orig_btn.blockSignals(False)
                self._show_base()
                self._refresh_actions()
        else:
            if self.video_frame_rgb is None or self.video_info is None:
                return
            frame = self.video_frame_rgb.copy()
            regions = self.canvas.get_regions()
            opts = self._video_options()

            def job(progress, cancel):
                if cancel.is_set():
                    raise CancelledError("已取消")
                progress(0, 0, "正在加载 LaMa 模型（首次略慢）…")
                engine = get_lama_engine()
                if cancel.is_set():
                    raise CancelledError("已取消")
                progress(0, 0, f"正在修复 {_fmt_time(self.video_time)} 画面…")
                t0 = time.time()
                result = inpaint_video_frame(frame, regions, engine, opts)
                if cancel.is_set():
                    raise CancelledError("已取消")
                progress(1, 1, f"当前帧预览完成 · {time.time() - t0:.2f}s")
                return result

            def done(result):
                self.preview_rgb = result
                self.show_orig_btn.blockSignals(True)
                self.show_orig_btn.setChecked(False)
                self.show_orig_btn.blockSignals(False)
                self._show_base()
                self._refresh_actions()
                self._set_status("当前帧预览完成，可点击「查看原图对比」，确认后导出整段视频。")

        self._start_worker(job, done)

    # ---------- 导出 ----------
    def _on_export(self) -> None:
        if self._busy or not self.canvas.has_annotations():
            return
        if not self._ensure_watermark_model():
            return
        if self.mode == "image":
            self._export_image()
        else:
            self._export_video()

    def _video_options(self) -> VideoOptions:
        return VideoOptions(
            context=self.context_spin.value(),
            feather=float(self.feather_spin.value()),
            dilate=self.dilate_spin.value(),
            temporal_smooth=self.temporal_check.isChecked(),
            temporal_strength=0.35,
            crf=self.crf_spin.value(),
            preset="medium",
            max_side=960,
        )

    def _export_image(self) -> None:
        if not self.image_path or self.image_rgb is None:
            return
        initial = default_output_path(self.image_path, "_clean", ".png")
        path, _ = QFileDialog.getSaveFileName(self, "导出图片", str(initial), "PNG 图片 (*.png);;JPEG 图片 (*.jpg *.jpeg)")
        if not path:
            return
        p = Path(path)
        if p.suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"):
            p = p.with_suffix(".png")
        try:
            if p.resolve() == Path(self.image_path).resolve():
                QMessageBox.warning(self, "不能覆盖原图", "请另存为新文件，原图不会被修改。")
                return
        except OSError:
            pass
        orig = self.image_rgb.copy()
        mask = self.canvas.get_mask()
        alpha = None if self.image_alpha is None else self.image_alpha.copy()
        ctx = self.context_spin.value()
        feather = float(self.feather_spin.value())
        out_path = str(p)

        def job(progress, cancel):
            if cancel.is_set():
                raise CancelledError("已取消")
            progress(0, 0, "正在加载 LaMa 模型…")
            engine = get_lama_engine()
            if cancel.is_set():
                raise CancelledError("已取消")
            progress(0, 0, "正在修复并写出图片…")
            t0 = time.time()
            result = engine.inpaint_array(orig, mask, context=ctx, feather=feather)
            if cancel.is_set():
                raise CancelledError("已取消")
            saved = save_image(out_path, result, alpha=alpha, quality=95)
            progress(1, 1, f"导出完成 · {time.time() - t0:.2f}s")
            return {"saved": str(saved), "result": result}

        def done(payload):
            self.preview_rgb = payload["result"]
            self.show_orig_btn.blockSignals(True)
            self.show_orig_btn.setChecked(False)
            self.show_orig_btn.blockSignals(False)
            self._show_base()
            self._refresh_actions()
            self._set_status(f"图片已导出：{payload['saved']}")
            self._last_output = str(payload["saved"])
            self.open_out_btn.setEnabled(True)

        self._start_worker(job, done)

    def _export_video(self) -> None:
        if not self.video_path or self.video_info is None:
            return
        initial = default_output_path(self.video_path, "_clean", ".mp4")
        path, _ = QFileDialog.getSaveFileName(self, "导出视频", str(initial), "MP4 视频 (*.mp4)")
        if not path:
            return
        p = Path(path)
        if p.suffix.lower() != ".mp4":
            p = p.with_suffix(".mp4")
        try:
            if p.resolve() == Path(self.video_path).resolve():
                QMessageBox.warning(self, "不能覆盖原视频", "请另存为新文件，原视频不会被修改。")
                return
        except OSError:
            pass
        regions = self.canvas.get_regions()
        opts = self._video_options()
        src = self.video_path
        dst = str(p)
        total = self.video_info.nb_frames

        def job(progress, cancel):
            if cancel.is_set():
                raise CancelledError("已取消")
            progress(0, total, "正在加载 LaMa 模型…")
            engine = get_lama_engine()
            if cancel.is_set():
                raise CancelledError("已取消")
            if total:
                progress(0, total, f"开始处理，共 {total} 帧…")
            else:
                progress(0, 0, "开始逐帧处理…")

            def cb(done_n, total_n):
                progress(done_n, total_n or total, "")

            saved = process_video(
                src,
                dst,
                regions,
                engine=engine,
                options=opts,
                progress_cb=cb,
                cancel_event=cancel,
            )
            return str(saved)

        def done(saved):
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(100)
            self._set_status(f"视频已导出：{saved}")
            self._last_output = str(saved)
            self.open_out_btn.setEnabled(True)

        self._start_worker(job, done)

    # ---------- 任务线程 ----------
    def _start_worker(self, fn, on_success) -> None:
        self._cancel_event = threading.Event()
        self._pending_success = on_success
        self.progress_bar.setRange(0, 0)
        self.progress_bar.setValue(0)
        self._set_busy(True)
        self._set_status("正在准备…")
        worker = Worker(lambda progress: fn(progress, self._cancel_event), self)
        self._worker = worker
        worker.progress.connect(self._on_worker_progress)
        worker.succeeded.connect(self._on_worker_succeeded)
        worker.failed.connect(self._on_worker_failed)
        worker.finished.connect(self._on_worker_finished)
        worker.start()

    def _on_worker_progress(self, done: int, total: int, msg: str) -> None:
        if total > 0:
            pct = max(0, min(100, int(done * 100 / total)))
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(pct)
            if msg:
                self._set_status(msg)
            elif self.mode == "video":
                self._set_status(f"正在处理视频：{done}/{total} 帧（{pct}%）")
            else:
                self._set_status(f"处理中：{pct}%")
        else:
            self.progress_bar.setRange(0, 0)
            if msg:
                self._set_status(msg)

    def _on_worker_succeeded(self, result) -> None:
        self._set_busy(False)
        if self._pending_success is not None:
            try:
                self._pending_success(result)
            except Exception as exc:  # noqa: BLE001
                QMessageBox.warning(self, "结果展示失败", str(exc))
                self._set_status(f"结果展示失败：{exc}")
        self._pending_success = None

    def _on_worker_failed(self, message: str) -> None:
        self._set_busy(False)
        self._pending_success = None
        if message == "已取消":
            self._set_status("已取消，未修改任何原文件。")
        else:
            self._set_status(f"处理失败：{message}")
            QMessageBox.warning(self, "处理失败", message)

    def _on_worker_finished(self) -> None:
        worker = self._worker
        self._worker = None
        if worker is not None:
            worker.deleteLater()

    def _on_cancel(self) -> None:
        if self._cancel_event is not None:
            self._cancel_event.set()
            self._set_status("正在取消…")
            self.cancel_btn.setEnabled(False)
        # 下次任务前恢复取消按钮
        if not self._busy:
            self.cancel_btn.setEnabled(True)

    # ---------- 拖拽 ----------
    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # noqa: N802
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802
        urls = [u for u in event.mimeData().urls() if u.isLocalFile()]
        if not urls:
            return
        paths = [u.toLocalFile() for u in urls]
        if len(paths) > 1 or Path(paths[0]).is_dir():
            self._switch_page(6)
            self.batch_page.add_paths(paths)
        else:
            self.load_path(paths[0])
        event.acceptProposedAction()

    def closeEvent(self, event) -> None:  # noqa: N802
        if self._worker is not None and self._worker.isRunning():
            if self._cancel_event is not None:
                self._cancel_event.set()
            if not self._worker.wait(6000):
                self._worker.terminate()
                self._worker.wait(1000)
        for page in (
            self.hd_page, self.convert_page, self.av_page, self.outfit_page, self.doc_page,
            self.batch_page, self.group_page, self.settings_page, self.api_page,
            self.video_page, self.text2img_page,
        ):
            try:
                page.shutdown()
            except Exception:
                pass
        event.accept()