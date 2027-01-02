"""主窗口：图片 / 视频去水印一体化工作台。"""

from __future__ import annotations

import logging
import threading
import time
from pathlib import Path

from PySide6.QtCore import QObject, QPoint, QSettings, Qt, Signal
from PySide6.QtGui import QDragEnterEvent, QDropEvent, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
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
    QScrollArea,
    QSlider,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from app.engines.common import CancelledError
from app.engines.convert import media_kind
from app.engines.doc_clean import SUPPORTED_DOC_SUFFIXES
from app.engines.image_ops import (
    SUPPORTED_IMAGE_SUFFIXES,
    SUPPORTED_VIDEO_SUFFIXES,
    default_output_path,
    load_image,
    save_image,
)
from app.runtime.device import device_summary
from app.runtime.ffmpeg import extract_frame, probe_video
from app.ui.canvas import ImageCanvas
from app.ui.pages.shared import open_in_explorer
from app.ui.model_dialog import ensure_model_ready
from app.ui.recent import add_recent, clear_recent, recent_files
from app.ui.shortcuts import (
    GLOBAL_SCOPE,
    ShortcutManager,
    pretty_key,
    sequence_for_key,
    shortcut_allowed_in_focus,
)
from app.ui.theme import DEFAULT_THEME, THEME_NAMES, THEMES, apply_theme
from app.ui.worker import Worker

THEME_SETTINGS_ORG = "JingYing"
THEME_SETTINGS_APP = "JingYingWorkbench"

# 侧栏分组的实际显示顺序（用于 Ctrl+Tab / Alt+1..9 的页面跳转）
NAV_ORDER = [0, 1, 2, 3, 4, 5, 14, 8, 9, 10, 15, 6, 7, 11, 12, 13]

# 按钮 -> 快捷键 id 映射：用于把当前生效的快捷键追加到 tooltip（支持改键后自动刷新）
SHORTCUT_TOOLTIP_MAP: dict[int, dict[str, str]] = {
    0: {
        "open_btn": "global.open",
        "preview_btn": "wm.preview",
        "export_btn": "wm.export",
        "undo_btn": "wm.undo",
        "clear_btn": "wm.clear",
        "compare_btn": "wm.compare",
        "tool_rect_btn": "wm.tool_rect",
        "tool_brush_btn": "wm.tool_brush",
        "tool_eraser_btn": "wm.tool_eraser",
    },
    1: {"open_btn": "global.open", "hd_btn": "hd.start"},
    2: {"open_btn": "global.open", "convert_btn": "convert.start"},
    3: {"open_btn": "global.open", "run_btn": "av.start"},
    4: {"open_btn": "global.open", "preview_btn": "outfit.preview"},
    5: {"open_btn": "global.open", "preview_btn": "doc.preview", "export_btn": "doc.export"},
    6: {"add_files_btn": "global.open", "start_btn": "batch.start", "save_project_btn": "batch.save"},
    8: {"generate_btn": "video.generate"},
    9: {"generate_btn": "text2img.generate"},
    10: {
        "new_session_btn": "chat.new",
        "export_session_btn": "chat.export",
        "send_btn": "chat.send",
    },
    14: {"open_btn": "global.open", "preview_btn": "privacy.preview"},
    15: {
        "new_btn": "canvas.new",
        "open_btn": "global.open",
        "save_btn": "canvas.save",
        "run_btn": "canvas.run",
        "fit_btn": "canvas.fit",
    },
}

logger = logging.getLogger(__name__)


def get_lama_engine():
    """延迟导入重型推理库（torch），只在首次去水印时加载。"""
    from app.engines.lama import get_lama_engine as _get

    return _get()


def inpaint_video_frame(*args, **kwargs):
    from app.engines.video_pipeline import inpaint_video_frame as _fn

    return _fn(*args, **kwargs)


def process_video(*args, **kwargs):
    from app.engines.video_pipeline import process_video as _fn

    return _fn(*args, **kwargs)


def _fmt_time(sec: float) -> str:
    sec = max(0.0, float(sec))
    m = int(sec // 60)
    s = sec - m * 60
    return f"{m:02d}:{s:04.1f}"


class _MobileBridge(QObject):
    """把手机网页版服务线程的会话变更安全转发到主线程（跨线程信号自动排队）。"""

    sessionChanged = Signal(str)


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
        self._page_switching = False
        self._worker: Worker | None = None
        self._cancel_event: threading.Event | None = None
        self._pending_success = None
        self._shortcut_widgets: dict[str, QShortcut] = {}
        self._shortcut_dialog = None
        self.shortcut_manager = ShortcutManager(self)
        # v0.20.0：手机网页版语言助手服务由主窗口常驻管理；关闭窗口时自动停止
        self._mobile_server = None
        self._mobile_bridge = _MobileBridge()
        self._mobile_bridge.sessionChanged.connect(self._on_mobile_session_changed)

        self._build_ui()
        self._init_shortcuts()
        self._init_theme()
        self._sync_mode_buttons()
        self._refresh_actions()
        self._set_status("拖入图片或视频，或在右上角点击「打开文件」。")
        # v0.19.0：启动默认进入豆包式对话首页（欢迎语 + 输入框），工具从侧栏「工具」展开或「新对话」进入
        home_idx = self._nav_index_by_title["对话助手"]
        self._switch_page(home_idx)
        home_page = self._ensure_page(home_idx)
        home_hook = getattr(home_page, "start_home_session", None)
        if callable(home_hook):
            try:
                home_hook()
            except Exception:  # noqa: BLE001
                logger.exception("初始化对话首页失败")
        self._connect_sidebar_chat(home_page)

    # ---------- 界面搭建 ----------
    def _build_ui(self) -> None:
        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)
        shell = QHBoxLayout(root)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)

        # 左侧导航栏（v0.17.0 可收起；收起后仅保留主内容左上角悬浮 ☰ 按钮）
        self.sidebar = QFrame()
        self.sidebar.setObjectName("sideBar")
        self.sidebar.setFixedWidth(204)
        sidebar = self.sidebar
        sb = QVBoxLayout(sidebar)
        sb.setContentsMargins(12, 14, 6, 12)
        sb.setSpacing(3)
        brand_row = QHBoxLayout()
        brand_row.setSpacing(6)
        brand = QLabel("净影")
        brand.setObjectName("appTitle")
        brand_sub = QLabel("桌面工作台 · 本地优先")
        brand_sub.setObjectName("appSubtitle")
        brand_sub.setWordWrap(True)
        self.sidebar_collapse_btn = QPushButton("«")
        self.sidebar_collapse_btn.setObjectName("sidebarToggleBtn")
        self.sidebar_collapse_btn.setToolTip("收起侧栏（Ctrl+B 切换）")
        self.sidebar_collapse_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.sidebar_collapse_btn.clicked.connect(lambda: self._set_sidebar_collapsed(True))
        brand_row.addWidget(brand)
        brand_row.addStretch(1)
        brand_row.addWidget(self.sidebar_collapse_btn, 0, Qt.AlignmentFlag.AlignTop)
        sb.addLayout(brand_row)
        sb.addWidget(brand_sub)
        sb.addSpacing(8)
        # 侧栏内容可纵向滚动：工具展开或最近会话较多时不再挤压按钮文字
        self.sidebar_scroll = QScrollArea()
        self.sidebar_scroll.setObjectName("sidebarScroll")
        self.sidebar_scroll.setWidgetResizable(True)
        self.sidebar_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.sidebar_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.sidebar_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        sidebar_body = QWidget()
        sidebar_body.setObjectName("sidebarScrollBody")
        body = QVBoxLayout(sidebar_body)
        body.setContentsMargins(0, 0, 5, 0)
        body.setSpacing(3)
        self.sidebar_scroll.setWidget(sidebar_body)
        sb.addWidget(self.sidebar_scroll, 1)
        # 豆包式入口：顶部「新对话」按钮（v0.19.0）
        self.sidebar_new_chat_btn = QPushButton("＋ 新对话")
        self.sidebar_new_chat_btn.setObjectName("sidebarNewChatBtn")
        self.sidebar_new_chat_btn.setToolTip("回到对话首页并新建一个会话")
        self.sidebar_new_chat_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.sidebar_new_chat_btn.clicked.connect(self._on_sidebar_new_chat)
        body.addWidget(self.sidebar_new_chat_btn)
        body.addSpacing(8)
        # 最近会话（豆包式侧栏，最多显示 6 条，点击切回对应会话）
        recent_title = QLabel("最近会话")
        recent_title.setObjectName("groupLabel")
        body.addWidget(recent_title)
        self.sidebar_recent_panel = QWidget()
        self.sidebar_recent_panel.setObjectName("sidebarRecentPanel")
        self.sidebar_recent_layout = QVBoxLayout(self.sidebar_recent_panel)
        self.sidebar_recent_layout.setContentsMargins(0, 0, 0, 0)
        self.sidebar_recent_layout.setSpacing(2)
        self.sidebar_recent_empty = QLabel("暂无会话")
        self.sidebar_recent_empty.setObjectName("hintLabel")
        self.sidebar_recent_layout.addWidget(self.sidebar_recent_empty)
        body.addWidget(self.sidebar_recent_panel)
        self._sidebar_chat_connected = False
        body.addSpacing(10)
        self._nav_group = QButtonGroup(self)
        self._nav_group.setExclusive(True)
        self.nav_buttons: list[QPushButton] = []
        self._page_titles = [
            "去水印", "快速高清", "格式转换", "分离音视频", "AI 换装", "文稿净化",
            "批量处理", "小组联动", "视频生成", "文生图", "对话助手", "模型部署",
            "设置与模型", "API 与 MCP", "隐私打码", "创意画布",
        ]
        nav_tips = [
            "图片 / 视频去水印",
            "快速放大、Real-ESRGAN 超分与 CodeFormer 授权人脸增强",
            "图片 / 音频 / 视频 / 文稿格式互转",
            "无损分离无声视频与音频",
            "仅限 AI 生成图的服装局部重绘",
            "格式修正 + 去 AI 格式与水印",
            "多文件 / 文件夹队列、暂停取消重试与工程预设",
            "局域网小组分工与同网络文件上传",
            "在线 / 离线双模式视频生成（离线 Wan 2.1，在线 Seedance）",
            "在线 / 离线双模式文生图（离线 SD1.5 + LCM-LoRA，在线 Seedream / OpenAI 兼容）",
            "本地 Ollama 与在线 OpenAI 兼容 API 双模式对话助手",
            "NVIDIA 4–24GB 显存矩阵、模型推荐与外部后端部署",
            "模型校验下载、显卡档位、GitHub 接入、缓存清理与更新",
            "接入 OpenAI 兼容 API、视频 / 文生图服务与 MCP 插件",
            "自动人脸 / 敏感文字打码：马赛克、高斯模糊、纯色遮挡（图片 / 视频）",
            "节点式创意无限画布：输入图 → 蒙版/修复/超分/换装 → 导出，可保存工程并复用缓存",
        ]
        nav_groups = [
            ("处理工具", [0, 1, 2, 3, 4, 5, 14]),
            ("创作", [8, 9, 10, 15]),
            ("效率", [6, 7]),
            ("系统", [11, 12, 13]),
        ]
        self._nav_index_by_title = {t: i for i, t in enumerate(self._page_titles)}
        # 工具区可折叠（默认收起，保持侧栏像豆包一样以对话为主）
        self.sidebar_tools_toggle = QPushButton("工具 ▸")
        self.sidebar_tools_toggle.setObjectName("sidebarToolsToggleBtn")
        self.sidebar_tools_toggle.setCheckable(True)
        self.sidebar_tools_toggle.setChecked(False)
        self.sidebar_tools_toggle.setToolTip("展开/收起全部工作台工具")
        self.sidebar_tools_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.sidebar_tools_toggle.toggled.connect(self._on_sidebar_tools_toggled)
        body.addWidget(self.sidebar_tools_toggle)
        self.sidebar_tools_panel = QWidget()
        self.sidebar_tools_panel.setObjectName("sidebarToolsPanel")
        tools_lay = QVBoxLayout(self.sidebar_tools_panel)
        tools_lay.setContentsMargins(0, 0, 0, 0)
        tools_lay.setSpacing(3)
        for group_name, indices in nav_groups:
            gl = QLabel(group_name)
            gl.setObjectName("groupLabel")
            tools_lay.addWidget(gl)
            for i in indices:
                title = self._page_titles[i]
                btn = QPushButton(title)
                btn.setObjectName("navBtn")
                btn.setMinimumHeight(30)
                btn.setCheckable(True)
                btn.setToolTip(nav_tips[i])
                btn.clicked.connect(lambda checked=False, idx=i: self._switch_page(idx))
                self._nav_group.addButton(btn)
                while len(self.nav_buttons) <= i:
                    self.nav_buttons.append(None)  # type: ignore[arg-type]
                self.nav_buttons[i] = btn
                tools_lay.addWidget(btn)
            if group_name != "系统":
                tools_lay.addSpacing(2)
        self.sidebar_tools_panel.setVisible(False)
        body.addWidget(self.sidebar_tools_panel)
        body.addStretch(1)
        self.recent_btn = QPushButton("最近文件")
        self.recent_btn.setObjectName("navBtn")
        self.recent_btn.setToolTip("最近打开的文件（最多 8 个），点击直接载入")
        self.recent_btn.clicked.connect(self._show_recent_menu)
        body.addWidget(self.recent_btn)
        body.addSpacing(4)
        theme_caption = QLabel("界面主题")
        theme_caption.setObjectName("sectionTitle")
        body.addWidget(theme_caption)
        self.theme_combo = QComboBox()
        self.theme_combo.setToolTip("切换整套界面配色，选择会自动记住")
        for tname in THEME_NAMES:
            self.theme_combo.addItem(tname, tname)
            self.theme_combo.setItemData(self.theme_combo.count() - 1, THEMES[tname]["desc"], Qt.ItemDataRole.ToolTipRole)
        self.theme_combo.currentIndexChanged.connect(self._on_theme_changed)
        body.addWidget(self.theme_combo)
        body.addSpacing(8)
        self.device_label = QLabel(device_summary())
        self.device_label.setObjectName("deviceLabel")
        self.device_label.setWordWrap(True)
        body.addWidget(self.device_label)
        shell.addWidget(self.sidebar)

        content_wrap = QWidget()
        content_wrap.setObjectName("contentWrap")
        self._content_layout = QVBoxLayout(content_wrap)
        self._content_layout.setContentsMargins(0, 0, 0, 0)
        self._content_layout.setSpacing(0)
        self.pages = QStackedWidget()
        self.pages.setObjectName("pages")
        self._content_layout.addWidget(self.pages)
        shell.addWidget(content_wrap, 1)
        # 主内容左上角悬浮 ☰：仅侧栏收起时显示，悬浮在内容布局预留的左侧窄槽中
        self.sidebar_expand_btn = QPushButton("☰", content_wrap)
        self.sidebar_expand_btn.setObjectName("sidebarExpandBtn")
        self.sidebar_expand_btn.setToolTip("展开侧栏（Ctrl+B 切换）")
        self.sidebar_expand_btn.setFixedSize(32, 32)
        self.sidebar_expand_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.sidebar_expand_btn.clicked.connect(lambda: self._set_sidebar_collapsed(False))
        self.sidebar_expand_btn.setGeometry(6, 10, 32, 32)
        self.sidebar_expand_btn.setVisible(False)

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

        self.ocr_btn = QPushButton("OCR 自动选区")
        self.ocr_btn.setObjectName("toolBtn")
        self.ocr_btn.setToolTip(
            "识别画面中的文字并按边角/短文本/小字号推荐水印候选框；首次使用需按需下载 OCR 模型（约 16 MB）"
        )
        self.ocr_btn.clicked.connect(self._on_ocr_auto_select)
        side_layout.addWidget(self.ocr_btn)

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
        self.moving_check = QCheckBox("移动水印跟踪（从首帧选区逐帧跟随）")
        self.moving_check.setToolTip(
            "适合位置变化的水印/角标：以当前选区为初始模板逐帧跟踪并更新修复位置；为保证轨迹连续，移动跟踪模式不做分片续跑"
        )

        form.addRow("上下文边距", self.context_spin)
        form.addRow("边缘羽化", self.feather_spin)
        form.addRow("边缘外扩", self.dilate_spin)
        self.crf_label = QLabel("视频 CRF")
        form.addRow(self.crf_label, self.crf_spin)
        side_layout.addLayout(form)
        side_layout.addWidget(self.temporal_check)
        side_layout.addWidget(self.moving_check)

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

        self.compare_btn = QPushButton("前后对比…")
        self.compare_btn.setObjectName("toolBtn")
        self.compare_btn.setToolTip("分屏 / 并排对比原图与修复结果，支持缩放和按住看原图")
        self.compare_btn.setEnabled(False)
        self.compare_btn.clicked.connect(self._on_open_compare)
        side_layout.addWidget(self.compare_btn)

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

        # 其余工作台页面：先放占位控件，首次切换到该页时再实例化（降低启动内存与耗时）
        def _make_hd():
            from app.ui.pages.hd_page import QuickHdPage
            return QuickHdPage(self)

        def _make_convert():
            from app.ui.pages.convert_page import ConvertPage
            return ConvertPage(self)

        def _make_av():
            from app.ui.pages.av_page import AvSplitPage
            return AvSplitPage(self)

        def _make_outfit():
            from app.ui.pages.outfit_page import OutfitPage
            return OutfitPage(self)

        def _make_doc():
            from app.ui.pages.doc_page import DocCleanPage
            return DocCleanPage(self)

        def _make_batch():
            from app.ui.pages.batch_page import BatchPage
            return BatchPage(self)

        def _make_group():
            from app.ui.pages.group_page import GroupPage
            return GroupPage(self)

        def _make_video():
            from app.ui.pages.video_page import VideoGenPage
            return VideoGenPage(self)

        def _make_text2img():
            from app.ui.pages.text2img_page import Text2ImgPage
            return Text2ImgPage(self)

        def _make_chat():
            from app.ui.pages.chat_page import ChatPage
            return ChatPage(self)

        def _make_deploy():
            from app.ui.pages.deploy_page import DeployPage
            return DeployPage(self)

        def _make_settings():
            from app.ui.pages.settings_page import SettingsPage
            return SettingsPage(self)

        def _make_api():
            from app.ui.pages.api_page import ApiPage
            return ApiPage(self)

        def _make_privacy():
            from app.ui.pages.privacy_page import PrivacyPage
            return PrivacyPage(self)

        def _make_canvas():
            from app.ui.pages.canvas_page import CanvasPage
            return CanvasPage(self)

        self._page_factories = {
            1: ("hd_page", _make_hd),
            2: ("convert_page", _make_convert),
            3: ("av_page", _make_av),
            4: ("outfit_page", _make_outfit),
            5: ("doc_page", _make_doc),
            6: ("batch_page", _make_batch),
            7: ("group_page", _make_group),
            8: ("video_page", _make_video),
            9: ("text2img_page", _make_text2img),
            10: ("chat_page", _make_chat),
            11: ("deploy_page", _make_deploy),
            12: ("settings_page", _make_settings),
            13: ("api_page", _make_api),
            14: ("privacy_page", _make_privacy),
            15: ("canvas_page", _make_canvas),
        }
        self._page_objs: dict[int, QWidget] = {0: self.watermark_page}
        for _ in range(1, len(self._page_titles)):
            self.pages.addWidget(QWidget())
        self.nav_buttons[0].setChecked(True)
        self.pages.setCurrentIndex(0)
        # 侧栏收起状态：默认展开；后续从 QSettings 恢复上次选择
        self._sidebar_collapsed = False
        self._set_sidebar_collapsed(self._load_sidebar_collapsed(), persist=False)

    # ---------- 手机网页版语言助手（v0.20.0） ----------
    def get_mobile_server(self):
        """按需创建并返回常驻的手机网页版服务实例。"""
        if self._mobile_server is None:
            from app.engines.mobile_server import MobileChatServer

            def _notify(session_id: str = "") -> None:
                try:
                    self._mobile_bridge.sessionChanged.emit(str(session_id or ""))
                except RuntimeError:
                    pass  # 窗口已销毁

            self._mobile_server = MobileChatServer(on_session_changed=_notify)
        return self._mobile_server

    def _on_mobile_session_changed(self, session_id: str = "") -> None:
        """手机端改动会话后刷新桌面侧栏与对话页（主线程执行）。"""
        try:
            self._refresh_sidebar_recent_sessions()
        except Exception:  # noqa: BLE001
            logger.exception("刷新侧栏最近会话失败")
        idx = self._nav_index_by_title.get("对话助手")
        page = getattr(self, "_page_objs", {}).get(idx) if idx is not None else None
        if page is None:
            return
        handler = getattr(page, "on_external_sessions_changed", None)
        if callable(handler):
            try:
                handler(str(session_id or ""))
            except Exception:  # noqa: BLE001
                logger.exception("同步手机端会话变更失败")

    # ---------- 侧栏收起 / 展开（v0.17.0） ----------
    def _on_sidebar_tools_toggled(self, checked: bool) -> None:
        self.sidebar_tools_panel.setVisible(bool(checked))
        self.sidebar_tools_toggle.setText("工具 ▾" if checked else "工具 ▸")

    def _connect_sidebar_chat(self, page=None) -> None:
        """连接对话页的会话变化信号并刷新侧栏「最近会话」。"""
        try:
            if page is None:
                idx = self._nav_index_by_title.get("对话助手")
                page = self._ensure_page(idx) if idx is not None else None
            if page is not None and not self._sidebar_chat_connected:
                sig = getattr(page, "sessionsChanged", None)
                if sig is not None:
                    sig.connect(self._refresh_sidebar_recent_sessions)
                    self._sidebar_chat_connected = True
            self._refresh_sidebar_recent_sessions()
        except Exception:  # noqa: BLE001
            logger.exception("刷新侧栏最近会话失败")

    def _refresh_sidebar_recent_sessions(self, *_args) -> None:
        if not hasattr(self, "sidebar_recent_layout"):
            return
        from app.engines import chat_memory

        layout = self.sidebar_recent_layout
        while layout.count():
            item = layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
        try:
            sessions = chat_memory.list_sessions()[:6]
        except Exception:  # noqa: BLE001
            sessions = []
        if not sessions:
            empty = QLabel("暂无会话")
            empty.setObjectName("hintLabel")
            layout.addWidget(empty)
            return
        active_id = ""
        try:
            active_id = str(chat_memory.get_active_session_id() or "")
        except Exception:  # noqa: BLE001
            pass
        for s in sessions:
            title = str(s.get("title") or "新对话")
            shown = title if len(title) <= 13 else title[:12] + "…"
            btn = QPushButton(shown)
            btn.setObjectName("sidebarRecentBtn")
            btn.setToolTip(f"{title}\n{s.get('message_count', 0)} 条消息 · {s.get('updated_at', '')}")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            if active_id and s.get("id") == active_id:
                btn.setProperty("active", True)
            btn.clicked.connect(lambda checked=False, sid=str(s.get("id")): self._open_sidebar_session(sid))
            layout.addWidget(btn)

    def _open_sidebar_session(self, session_id: str) -> None:
        idx = self._nav_index_by_title.get("对话助手")
        if idx is None:
            return
        self._switch_page(idx)
        page = self._ensure_page(idx)
        switch = getattr(page, "switch_to_session", None)
        if callable(switch):
            try:
                switch(session_id)
            except Exception:  # noqa: BLE001
                logger.exception("切换侧栏会话失败")
        self._refresh_sidebar_recent_sessions()

    def _on_sidebar_new_chat(self) -> None:
        idx = self._nav_index_by_title.get("对话助手")
        if idx is None:
            return
        self._set_sidebar_collapsed(False)
        self._switch_page(idx)
        page = self._ensure_page(idx)
        new_session = getattr(page, "_on_new_session", None)
        if callable(new_session):
            try:
                new_session()
            except Exception:  # noqa: BLE001
                logger.exception("新建对话失败")

    def _load_sidebar_collapsed(self) -> bool:
        try:
            raw = QSettings(THEME_SETTINGS_ORG, THEME_SETTINGS_APP).value("sidebarCollapsed", False)
        except Exception:  # noqa: BLE001
            return False
        if isinstance(raw, str):
            return raw.strip().lower() in ("1", "true", "yes", "on")
        return bool(raw)

    def _set_sidebar_collapsed(self, collapsed: bool, *, persist: bool = True) -> None:
        self._sidebar_collapsed = bool(collapsed)
        if hasattr(self, "sidebar"):
            self.sidebar.setVisible(not self._sidebar_collapsed)
        if hasattr(self, "_content_layout"):
            self._content_layout.setContentsMargins(40 if self._sidebar_collapsed else 0, 0, 0, 0)
        if hasattr(self, "sidebar_expand_btn"):
            if self._sidebar_collapsed:
                self.sidebar_expand_btn.setGeometry(6, 10, 32, 32)
                self.sidebar_expand_btn.setVisible(True)
                self.sidebar_expand_btn.raise_()
            else:
                self.sidebar_expand_btn.setVisible(False)
        if persist:
            try:
                settings = QSettings(THEME_SETTINGS_ORG, THEME_SETTINGS_APP)
                settings.setValue("sidebarCollapsed", self._sidebar_collapsed)
                settings.sync()
            except Exception:  # noqa: BLE001
                logger.exception("保存侧栏状态失败")

    def _ensure_page(self, index: int) -> QWidget:
        if index in self._page_objs:
            return self._page_objs[index]
        if index not in self._page_factories:
            return self.watermark_page
        _name, factory = self._page_factories[index]
        placeholder = self.pages.widget(index)
        page = factory()
        self.pages.removeWidget(placeholder)
        self.pages.insertWidget(index, page)
        try:
            placeholder.deleteLater()
        except Exception:  # noqa: BLE001
            pass
        self._page_objs[index] = page
        self._apply_shortcut_tooltips(index, page)
        return page

    # ---------- 快捷键（v0.16.0，可自定义） ----------
    def _init_shortcuts(self) -> None:
        self.shortcut_manager.changed.connect(self._refresh_shortcuts)
        for spec in self.shortcut_manager.specs:
            sc = QShortcut(self)
            sc.setContext(Qt.ShortcutContext.WindowShortcut)
            sc.activated.connect(lambda sid=spec.id: self._trigger_shortcut(sid))
            self._shortcut_widgets[spec.id] = sc
        self._refresh_shortcuts()

    def _refresh_shortcuts(self) -> None:
        enabled = self.shortcut_manager.enabled
        idx = self.pages.currentIndex()
        current_title = self._page_titles[idx] if 0 <= idx < len(self._page_titles) else ""
        # 仅激活「全局 + 当前页」的快捷键：不同页面可复用同一按键（如 Ctrl+Enter /
        # Ctrl+S），避免同窗口多个 QShortcut 绑定相同按键导致 Qt 判为歧义而全部失效。
        for sid, sc in self._shortcut_widgets.items():
            spec = self.shortcut_manager.spec(sid)
            active = enabled and (spec.scope == GLOBAL_SCOPE or spec.scope == current_title)
            if active:
                sc.setKey(sequence_for_key(self.shortcut_manager.binding(sid)))
            else:
                sc.setKey(QKeySequence())
            sc.setEnabled(active)
        for idx, page in list(self._page_objs.items()):
            self._apply_shortcut_tooltips(idx, page)

    def _apply_shortcut_tooltips(self, index: int, page=None) -> None:
        mapping = SHORTCUT_TOOLTIP_MAP.get(index)
        if index == 0:
            # 去水印页控件（打开 / 预览 / 导出 / 工具按钮）定义在 MainWindow 上
            page = self
        elif page is None:
            page = self._page_objs.get(index)
        if page is None:
            return
        if mapping:
            for attr, sid in mapping.items():
                widget = getattr(page, attr, None)
                if widget is None or not hasattr(widget, "setToolTip"):
                    continue
                base = widget.property("_shortcut_base_tip")
                if base is None:
                    base = widget.toolTip() or ""
                    widget.setProperty("_shortcut_base_tip", base)
                if self.shortcut_manager.enabled:
                    key_text = pretty_key(self.shortcut_manager.binding(sid))
                    suffix = f"（快捷键：{key_text}）" if base else f"快捷键：{key_text}"
                    widget.setToolTip(f"{base}{suffix}" if base else suffix)
                else:
                    widget.setToolTip(base)
        if index == 10 and hasattr(page, "input_edit"):
            try:
                key_text = pretty_key(self.shortcut_manager.binding("chat.send"))
                page.input_edit.setPlaceholderText(
                    f"输入消息，Enter 发送，Shift+Enter 换行（{key_text} 发送）…"
                )
            except Exception:  # noqa: BLE001
                pass

    def _trigger_shortcut(self, shortcut_id: str) -> None:
        if not self.shortcut_manager.enabled:
            return
        if shortcut_id not in self._shortcut_widgets:
            return
        spec = self.shortcut_manager.spec(shortcut_id)
        if spec.scope != GLOBAL_SCOPE:
            idx = self.pages.currentIndex()
            if idx < 0 or idx >= len(self._page_titles) or self._page_titles[idx] != spec.scope:
                return
        key_text = self.shortcut_manager.binding(shortcut_id)
        if not shortcut_allowed_in_focus(key_text, QApplication.focusWidget()):
            return
        try:
            self._run_shortcut_action(shortcut_id)
        except Exception:  # noqa: BLE001
            logger.exception("快捷键执行失败：%s", shortcut_id)

    def _shortcut_open(self) -> None:
        idx = self.pages.currentIndex()
        page = self._page_objs.get(idx)
        if page is not None and not getattr(page, "_busy", False):
            handler = {
                0: lambda p: self._open_dialog(),
                1: lambda p: p._pick_file(),
                2: lambda p: p._pick_file(),
                3: lambda p: p._pick_file(),
                4: lambda p: p._pick_file(),
                5: lambda p: p._pick_file(),
                6: lambda p: p._pick_files(),
                14: lambda p: p._pick_file(),
                15: lambda p: p._on_open_clicked(),
            }.get(idx)
            if handler is not None:
                handler(page)
                return
        if self._busy:
            return
        if self.pages.currentIndex() != 0:
            self._switch_page(0)
        self._open_dialog()

    def _shortcut_wm_tool(self, tool: str) -> None:
        if self._busy:
            return
        buttons = {
            "rect": self.tool_rect_btn,
            "brush": self.tool_brush_btn,
            "eraser": self.tool_eraser_btn,
        }
        btn = buttons.get(tool)
        if btn is None or not btn.isEnabled():
            return
        btn.setChecked(True)
        self.canvas.set_tool(tool)

    def _call_page_shortcut(self, index: int, button_attr: str | None, callback) -> None:
        page = self._ensure_page(index)
        if getattr(page, "_busy", False):
            return
        if button_attr:
            btn = getattr(page, button_attr, None)
            if btn is not None and hasattr(btn, "isEnabled") and not btn.isEnabled():
                return
        callback(page)

    def _run_shortcut_action(self, shortcut_id: str) -> None:
        if shortcut_id == "global.help":
            self._open_shortcuts_dialog()
        elif shortcut_id == "global.settings":
            idx = self._nav_index_by_title.get("设置与模型")
            if idx is not None:
                self._switch_page(idx)
        elif shortcut_id in ("global.next_page", "global.prev_page"):
            if self._busy:
                return
            cur = self.pages.currentIndex()
            pos = NAV_ORDER.index(cur) if cur in NAV_ORDER else 0
            step = 1 if shortcut_id == "global.next_page" else -1
            self._switch_page(NAV_ORDER[(pos + step) % len(NAV_ORDER)])
        elif shortcut_id.startswith("global.page_"):
            if self._busy:
                return
            try:
                n = int(shortcut_id.rsplit("_", 1)[1])
            except ValueError:
                return
            if 1 <= n <= 9 and n <= len(NAV_ORDER):
                self._switch_page(NAV_ORDER[n - 1])
        elif shortcut_id == "global.open":
            self._shortcut_open()
        elif shortcut_id == "global.toggle_sidebar":
            self._set_sidebar_collapsed(not self._sidebar_collapsed)
        # ---------------- 去水印 ----------------
        elif shortcut_id == "wm.preview":
            self._on_preview()
        elif shortcut_id == "wm.export":
            self._on_export()
        elif shortcut_id == "wm.undo":
            if not self._busy and self.undo_btn.isEnabled():
                self.canvas.undo()
        elif shortcut_id == "wm.clear":
            if not self._busy and self.clear_btn.isEnabled():
                self.canvas.clear_annotations()
        elif shortcut_id == "wm.tool_rect":
            self._shortcut_wm_tool("rect")
        elif shortcut_id == "wm.tool_brush":
            self._shortcut_wm_tool("brush")
        elif shortcut_id == "wm.tool_eraser":
            self._shortcut_wm_tool("eraser")
        elif shortcut_id == "wm.compare":
            if not self._busy and self.compare_btn.isEnabled():
                self._on_open_compare()
        # ---------------- 各任务页主操作 ----------------
        elif shortcut_id == "hd.start":
            self._call_page_shortcut(1, "hd_btn", lambda p: p._on_run())
        elif shortcut_id == "convert.start":
            self._call_page_shortcut(2, "convert_btn", lambda p: p._on_convert())
        elif shortcut_id == "av.start":
            self._call_page_shortcut(3, "run_btn", lambda p: p._on_run())
        elif shortcut_id == "outfit.preview":
            self._call_page_shortcut(4, "preview_btn", lambda p: p._on_preview())
        elif shortcut_id == "doc.preview":
            self._call_page_shortcut(5, "preview_btn", lambda p: p._on_preview())
        elif shortcut_id == "doc.export":
            self._call_page_shortcut(5, "export_btn", lambda p: p._on_export())
        elif shortcut_id == "batch.start":
            self._call_page_shortcut(6, "start_btn", lambda p: p._start_batch())
        elif shortcut_id == "batch.save":
            self._call_page_shortcut(6, "save_project_btn", lambda p: p._on_save_project())
        elif shortcut_id == "privacy.preview":
            self._call_page_shortcut(14, "preview_btn", lambda p: p._on_preview())
        elif shortcut_id == "video.generate":
            self._call_page_shortcut(8, "generate_btn", lambda p: p._on_generate())
        elif shortcut_id == "text2img.generate":
            self._call_page_shortcut(9, "generate_btn", lambda p: p._on_generate())
        # ---------------- 对话助手 ----------------
        elif shortcut_id == "chat.send":
            self._call_page_shortcut(10, "send_btn", lambda p: p._on_send())
        elif shortcut_id == "chat.new":
            self._call_page_shortcut(10, "new_session_btn", lambda p: p._on_new_session())
        elif shortcut_id == "chat.export":
            self._call_page_shortcut(10, "export_session_btn", lambda p: p._on_export_session())
        # ---------------- 创意画布 ----------------
        elif shortcut_id == "canvas.new":
            self._call_page_shortcut(15, "new_btn", lambda p: p._on_new_clicked())
        elif shortcut_id == "canvas.save":
            self._call_page_shortcut(15, "save_btn", lambda p: p.save_project())
        elif shortcut_id == "canvas.run":
            self._call_page_shortcut(15, "run_btn", lambda p: p.run_pipeline())
        elif shortcut_id == "canvas.undo":
            self._call_page_shortcut(15, None, lambda p: p.scene.undo_stack.undo())
        elif shortcut_id == "canvas.redo":
            self._call_page_shortcut(15, None, lambda p: p.scene.undo_stack.redo())
        elif shortcut_id == "canvas.fit":
            self._call_page_shortcut(15, "fit_btn", lambda p: p.view.fit_nodes())

    def _open_shortcuts_dialog(self) -> None:
        dlg = self._shortcut_dialog
        if dlg is not None:
            try:
                if dlg.isVisible():
                    dlg.raise_()
                    dlg.activateWindow()
                    return
            except RuntimeError:
                self._shortcut_dialog = None
        from app.ui.shortcut_dialog import ShortcutDialog

        dlg = ShortcutDialog(self.shortcut_manager, self)
        dlg.finished.connect(lambda _r=0, d=dlg: self._clear_shortcut_dialog(d))
        self._shortcut_dialog = dlg
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    def _clear_shortcut_dialog(self, dialog) -> None:
        if self._shortcut_dialog is dialog:
            self._shortcut_dialog = None

    # 延迟实例化页面属性：外部访问 window.hd_page 等也会按需创建
    @property
    def hd_page(self):
        return self._ensure_page(1)

    @property
    def convert_page(self):
        return self._ensure_page(2)

    @property
    def av_page(self):
        return self._ensure_page(3)

    @property
    def outfit_page(self):
        return self._ensure_page(4)

    @property
    def doc_page(self):
        return self._ensure_page(5)

    @property
    def batch_page(self):
        return self._ensure_page(6)

    @property
    def group_page(self):
        return self._ensure_page(7)

    @property
    def video_page(self):
        return self._ensure_page(8)

    @property
    def text2img_page(self):
        return self._ensure_page(9)

    @property
    def chat_page(self):
        return self._ensure_page(10)

    @property
    def deploy_page(self):
        return self._ensure_page(11)

    @property
    def settings_page(self):
        return self._ensure_page(12)

    @property
    def api_page(self):
        return self._ensure_page(13)

    @property
    def privacy_page(self):
        return self._ensure_page(14)

    @property
    def canvas_page(self):
        return self._ensure_page(15)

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
        for page in list(self._page_objs.values()):
            hook = getattr(page, "refresh_theme", None)
            if callable(hook):
                try:
                    hook()
                except Exception:  # noqa: BLE001
                    logger.exception("刷新页面主题失败：%s", type(page).__name__)

    def _sync_nav_selection(self, index: int) -> None:
        for i, btn in enumerate(self.nav_buttons):
            if btn is None:
                continue
            btn.blockSignals(True)
            btn.setChecked(i == index)
            btn.blockSignals(False)

    def go_to_page(self, title: str) -> bool:
        """按导航标题切换页面（供页面内引导按钮调用，如对话助手 → 模型部署）。"""
        idx = self._nav_index_by_title.get(str(title or "").strip())
        if idx is None:
            return False
        self._switch_page(idx)
        return True

    def _switch_page(self, index: int) -> None:
        if index < 0 or index >= self.pages.count():
            return
        if self._page_switching:
            return

        self._page_switching = True
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            # 首次构造页面前先切到轻量占位页并处理一次事件，
            # 让窗口标题/选中态和等待光标立即响应，避免用户以为点击丢失而连续点击。
            if index not in self._page_objs:
                self.pages.setCurrentIndex(index)
                self._sync_nav_selection(index)
                self.setWindowTitle(f"净影 · {self._page_titles[index]}")
                QApplication.processEvents()

            page = self._ensure_page(index)
            self.pages.setCurrentIndex(index)
            self._sync_nav_selection(index)
            self.setWindowTitle(f"净影 · {self._page_titles[index]}")
            QApplication.processEvents()
            self._refresh_shortcuts()

            hook = getattr(page, "on_page_shown", None)
            if callable(hook):
                try:
                    hook()
                except Exception:  # noqa: BLE001
                    logger.exception("页面显示回调失败：index=%s", index)
        finally:
            QApplication.restoreOverrideCursor()
            self._page_switching = False

    # ---------- 模式与素材 ----------
    def _sync_mode_buttons(self) -> None:
        for btn, mode in ((self.mode_image_btn, "image"), (self.mode_video_btn, "video")):
            btn.blockSignals(True)
            btn.setChecked(self.mode == mode)
            btn.blockSignals(False)
        is_image = self.mode == "image"
        self.time_box.setVisible(not is_image)
        self.temporal_check.setVisible(not is_image)
        self.moving_check.setVisible(not is_image)
        self.crf_spin.setVisible(not is_image)
        self.crf_label.setVisible(not is_image)
        self.hint_label.setText(
            "左键拖拽框选水印区域；支持多次框选，或用画笔 / 橡皮擦微调"
            if is_image
            else "拖动下方时间轴查看画面，左键框选水印区域；位置会变化时可勾选「移动水印跟踪」"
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
        if hasattr(self, "moving_check"):
            self.moving_check.setChecked(False)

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

    def _on_open_compare(self) -> None:
        """打开前后对比窗口：左/分屏为原图，右/底为当前预览结果。"""
        if self.preview_rgb is None:
            self._set_status("还没有预览结果，请先点击「预览效果」。")
            return
        base = self.image_rgb if self.mode == "image" else self.video_frame_rgb
        if base is None:
            self._set_status("当前没有可对比的原图或视频帧。")
            return
        from app.ui.compare_view import show_compare_dialog

        self._compare_dialog = show_compare_dialog(self, base, self.preview_rgb, title="去水印 · 前后对比")

    def _refresh_actions(self) -> None:
        loaded = self.image_rgb is not None if self.mode == "image" else self.video_frame_rgb is not None
        has_sel = self.canvas.has_annotations()
        can = loaded and has_sel and not self._busy
        self.preview_btn.setEnabled(can)
        self.export_btn.setEnabled(can)
        self.show_orig_btn.setEnabled(self.preview_rgb is not None and not self._busy)
        if hasattr(self, "compare_btn"):
            self.compare_btn.setEnabled(self.preview_rgb is not None and not self._busy)
        self.undo_btn.setEnabled(loaded and not self._busy and (has_sel or bool(self.canvas._undo)))
        self.clear_btn.setEnabled(loaded and has_sel and not self._busy)
        if hasattr(self, "ocr_btn"):
            self.ocr_btn.setEnabled(loaded and not self._busy)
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

    # ---------- OCR 自动选区 ----------
    def _apply_detected_regions(self, regions: list[tuple[int, int, int, int]]) -> None:
        if not regions:
            return
        w = h = 0
        if self.mode == "image" and self.image_rgb is not None:
            h, w = self.image_rgb.shape[:2]
            if self.canvas.mask is None or self.canvas.mask.shape[:2] != (h, w):
                import numpy as np

                self.canvas.mask = np.zeros((h, w), dtype=np.uint8)
            self.canvas._push_undo()
            for x, y, rw, rh in regions:
                x0, y0 = max(0, int(x)), max(0, int(y))
                x1, y1 = min(w, int(x + rw)), min(h, int(y + rh))
                if x1 > x0 and y1 > y0:
                    self.canvas.mask[y0:y1, x0:x1] = 255
            self.canvas._overlay_dirty = True
        elif self.mode == "video":
            self.canvas._push_undo()
            self.canvas.regions.extend(tuple(float(v) for v in r) for r in regions)
        self.canvas.update()
        self.canvas.content_changed.emit()
        self._refresh_actions()

    def _on_ocr_auto_select(self) -> None:
        if self._busy:
            return
        loaded = self.image_rgb is not None if self.mode == "image" else self.video_frame_rgb is not None
        if not loaded:
            return
        if not ensure_model_ready(self, "ocr", keys=["rapidocr-v4"]):
            self._set_status("已取消：OCR 模型尚未下载。下载后再点击「OCR 自动选区」。")
            return
        self._set_busy(True)
        self._set_status("正在识别画面文字，请稍候…")
        if self.mode == "image":
            frames = [self.image_rgb.copy()]
        else:
            frames = []
            if self.video_frame_rgb is not None:
                frames.append(self.video_frame_rgb.copy())
            duration = float(getattr(self.video_info, "duration", 0.0) or 0.0)
            if self.video_path and duration > 1.0:
                for frac in (0.1, 0.35, 0.65, 0.9):
                    try:
                        frames.append(
                            extract_frame(
                                self.video_path,
                                duration * frac,
                                int(self.video_info.width),
                                int(self.video_info.height),
                            )
                        )
                    except Exception:  # noqa: BLE001
                        pass
        width = int(frames[0].shape[1]) if frames else 0
        height = int(frames[0].shape[0]) if frames else 0

        def job(progress, cancel):
            if cancel.is_set():
                raise CancelledError("已取消")
            from app.engines.ocr import (
                cluster_video_candidates,
                detect_watermark_regions,
                get_ocr_engine,
            )

            progress(0, 0, "正在加载 OCR 模型…")
            engine = get_ocr_engine()
            all_cands = []
            for i, frame in enumerate(saved_frames := [f for f in frames if f is not None]):
                if cancel.is_set():
                    raise CancelledError("已取消")
                progress(i, max(1, len(saved_frames)), f"正在识别第 {i + 1}/{len(saved_frames)} 帧…")
                _regs, cands, _lines = detect_watermark_regions(frame, engine, limit=10)
                all_cands.append(cands)
            if self.mode == "video" and len(all_cands) > 1:
                cands = cluster_video_candidates(all_cands, width, height, frame_count=len(frames), min_ratio=0.3)
            else:
                cands = all_cands[0] if all_cands else []
            return {"candidates": cands, "frames": len(all_cands)}

        def done(payload):
            cands = payload["candidates"]
            if not cands:
                self._set_status("未识别到疑似水印文字；可手动框选，或换一帧再试。")
                return
            from app.ui.ocr_dialog import OcrCandidateDialog
            from app.engines.ocr import candidate_regions

            dlg = OcrCandidateDialog(cands, self)
            if dlg.exec() != dlg.DialogCode.Accepted:
                self._set_status("已取消 OCR 自动选区。")
                return
            selected = dlg.selected_candidates()
            regions = candidate_regions(selected, width, height, pad=6)
            self._apply_detected_regions(regions)
            self._set_status(
                f"OCR 识别到 {len(cands)} 个候选，已加入 {len(regions)} 个选区；可手动微调后预览/导出。"
            )

        self._start_worker(job, done)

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

    def _video_options(self):
        from app.engines.video_pipeline import VideoOptions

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
                moving=bool(getattr(self, "moving_check", None) and self.moving_check.isChecked()),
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
        mobile = getattr(self, "_mobile_server", None)
        if mobile is not None:
            try:
                mobile.stop()
            except Exception:  # noqa: BLE001
                logger.exception("停止手机访问服务失败")
        if self._worker is not None and self._worker.isRunning():
            if self._cancel_event is not None:
                self._cancel_event.set()
            if not self._worker.wait(6000):
                self._worker.terminate()
                self._worker.wait(1000)
        for page in list(getattr(self, "_page_objs", {}).values()):
            try:
                shutdown = getattr(page, "shutdown", None)
                if callable(shutdown):
                    shutdown()
            except Exception:  # noqa: BLE001
                pass
        event.accept()