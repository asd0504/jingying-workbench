"""可自定义快捷键：注册表、持久化绑定、冲突检测与默认键位（v0.16.0）。

主窗口为每个快捷键 id 创建一个窗口级 QShortcut；本模块只负责：
- 快捷键动作注册表（SHORTCUT_SPECS）
- 键位标准化与用户友好显示（Ctrl+Return 统一存储，界面显示为 Ctrl+Enter）
- 覆盖绑定的读取 / 保存（QSettings 或 JINGYING_SHORTCUT_SETTINGS 指定的 ini）
- 冲突检测、单项恢复默认、全部恢复默认与总开关
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass

from PySide6.QtCore import QObject, QSettings, Signal
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QComboBox,
    QLineEdit,
    QPlainTextEdit,
    QTextEdit,
)

from app.ui.prefs import APP, ORG

SETTINGS_KEY_ENABLED = "shortcuts/enabled"
SETTINGS_KEY_BINDINGS = "shortcuts/bindings"
ENV_SETTINGS = "JINGYING_SHORTCUT_SETTINGS"
GLOBAL_SCOPE = "全局"

_MODIFIER_WORDS = {"ctrl", "control", "alt", "shift", "meta", "super", "win", "windows", "cmd"}
_EDIT_RESERVED_KEYS = {"Z", "Y", "X", "C", "V", "A", "Backspace", "Delete", "Left", "Right", "Up", "Down", "Home", "End"}


@dataclass(frozen=True)
class ShortcutSpec:
    """一条可自定义快捷键的定义。scope 为 GLOBAL_SCOPE 或页面标题。"""

    id: str
    title: str
    scope: str
    default_key: str
    description: str = ""


SHORTCUT_SPECS: tuple[ShortcutSpec, ...] = (
    # ---------------- 全局 ----------------
    ShortcutSpec("global.help", "快捷键一览", GLOBAL_SCOPE, "F1", "打开快捷键一览与自定义对话框"),
    ShortcutSpec("global.settings", "设置与模型", GLOBAL_SCOPE, "Ctrl+,", "跳转到「设置与模型」页"),
    ShortcutSpec("global.next_page", "下一页", GLOBAL_SCOPE, "Ctrl+Tab", "按侧栏顺序切换到下一页"),
    ShortcutSpec("global.prev_page", "上一页", GLOBAL_SCOPE, "Ctrl+Shift+Tab", "按侧栏顺序切换到上一页"),
    ShortcutSpec("global.open", "打开文件（智能）", GLOBAL_SCOPE, "Ctrl+O", "当前页支持打开文件时触发打开；否则回到去水印页打开文件"),
    ShortcutSpec("global.toggle_sidebar", "收起/展开侧栏", GLOBAL_SCOPE, "Ctrl+B", "切换左侧工具台侧栏的显示与隐藏"),
    ShortcutSpec("global.page_1", "跳到第 1 页", GLOBAL_SCOPE, "Alt+1", "按侧栏顺序跳到第 1 个页面（去水印）"),
    ShortcutSpec("global.page_2", "跳到第 2 页", GLOBAL_SCOPE, "Alt+2", "按侧栏顺序跳到第 2 个页面（快速高清）"),
    ShortcutSpec("global.page_3", "跳到第 3 页", GLOBAL_SCOPE, "Alt+3", "按侧栏顺序跳到第 3 个页面（格式转换）"),
    ShortcutSpec("global.page_4", "跳到第 4 页", GLOBAL_SCOPE, "Alt+4", "按侧栏顺序跳到第 4 个页面（分离音视频）"),
    ShortcutSpec("global.page_5", "跳到第 5 页", GLOBAL_SCOPE, "Alt+5", "按侧栏顺序跳到第 5 个页面（AI 换装）"),
    ShortcutSpec("global.page_6", "跳到第 6 页", GLOBAL_SCOPE, "Alt+6", "按侧栏顺序跳到第 6 个页面（文稿净化）"),
    ShortcutSpec("global.page_7", "跳到第 7 页", GLOBAL_SCOPE, "Alt+7", "按侧栏顺序跳到第 7 个页面（隐私打码）"),
    ShortcutSpec("global.page_8", "跳到第 8 页", GLOBAL_SCOPE, "Alt+8", "按侧栏顺序跳到第 8 个页面（视频生成）"),
    ShortcutSpec("global.page_9", "跳到第 9 页", GLOBAL_SCOPE, "Alt+9", "按侧栏顺序跳到第 9 个页面（文生图）"),
    # ---------------- 去水印 ----------------
    ShortcutSpec("wm.preview", "预览效果", "去水印", "Ctrl+Return", "对当前选区/当前帧执行修复预览"),
    ShortcutSpec("wm.export", "导出", "去水印", "Ctrl+S", "导出修复后的图片或整段视频"),
    ShortcutSpec("wm.undo", "撤销选区", "去水印", "Ctrl+Z", "撤销最近一次选区/涂抹"),
    ShortcutSpec("wm.clear", "清空选区", "去水印", "Ctrl+Shift+X", "清空当前所有选区"),
    ShortcutSpec("wm.tool_rect", "矩形选区工具", "去水印", "R", "切换到矩形选区工具（图片/视频）"),
    ShortcutSpec("wm.tool_brush", "画笔工具", "去水印", "B", "切换到画笔涂抹工具（仅图片模式）"),
    ShortcutSpec("wm.tool_eraser", "橡皮擦工具", "去水印", "E", "切换到橡皮擦工具（仅图片模式）"),
    ShortcutSpec("wm.compare", "前后对比", "去水印", "Ctrl+Shift+C", "打开原图与修复结果的前后对比窗口"),
    # ---------------- 快速高清 ----------------
    ShortcutSpec("hd.start", "快速高清并导出", "快速高清", "Ctrl+Return", "开始高清/超分/人脸增强并导出"),
    # ---------------- 格式转换 ----------------
    ShortcutSpec("convert.start", "转换并导出", "格式转换", "Ctrl+Return", "把当前文件转换为所选格式并导出"),
    # ---------------- 分离音视频 ----------------
    ShortcutSpec("av.start", "开始分离", "分离音视频", "Ctrl+Return", "按当前选项分离视频与音频"),
    # ---------------- AI 换装 ----------------
    ShortcutSpec("outfit.preview", "生成换装预览", "AI 换装", "Ctrl+Return", "按当前蒙版与提示词生成换装预览"),
    # ---------------- 文稿净化 ----------------
    ShortcutSpec("doc.preview", "预览结果", "文稿净化", "Ctrl+Return", "按当前选项预览净化效果"),
    ShortcutSpec("doc.export", "净化并导出", "文稿净化", "Ctrl+S", "净化文稿并导出为新文件"),
    # ---------------- 批量处理 ----------------
    ShortcutSpec("batch.start", "开始批量处理", "批量处理", "Ctrl+Return", "开始处理当前队列"),
    ShortcutSpec("batch.save", "保存工程", "批量处理", "Ctrl+S", "把当前批量队列与预设保存为工程"),
    # ---------------- 隐私打码 ----------------
    ShortcutSpec("privacy.preview", "预览效果", "隐私打码", "Ctrl+Return", "对当前图片/当前帧执行打码预览"),
    # ---------------- 视频生成 / 文生图 ----------------
    ShortcutSpec("video.generate", "开始生成视频", "视频生成", "Ctrl+Return", "按当前模式与提示词开始生成视频"),
    ShortcutSpec("text2img.generate", "开始生成图片", "文生图", "Ctrl+Return", "按当前模式与提示词开始生成图片"),
    # ---------------- 对话助手 ----------------
    ShortcutSpec("chat.send", "发送消息", "对话助手", "Ctrl+Return", "发送输入框中的消息（输入框聚焦时同样生效）"),
    ShortcutSpec("chat.new", "新建会话", "对话助手", "Ctrl+N", "新建一个对话会话"),
    ShortcutSpec("chat.export", "导出当前会话", "对话助手", "Ctrl+Shift+E", "把当前会话导出为 Markdown"),
    # ---------------- 创意画布 ----------------
    ShortcutSpec("canvas.new", "新建工程", "创意画布", "Ctrl+N", "新建空白画布工程"),
    ShortcutSpec("canvas.save", "保存工程", "创意画布", "Ctrl+S", "保存当前画布工程"),
    ShortcutSpec("canvas.run", "运行整条链路", "创意画布", "Ctrl+Return", "按拓扑顺序执行整条处理链"),
    ShortcutSpec("canvas.undo", "撤销", "创意画布", "Ctrl+Z", "撤销上一步画布操作"),
    ShortcutSpec("canvas.redo", "重做", "创意画布", "Ctrl+Y", "重做被撤销的画布操作"),
    ShortcutSpec("canvas.fit", "适应视图", "创意画布", "Ctrl+0", "缩放并居中显示全部节点"),
)

SPEC_BY_ID: dict[str, ShortcutSpec] = {s.id: s for s in SHORTCUT_SPECS}


class ShortcutError(ValueError):
    """快捷键设置错误基类。"""


class InvalidShortcutError(ShortcutError):
    """快捷键为空、无法识别或只包含修饰键。"""


class ShortcutConflictError(ShortcutError):
    """快捷键已被其他动作占用。"""

    def __init__(self, message: str, conflict_id: str = "", conflict_title: str = "") -> None:
        super().__init__(message)
        self.conflict_id = conflict_id
        self.conflict_title = conflict_title


def scopes_overlap(scope_a: str, scope_b: str) -> bool:
    """全局快捷键与任意页面快捷键互斥；不同页面之间可复用同一按键。"""
    return scope_a == scope_b or scope_a == GLOBAL_SCOPE or scope_b == GLOBAL_SCOPE


def normalize_key(text: str) -> str:
    """把任意常见写法标准化为单个按键组合字符串。

    规则：PortableText 解析；只接受单段按键；必须包含非修饰键；
    Ctrl+Enter（含小键盘 Enter）统一规范为 Ctrl+Return，以匹配主键盘回车事件。
    """
    raw = str(text or "").strip()
    if not raw:
        raise InvalidShortcutError("快捷键不能为空。")
    seq = QKeySequence.fromString(raw, QKeySequence.SequenceFormat.PortableText)
    if seq.isEmpty():
        raise InvalidShortcutError(f"无法识别的快捷键：{raw}")
    if seq.count() != 1:
        raise InvalidShortcutError("仅支持单个按键组合（例如 Ctrl+Shift+K），不支持多段序列。")
    portable = seq.toString(QKeySequence.SequenceFormat.PortableText).strip()
    if not portable:
        raise InvalidShortcutError(f"无法识别的快捷键：{raw}")
    parts = [p.strip() for p in portable.split("+")]
    if len(parts) < 1 or any(not p for p in parts):
        raise InvalidShortcutError("快捷键需要包含一个主键（例如 K、F5、Enter）。")
    if all(p.lower() in _MODIFIER_WORDS for p in parts):
        raise InvalidShortcutError("快捷键不能只包含 Ctrl/Alt/Shift 等修饰键，请再按一个主键。")
    canon = []
    for p in parts:
        if p.lower() in _MODIFIER_WORDS:
            low = p.lower()
            if low in ("control", "ctrl"):
                canon.append("Ctrl")
            elif low == "alt":
                canon.append("Alt")
            elif low == "shift":
                canon.append("Shift")
            elif low in ("meta", "super", "win", "windows", "cmd"):
                canon.append("Meta")
            else:
                canon.append(p)
        elif p == "Enter":
            canon.append("Return")
        else:
            canon.append(p)
    return "+".join(canon)


def pretty_key(key: str) -> str:
    """界面展示用：内部 Ctrl+Return 显示为更符合直觉的 Ctrl+Enter。"""
    try:
        canon = normalize_key(key)
    except ShortcutError:
        return str(key or "")
    return canon.replace("+Return", "+Enter")


def sequence_for_key(key: str) -> QKeySequence:
    return QKeySequence.fromString(normalize_key(key), QKeySequence.SequenceFormat.PortableText)


def is_editing_widget(widget) -> bool:
    if widget is None:
        return False
    if isinstance(widget, (QLineEdit, QAbstractSpinBox, QPlainTextEdit, QTextEdit)):
        return True
    if isinstance(widget, QComboBox) and widget.isEditable():
        return True
    return False


def shortcut_allowed_in_focus(key: str, focus_widget) -> bool:
    """输入框聚焦时避免单键与系统编辑键抢字；Ctrl+Enter / F1 / 导航类组合仍可用。"""
    if not is_editing_widget(focus_widget):
        return True
    canon = normalize_key(key)
    parts = canon.split("+")
    key_part = parts[-1]
    mods = set(parts[:-1])
    if not mods:
        # 纯单键：字母/数字/符号/空格不抢字；功能键（F1–F12）等放行
        if key_part == "Space":
            return False
        if len(key_part) == 1:
            return False
        return True
    if mods <= {"Ctrl", "Shift"} and key_part in _EDIT_RESERVED_KEYS:
        return False
    return True


class ShortcutManager(QObject):
    """快捷键绑定管理：默认键位 + 用户覆盖 + 总开关。"""

    changed = Signal()

    def __init__(self, parent=None, settings: QSettings | None = None) -> None:
        super().__init__(parent)
        self._settings = settings if settings is not None else self._default_settings()
        self._specs: tuple[ShortcutSpec, ...] = SHORTCUT_SPECS
        self._by_id: dict[str, ShortcutSpec] = {s.id: s for s in self._specs}
        self._overrides: dict[str, str] = {}
        self._enabled = True
        self._load()

    @staticmethod
    def _default_settings() -> QSettings:
        override = os.environ.get(ENV_SETTINGS, "").strip()
        if override:
            return QSettings(override, QSettings.Format.IniFormat)
        return QSettings(ORG, APP)

    # ---------- 读取 ----------
    def _load(self) -> None:
        self._settings.sync()
        raw_enabled = self._settings.value(SETTINGS_KEY_ENABLED, True)
        if isinstance(raw_enabled, bool):
            self._enabled = raw_enabled
        else:
            text = str(raw_enabled or "").strip().lower()
            self._enabled = text not in ("0", "false", "no", "off", "")

        raw = self._settings.value(SETTINGS_KEY_BINDINGS, "")
        mapping: dict = {}
        if isinstance(raw, dict):
            mapping = raw
        elif raw:
            try:
                parsed = json.loads(str(raw))
                if isinstance(parsed, dict):
                    mapping = parsed
            except Exception:  # noqa: BLE001
                mapping = {}

        candidates: dict[str, str] = {}
        for sid, key in mapping.items():
            spec = self._by_id.get(str(sid))
            if spec is None:
                continue
            try:
                canon = normalize_key(str(key))
            except ShortcutError:
                continue
            if canon != spec.default_key:
                candidates[spec.id] = canon

        # 逐项采纳覆盖：仅在作用域重叠（同页或与全局）的动作之间判冲突；
        # 冲突的覆盖被放弃并回退默认键位，避免脏配置导致快捷键不可用。
        effective: dict[str, str] = {}
        accepted: dict[str, str] = {}
        for spec in self._specs:
            candidate = candidates.get(spec.id)
            existing = [
                (other_spec, effective[other_spec.id])
                for other_spec in self._specs
                if other_spec.id in effective and scopes_overlap(other_spec.scope, spec.scope)
            ]
            if candidate is not None and not any(key == candidate for _s, key in existing):
                key = candidate
                accepted[spec.id] = candidate
            else:
                key = spec.default_key
                if any(key == used_key for _s, used_key in existing):
                    # 极少数情况下默认键位与更早的自定义键位冲突：优先保留先出现的动作
                    key = ""
            effective[spec.id] = key
        self._overrides = accepted

    def _effective_or_default(self, shortcut_id: str) -> str:
        return self._overrides.get(shortcut_id, self._by_id[shortcut_id].default_key)

    def _save_bindings(self) -> None:
        payload = json.dumps(self._overrides, ensure_ascii=False, sort_keys=True)
        self._settings.setValue(SETTINGS_KEY_BINDINGS, payload)
        self._settings.sync()

    # ---------- 查询 ----------
    @property
    def enabled(self) -> bool:
        return self._enabled

    @property
    def specs(self) -> tuple[ShortcutSpec, ...]:
        return self._specs

    def spec(self, shortcut_id: str) -> ShortcutSpec:
        try:
            return self._by_id[shortcut_id]
        except KeyError as exc:
            raise KeyError(f"未知快捷键：{shortcut_id}") from exc

    def binding(self, shortcut_id: str) -> str:
        self.spec(shortcut_id)
        return self._overrides.get(shortcut_id, self._by_id[shortcut_id].default_key)

    def binding_pretty(self, shortcut_id: str) -> str:
        return pretty_key(self.binding(shortcut_id))

    def effective_bindings(self) -> dict[str, str]:
        return {s.id: self.binding(s.id) for s in self._specs}

    def is_default(self, shortcut_id: str) -> bool:
        self.spec(shortcut_id)
        return shortcut_id not in self._overrides

    # ---------- 修改 ----------
    def set_enabled(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == self._enabled:
            return
        self._enabled = enabled
        self._settings.setValue(SETTINGS_KEY_ENABLED, "1" if enabled else "0")
        self._settings.sync()
        self.changed.emit()

    def set_binding(self, shortcut_id: str, key_text: str) -> str:
        """修改绑定；返回标准化后的键。冲突/非法输入抛出 ShortcutError。"""
        spec = self.spec(shortcut_id)
        canon = normalize_key(key_text)
        for other in self._specs:
            if other.id == shortcut_id:
                continue
            if not scopes_overlap(spec.scope, other.scope):
                continue
            if self.binding(other.id) == canon:
                raise ShortcutConflictError(
                    f"快捷键 {pretty_key(canon)} 已被「{other.title}」占用，请换一个组合。",
                    conflict_id=other.id,
                    conflict_title=other.title,
                )
        current = self.binding(shortcut_id)
        if canon == current:
            return canon
        if canon == spec.default_key:
            self._overrides.pop(shortcut_id, None)
        else:
            self._overrides[shortcut_id] = canon
        self._save_bindings()
        self.changed.emit()
        return canon

    def reset_default(self, shortcut_id: str) -> None:
        self.spec(shortcut_id)
        if shortcut_id not in self._overrides:
            return
        self._overrides.pop(shortcut_id, None)
        self._save_bindings()
        self.changed.emit()

    def reset_defaults(self) -> None:
        if not self._overrides:
            return
        self._overrides.clear()
        self._save_bindings()
        self.changed.emit()
