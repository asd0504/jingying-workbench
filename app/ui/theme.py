"""界面样式表：清爽蓝白的桌面工具风格。"""

STYLESHEET = """
* {
    font-family: "Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI", sans-serif;
    font-size: 13px;
    color: #1f2937;
}
QMainWindow, QWidget#root {
    background: #f3f5fa;
}
QFrame#topBar {
    background: transparent;
}
QLabel#appTitle {
    font-size: 22px;
    font-weight: 700;
    color: #15233f;
}
QLabel#appSubtitle {
    font-size: 12px;
    color: #6b7a90;
}
QPushButton {
    background: #ffffff;
    border: 1px solid #d9e1ee;
    border-radius: 9px;
    padding: 7px 14px;
    color: #26354d;
    font-weight: 500;
}
QPushButton:hover {
    background: #f4f8ff;
    border-color: #9bbcf7;
}
QPushButton:pressed {
    background: #e8f0ff;
}
QPushButton:disabled {
    color: #a4afc0;
    background: #f4f6fa;
    border-color: #e4e9f2;
}
QPushButton#modeBtn {
    padding: 8px 16px;
    border-radius: 10px;
    background: transparent;
    border: 1px solid transparent;
    color: #5a6a82;
}
QPushButton#modeBtn:checked {
    background: #ffffff;
    border-color: #cddcf8;
    color: #2563eb;
    font-weight: 700;
}
QPushButton#primaryBtn {
    background: #2563eb;
    border: 1px solid #2563eb;
    color: #ffffff;
    font-weight: 600;
    padding: 9px 14px;
}
QPushButton#primaryBtn:hover {
    background: #1d56d4;
    border-color: #1d56d4;
}
QPushButton#primaryBtn:disabled {
    background: #a9c1f4;
    border-color: #a9c1f4;
    color: #eef3ff;
}
QPushButton#secondaryBtn {
    padding: 9px 14px;
    font-weight: 600;
    color: #1f4fb5;
    border-color: #b9cef7;
    background: #f5f9ff;
}
QPushButton#secondaryBtn:hover {
    background: #e9f2ff;
}
QPushButton#toolBtn {
    padding: 7px 8px;
    border-radius: 8px;
}
QPushButton#toolBtn:checked {
    background: #e8f1ff;
    border-color: #5b91ef;
    color: #1d55c4;
    font-weight: 700;
}
QPushButton#dangerBtn {
    color: #c2414b;
    border-color: #f0c7cc;
    background: #fff7f8;
}
QPushButton#dangerBtn:hover {
    background: #ffedf0;
}
QFrame#card {
    background: #ffffff;
    border: 1px solid #e0e7f2;
    border-radius: 14px;
}
QFrame#sideCard {
    background: #ffffff;
    border: 1px solid #e0e7f2;
    border-radius: 14px;
}
QLabel#sectionTitle {
    font-size: 12px;
    font-weight: 700;
    color: #7686a0;
    letter-spacing: 1px;
}
QLabel#infoLabel {
    color: #33445e;
    line-height: 1.5;
}
QLabel#hintLabel {
    color: #8090a6;
    font-size: 12px;
}
QLabel#statusLabel {
    color: #41526d;
    font-size: 12px;
}
QLabel#deviceLabel {
    color: #8a9ab0;
    font-size: 11px;
}
QSpinBox {
    background: #f8fafd;
    border: 1px solid #d9e1ee;
    border-radius: 7px;
    padding: 4px 6px;
    min-height: 22px;
}
QSpinBox:focus {
    border-color: #5b91ef;
    background: #ffffff;
}
QCheckBox {
    spacing: 6px;
    color: #3a4b64;
}
QSlider::groove:horizontal {
    height: 5px;
    background: #e1e8f3;
    border-radius: 3px;
}
QSlider::sub-page:horizontal {
    background: #4a84ea;
    border-radius: 3px;
}
QSlider::handle:horizontal {
    width: 14px;
    height: 14px;
    margin: -5px 0;
    border-radius: 7px;
    background: #ffffff;
    border: 2px solid #2f6fed;
}
QProgressBar {
    border: none;
    border-radius: 5px;
    background: #e8edf6;
    height: 8px;
    text-align: center;
    font-size: 1px;
    color: transparent;
}
QProgressBar::chunk {
    border-radius: 5px;
    background: #3b7cf0;
}
QScrollArea {
    border: none;
    background: transparent;
}
QFrame#sideBar {
    background: #ffffff;
    border-right: 1px solid #e0e7f2;
}
QStackedWidget#pages {
    background: #f3f5fa;
}
QPushButton#navBtn {
    text-align: left;
    padding: 10px 14px;
    border-radius: 9px;
    background: transparent;
    border: 1px solid transparent;
    color: #5a6a82;
    font-size: 14px;
    font-weight: 500;
}
QPushButton#navBtn:hover {
    background: #f2f6fd;
    border-color: #dbe6f8;
}
QPushButton#navBtn:checked {
    background: #e8f1ff;
    border-color: #b9cef7;
    color: #1d55c4;
    font-weight: 700;
}
QLabel#pageTitle {
    font-size: 20px;
    font-weight: 700;
    color: #15233f;
}
QLabel#pageDesc {
    font-size: 12px;
    color: #6b7a90;
}
QComboBox, QLineEdit, QPlainTextEdit {
    background: #f8fafd;
    border: 1px solid #d9e1ee;
    border-radius: 7px;
    padding: 5px 7px;
    color: #26354d;
    selection-background-color: #bcd4ff;
}
QComboBox:focus, QLineEdit:focus, QPlainTextEdit:focus {
    border-color: #5b91ef;
    background: #ffffff;
}
QComboBox::drop-down {
    border: none;
    width: 20px;
}
QPlainTextEdit {
    padding: 8px;
    font-size: 13px;
}
QTabWidget::pane {
    border: 1px solid #dde5f1;
    border-radius: 8px;
    background: #ffffff;
    top: -1px;
}
QTabBar::tab {
    background: transparent;
    border: none;
    padding: 7px 14px;
    color: #6b7a90;
    font-weight: 500;
}
QTabBar::tab:selected {
    color: #1d55c4;
    font-weight: 700;
    border-bottom: 2px solid #2563eb;
}
QDoubleSpinBox {
    background: #f8fafd;
    border: 1px solid #d9e1ee;
    border-radius: 7px;
    padding: 4px 6px;
    min-height: 22px;
}
QDoubleSpinBox:focus {
    border-color: #5b91ef;
    background: #ffffff;
}
"""