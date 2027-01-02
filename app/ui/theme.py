"""主题样式生成：由 theme_tokens 的配色生成完整 QSS。"""

from __future__ import annotations

from PySide6.QtWidgets import QApplication

from app.ui.theme_tokens import DEFAULT_THEME, THEME_NAMES, THEMES

_QSS_TEMPLATE = """
* {{ font-family: "Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI", sans-serif; font-size: 13px; color: {text}; }}
QMainWindow, QWidget#root, QDialog, QMessageBox {{ background: {bg}; }}
QFrame#topBar {{ background: transparent; }}
QLabel#appTitle {{ font-size: 22px; font-weight: 700; color: {text_strong}; }}
QLabel#appSubtitle {{ font-size: 12px; color: {text_muted}; }}
QPushButton {{ background: {surface}; border: 1px solid {border_soft}; border-radius: 9px; padding: 7px 14px; color: {text}; font-weight: 500; }}
QPushButton:hover {{ background: {hover_bg}; border-color: {hover_border}; }}
QPushButton:pressed {{ background: {soft_bg}; }}
QPushButton:disabled {{ color: {disabled_text}; background: {disabled_bg}; border-color: {disabled_border}; }}
QPushButton#modeBtn {{ padding: 8px 16px; border-radius: 10px; background: transparent; border: 1px solid transparent; color: {nav_text}; }}
QPushButton#modeBtn:checked {{ background: {surface}; border-color: {soft_border}; color: {primary}; font-weight: 700; }}
QPushButton#primaryBtn {{ background: {primary}; border: 1px solid {primary}; color: {on_primary}; font-weight: 600; padding: 9px 14px; }}
QPushButton#primaryBtn:hover {{ background: {primary_hover}; border-color: {primary_hover}; }}
QPushButton#primaryBtn:disabled {{ background: {primary_disabled_bg}; border-color: {primary_disabled_bg}; color: {primary_disabled_text}; }}
QPushButton#secondaryBtn {{ padding: 9px 14px; font-weight: 600; color: {soft_text}; border-color: {soft_border}; background: {soft_bg}; }}
QPushButton#secondaryBtn:hover {{ background: {hover_bg}; }}
QPushButton#toolBtn {{ padding: 7px 8px; border-radius: 8px; }}
QPushButton#toolBtn:checked {{ background: {soft_bg}; border-color: {focus_border}; color: {soft_text}; font-weight: 700; }}
QPushButton#dangerBtn {{ color: {danger_text}; border-color: {danger_border}; background: {danger_bg}; }}
QPushButton#dangerBtn:hover {{ background: {danger_hover}; }}
QFrame#card, QFrame#sideCard {{ background: {surface}; border: 1px solid {border}; border-radius: 14px; }}
QLabel#sectionTitle {{ font-size: 12px; font-weight: 700; color: {section}; letter-spacing: 1px; }}
QLabel#infoLabel {{ color: {text}; line-height: 1.5; }}
QLabel#hintLabel {{ color: {text_soft}; font-size: 12px; }}
QLabel#statusLabel {{ color: {text_muted}; font-size: 12px; }}
QLabel#deviceLabel {{ color: {device}; font-size: 11px; }}
QSpinBox, QDoubleSpinBox {{ background: {input_bg}; border: 1px solid {border_soft}; border-radius: 7px; padding: 4px 6px; min-height: 22px; color: {text}; }}
QSpinBox:focus, QDoubleSpinBox:focus {{ border-color: {focus_border}; background: {focus_bg}; }}
QCheckBox {{ spacing: 6px; color: {text}; }}
QSlider::groove:horizontal {{ height: 5px; background: {track}; border-radius: 3px; }}
QSlider::sub-page:horizontal {{ background: {slider_sub}; border-radius: 3px; }}
QSlider::handle:horizontal {{ width: 14px; height: 14px; margin: -5px 0; border-radius: 7px; background: {slider_handle}; border: 2px solid {primary}; }}
QProgressBar {{ border: none; border-radius: 5px; background: {progress_track}; height: 8px; text-align: center; font-size: 1px; color: transparent; }}
QProgressBar::chunk {{ border-radius: 5px; background: {chunk}; }}
QScrollArea {{ border: none; background: transparent; }}
QScrollArea > QWidget > QWidget, QWidget#scrollBody {{ background: transparent; }}
QFrame#sideBar {{ background: {sidebar}; border-right: 1px solid {border}; }}
QStackedWidget#pages {{ background: {bg}; }}
QPushButton#navBtn {{ text-align: left; padding: 7px 12px; border-radius: 9px; background: transparent; border: 1px solid transparent; color: {nav_text}; font-size: 13px; font-weight: 500; }}
QPushButton#navBtn:hover {{ background: {hover_bg}; border-color: {hover_border}; }}
QPushButton#navBtn:checked {{ background: {nav_checked_bg}; border-color: {nav_checked_border}; color: {soft_text}; font-weight: 700; }}
QLabel#groupLabel {{ font-size: 11px; font-weight: 700; color: {text_muted}; padding: 7px 8px 1px 8px; letter-spacing: 1px; }}
QLabel#pageTitle {{ font-size: 20px; font-weight: 700; color: {text_strong}; }}
QLabel#pageDesc {{ font-size: 12px; color: {text_muted}; }}
QFrame#card {{ border-radius: 14px; }}
QPushButton#primaryBtn {{ padding: 8px 14px; }}
QComboBox, QLineEdit, QPlainTextEdit {{ background: {input_bg}; border: 1px solid {border_soft}; border-radius: 7px; padding: 5px 7px; color: {text}; selection-background-color: {selection}; selection-color: {text_strong}; }}
QComboBox:focus, QLineEdit:focus, QPlainTextEdit:focus {{ border-color: {focus_border}; background: {focus_bg}; }}
/* 不覆盖 QComboBox::drop-down，保留原生下拉箭头，避免模型等下拉框看起来像普通输入框 */
QComboBox {{ padding-right: 22px; }}
QComboBox QAbstractItemView {{ background: {surface}; color: {text}; border: 1px solid {border_soft}; selection-background-color: {selection}; selection-color: {text_strong}; outline: none; }}
QPlainTextEdit {{ padding: 8px; font-size: 13px; }}
QTableWidget, QListWidget {{ background: {input_bg}; alternate-background-color: {surface}; border: 1px solid {border}; border-radius: 8px; gridline-color: {border}; outline: none; }}
QTableWidget::item, QListWidget::item {{ padding: 4px 6px; color: {text}; }}
QTableWidget::item:selected, QListWidget::item:selected {{ background: {selection}; color: {text_strong}; }}
QHeaderView::section {{ background: {surface}; color: {section}; border: none; border-bottom: 1px solid {border}; padding: 6px 8px; font-weight: 700; }}
QMenu {{ background: {surface}; color: {text}; border: 1px solid {border_soft}; border-radius: 8px; padding: 4px; }}
QMenu::item {{ padding: 6px 18px 6px 12px; border-radius: 6px; }}
QMenu::item:selected {{ background: {soft_bg}; color: {soft_text}; }}
QMenu::item:disabled {{ color: {disabled_text}; }}
QMenu::separator {{ height: 1px; background: {border}; margin: 4px 6px; }}
QTabWidget::pane {{ border: 1px solid {tab_border}; border-radius: 8px; background: {surface}; top: -1px; }}
QTabBar::tab {{ background: transparent; border: none; padding: 7px 14px; color: {text_muted}; font-weight: 500; }}
QTabBar::tab:selected {{ color: {soft_text}; font-weight: 700; border-bottom: 2px solid {primary}; }}
QScrollBar:vertical {{ background: transparent; width: 9px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {border_soft}; border-radius: 4px; min-height: 24px; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 9px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: {border_soft}; border-radius: 4px; min-width: 24px; }}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; }}
QToolTip {{ background: {text_strong}; color: {surface}; border: 1px solid {border_soft}; padding: 4px 6px; }}
/* v0.17.0 对话助手（参考豆包聊天气泡） */
QFrame#chatTopBar {{ background: transparent; border: none; }}
QLabel#chatModelPill {{ background: {soft_bg}; color: {soft_text}; border: 1px solid {soft_border}; border-radius: 11px; padding: 3px 10px; font-size: 12px; font-weight: 600; }}
QFrame#chatSettingsPanel {{ background: {surface}; border: 1px solid {border}; border-radius: 12px; }}
QScrollArea#chatMessageList, QWidget#chatMessageViewport, QWidget#chatMessageContainer {{ background: transparent; border: none; }}
QFrame#chatComposer {{ background: {input_bg}; border: 1px solid {border_soft}; border-radius: 16px; }}
QPlainTextEdit#chatInput {{ background: transparent; border: none; padding: 2px; font-size: 14px; }}
QPlainTextEdit#chatInput:focus {{ background: transparent; border: none; }}
QPushButton#chatSendBtn {{ background: {primary}; color: {on_primary}; border: 1px solid {primary}; border-radius: 15px; padding: 4px 20px; font-weight: 600; }}
QPushButton#chatSendBtn:hover {{ background: {primary_hover}; border-color: {primary_hover}; }}
QPushButton#chatSendBtn:disabled {{ background: {primary_disabled_bg}; border-color: {primary_disabled_bg}; color: {primary_disabled_text}; }}
QPushButton#chatQuickCard {{ background: {surface}; border: 1px solid {border}; border-radius: 12px; padding: 11px 14px; text-align: left; color: {text}; font-weight: 500; }}
QPushButton#chatQuickCard:hover {{ background: {soft_bg}; border-color: {soft_border}; color: {soft_text}; }}
QLabel#chatEmptyTitle {{ font-size: 22px; font-weight: 700; color: {text_strong}; }}
QLabel#chatEmptySub {{ font-size: 12px; color: {text_muted}; }}
QLabel#chatAvatar {{ background: {primary}; color: {on_primary}; border-radius: 14px; font-size: 12px; font-weight: 700; }}
QLabel#chatSender {{ font-size: 12px; font-weight: 600; color: {text_muted}; }}
QFrame#chatUserBubble {{ background: {soft_bg}; border: 1px solid {soft_border}; border-radius: 14px; }}
QFrame#chatAssistantBubble {{ background: transparent; border: none; }}
QFrame#chatThinkingBubble {{ background: {input_bg}; border: 1px dashed {border_soft}; border-radius: 14px; }}
QLabel#chatThinkingLabel {{ color: {text_muted}; font-size: 12px; }}
QPushButton#chatCopyBtn {{ background: transparent; border: none; color: {text_muted}; font-size: 12px; padding: 2px 6px; border-radius: 6px; }}
QPushButton#chatCopyBtn:hover {{ background: {hover_bg}; color: {soft_text}; }}
QPushButton#chatActionBtn {{ background: transparent; border: none; color: {text_muted}; font-size: 12px; padding: 2px 6px; border-radius: 6px; }}
QPushButton#chatActionBtn:hover {{ background: {hover_bg}; color: {soft_text}; }}
QPushButton#chatActionBtn:disabled {{ color: {text_muted}; }}
/* v0.17.0 可收起侧栏 */
QPushButton#sidebarToggleBtn {{ background: transparent; border: 1px solid {border_soft}; border-radius: 8px; padding: 2px 8px; color: {text_muted}; font-size: 15px; font-weight: 700; min-width: 22px; }}
QPushButton#sidebarToggleBtn:hover {{ background: {hover_bg}; border-color: {hover_border}; color: {soft_text}; }}
QPushButton#sidebarExpandBtn {{ background: {surface}; border: 1px solid {border}; border-radius: 10px; padding: 0px; color: {text_strong}; font-size: 17px; font-weight: 700; }}
QPushButton#sidebarExpandBtn:hover {{ background: {soft_bg}; border-color: {soft_border}; color: {soft_text}; }}
/* v0.19.0 豆包式侧栏：新对话入口与可折叠工具区 */
QPushButton#sidebarNewChatBtn {{ text-align: left; padding: 9px 12px; border-radius: 10px; background: {primary}; border: 1px solid {primary}; color: {on_primary}; font-size: 13px; font-weight: 700; }}
QPushButton#sidebarNewChatBtn:hover {{ background: {primary_hover}; border-color: {primary_hover}; }}
QPushButton#sidebarToolsToggleBtn {{ text-align: left; padding: 7px 10px; border-radius: 8px; background: transparent; border: 1px solid transparent; color: {text_muted}; font-size: 12px; font-weight: 600; }}
QPushButton#sidebarToolsToggleBtn:hover {{ background: {hover_bg}; border-color: {hover_border}; color: {soft_text}; }}
QWidget#sidebarToolsPanel {{ background: transparent; }}
QWidget#sidebarRecentPanel {{ background: transparent; }}
QScrollArea#sidebarScroll {{ background: transparent; border: none; }}
QWidget#sidebarScrollBody {{ background: transparent; }}
QPushButton#sidebarRecentBtn {{ text-align: left; padding: 6px 9px; border-radius: 8px; background: transparent; border: 1px solid transparent; color: {text_muted}; font-size: 12px; }}
QPushButton#sidebarRecentBtn:hover {{ background: {hover_bg}; border-color: {hover_border}; color: {soft_text}; }}
QPushButton#sidebarRecentBtn[active="true"] {{ background: {soft_bg}; border-color: {soft_border}; color: {soft_text}; }}
"""


def build_stylesheet(name: str) -> str:
    palette = THEMES.get(name) or THEMES[DEFAULT_THEME]
    return _QSS_TEMPLATE.format(**palette)


STYLESHEET = build_stylesheet(DEFAULT_THEME)


_ACTIVE_THEME = DEFAULT_THEME


def current_theme() -> str:
    """当前已应用的主题名（供自定义绘制/富文本控件取配色）。"""
    return _ACTIVE_THEME


def current_palette() -> dict:
    """当前主题的配色 token 字典。"""
    return THEMES.get(_ACTIVE_THEME) or THEMES[DEFAULT_THEME]


def apply_theme(name: str) -> str:
    """把主题应用到当前 QApplication（无应用实例时只返回规范后的主题名）。"""
    global _ACTIVE_THEME
    if name not in THEMES:
        name = DEFAULT_THEME
    _ACTIVE_THEME = name
    app = QApplication.instance()
    if app is not None:
        app.setStyleSheet(build_stylesheet(name))
    return name


__all__ = [
    "DEFAULT_THEME",
    "THEME_NAMES",
    "THEMES",
    "STYLESHEET",
    "build_stylesheet",
    "apply_theme",
    "current_theme",
    "current_palette",
]