"""创意画布页（v0.12 M3~M7）：工具栏、无限画布视图、属性面板、运行/取消、保存/打开与自动保存。"""

from __future__ import annotations

import threading
import time
import uuid
from pathlib import Path
from typing import Any

import numpy as np
from PySide6.QtCore import QEvent, QSettings, QTimer, Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QSplitter,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from app import __version__ as APP_VERSION
from app.canvas import io as cio
from app.canvas.cache import CacheStore
from app.canvas.model import NODE_TYPES, GraphError, Node, execution_plan
from app.canvas.runner import load_rgb, run_batch, run_chain
from app.runtime.paths import PROJECT_ROOT
from app.ui.graph import GraphScene, GraphView, Minimap
from app.ui.graph.compare_dialog import CompareDialog
from app.ui.graph.mask_dialog import MaskEditDialog
from app.ui.pages.shared import BaseTaskPage, header_block, open_in_explorer
from app.ui.prefs import APP, ORG

SETTINGS_KEY_CACHE_MB = "canvasCacheLimitMB"
DEFAULT_CACHE_MB = 2048
AUTOSAVE_DELAY_MS = 2000
IMAGE_FILTER = "图片 (*.png *.jpg *.jpeg *.webp *.bmp *.tif *.tiff)"


class CanvasPage(BaseTaskPage):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.settings = QSettings(ORG, APP)
        self.project_dir: Path | None = None
        self._loading_panel = False
        self._selected_node_id: str | None = None
        self._last_export: str | None = None
        self._last_outputs: dict[str, Any] = {}
        self._last_compare_dialog: CompareDialog | None = None
        self._engine_overrides: dict[str, Any] = {}
        self._build_ui()
        self._autosave_timer = QTimer(self)
        self._autosave_timer.setSingleShot(True)
        self._autosave_timer.setInterval(AUTOSAVE_DELAY_MS)
        self._autosave_timer.timeout.connect(self._do_autosave)
        self._update_project_label()
        self._set_status("新工程（未保存）。从「添加节点」开始搭建链路，例如：输入图 → 蒙版编辑 → 去水印/修复 → 导出。")

    # ---------------- 构建界面 ----------------
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(6)
        head, _hl = header_block(
            "创意画布",
            "把输入图、蒙版编辑、去水印/修复、超分、AI 换装、人脸增强与文生图/文生视频连成处理链；支持分支扇出、批量运行、分支对比、撤销重做、缓存复用与自动保存。",
        )
        root.addWidget(head)

        bar = QHBoxLayout()
        bar.setSpacing(6)
        self.new_btn = self._tb("新建", self._on_new_clicked, "新建空白画布工程")
        self.open_btn = self._tb("打开…", self._on_open_clicked, "打开已有 .jycanvas 工程")
        self.save_btn = self._tb("保存", self.save_project, "保存工程（Ctrl+S）")
        self.add_btn = QToolButton()
        self.add_btn.setText("添加节点 ▾")
        self.add_btn.setToolTip("选择节点类型，添加到画布中央")
        self.add_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(self.add_btn)
        last_cat = None
        for ntype, spec in NODE_TYPES.items():
            if last_cat is not None and spec.category != last_cat:
                menu.addSeparator()
            last_cat = spec.category
            act = menu.addAction(f"{spec.label}（{spec.category}）")
            act.setToolTip(f"添加「{spec.label}」节点")
            act.triggered.connect(lambda checked=False, t=ntype: self.add_node(t))
        self.add_btn.setMenu(menu)
        self.run_btn = self._tb("▶ 运行整条链路", self.run_pipeline, "按拓扑顺序执行（Ctrl+Enter），缓存命中的节点自动跳过")
        self.run_btn.setObjectName("primaryBtn")
        self.batch_btn = self._tb("批量运行…", self._on_batch_clicked, "选择多张图片，依次替换「输入图」节点并重跑整张图，结果导出到 exports/batch/")
        self.compare_btn = self._tb("分支对比", self.open_compare_dialog, "运行后并排对比各分支终点的输出图")
        self.fit_btn = self._tb("适应视图", lambda: self.view.fit_nodes(), "缩放并居中显示全部节点")
        self.prop_chk = QCheckBox("属性面板")
        self.prop_chk.setChecked(True)
        self.prop_chk.setToolTip("显示 / 隐藏右侧属性面板")
        self.prop_chk.toggled.connect(self._on_toggle_panel)
        self.cache_btn = self._tb("清理缓存", self.clear_cache, "清空当前工程 cache/ 目录中的推理缓存")
        self.cache_limit_spin = QSpinBox()
        self.cache_limit_spin.setRange(64, 51200)
        self.cache_limit_spin.setSingleStep(64)
        self.cache_limit_spin.setSuffix(" MB")
        self.cache_limit_spin.setValue(self.cache_limit_mb())
        self.cache_limit_spin.setToolTip("画布推理缓存目录上限（超出后按最久未用自动清理）")
        self.cache_limit_spin.valueChanged.connect(self._on_cache_limit_changed)
        for w in (self.new_btn, self.open_btn, self.save_btn, self.add_btn, self.run_btn, self.batch_btn, self.compare_btn, self.fit_btn, self.prop_chk):
            bar.addWidget(w)
        bar.addStretch(1)
        self.project_label = QLabel("")
        self.project_label.setObjectName("infoLabel")
        self.project_label.setToolTip("当前工程目录")
        bar.addWidget(self.project_label)
        bar.addWidget(self.cache_limit_spin)
        bar.addWidget(self.cache_btn)
        root.addLayout(bar)

        self.progress_bar = self.make_progress_bar()
        root.addWidget(self.progress_bar)

        # 画布 + 属性面板
        splitter = QSplitter(Qt.Orientation.Horizontal, self)
        splitter.setChildrenCollapsible(False)
        self.scene = GraphScene()
        self.view = GraphView(self.scene, self)
        self.minimap = Minimap(self.view)
        self.minimap.setParent(self.view)
        self.view.minimap = self.minimap
        self.view.installEventFilter(self)
        self.minimap.raise_()
        splitter.addWidget(self.view)

        self.panel = QFrame()
        self.panel.setObjectName("sideCard")
        self.panel.setMinimumWidth(260)
        self.panel.setMaximumWidth(300)
        pv = QVBoxLayout(self.panel)
        pv.setContentsMargins(12, 12, 12, 10)
        pv.setSpacing(8)
        title_row = QHBoxLayout()
        title = QLabel("属性")
        title.setObjectName("sectionTitle")
        title_row.addWidget(title)
        title_row.addStretch(1)
        self.panel_collapse_btn = QPushButton("收起")
        self.panel_collapse_btn.setToolTip("收起属性面板")
        self.panel_collapse_btn.clicked.connect(lambda: self.prop_chk.setChecked(False))
        title_row.addWidget(self.panel_collapse_btn)
        pv.addLayout(title_row)

        self.node_title_edit = QLineEdit()
        self.node_title_edit.setPlaceholderText("节点标题")
        self.node_title_edit.setToolTip("修改选中节点标题，回车或失去焦点生效（可撤销）")
        self.node_title_edit.editingFinished.connect(self._on_title_edited)
        pv.addWidget(self.node_title_edit)

        self.node_meta_label = QLabel("")
        self.node_meta_label.setObjectName("infoLabel")
        self.node_meta_label.setWordWrap(True)
        self.node_meta_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        pv.addWidget(self.node_meta_label)

        self.thumb_label = QLabel("")
        self.thumb_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.thumb_label.setMinimumHeight(110)
        self.thumb_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.thumb_label.setToolTip("选中节点缩略图（输入图或最近一次输出）")
        pv.addWidget(self.thumb_label)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._form_host = QWidget()
        self._form = QFormLayout(self._form_host)
        self._form.setContentsMargins(0, 0, 0, 0)
        self._form.setSpacing(6)
        scroll.setWidget(self._form_host)
        pv.addWidget(scroll, 1)

        self.export_label = QLabel("")
        self.export_label.setObjectName("infoLabel")
        self.export_label.setWordWrap(True)
        self.export_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        pv.addWidget(self.export_label)
        self.open_out_btn = QPushButton("打开导出位置")
        self.open_out_btn.setEnabled(False)
        self.open_out_btn.setToolTip("在资源管理器中定位最近一次导出的文件")
        self.open_out_btn.clicked.connect(self._open_export_location)
        pv.addWidget(self.open_out_btn)

        splitter.addWidget(self.panel)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 0)
        splitter.setSizes([780, 280])
        root.addWidget(splitter, 1)

        status_row = self.make_status_area()
        root.addLayout(status_row)

        # 信号
        self.scene.graphChanged.connect(self._on_graph_changed)
        self.scene.selectionChanged.connect(self._on_selection_changed)
        self.scene.edgeRejected.connect(self._on_edge_rejected)
        self.scene.nodeDoubleClicked.connect(self.on_node_double_clicked)
        self.view.saveRequested.connect(self.save_project)
        self.view.runRequested.connect(self.run_pipeline)

    def _tb(self, text: str, slot, tip: str) -> QPushButton:
        btn = QPushButton(text)
        btn.setToolTip(tip)
        btn.clicked.connect(lambda checked=False: slot())
        return btn

    def controls_for_busy(self) -> list:
        return [self.new_btn, self.open_btn, self.save_btn, self.add_btn, self.run_btn, self.batch_btn, self.view, self.cache_btn]

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if obj is self.view and event.type() == QEvent.Type.Resize:
            self._place_minimap()
        return super().eventFilter(obj, event)

    def _place_minimap(self) -> None:
        if hasattr(self, "minimap") and self.minimap is not None:
            self.minimap.move(max(8, self.view.width() - self.minimap.width() - 14), max(8, self.view.height() - self.minimap.height() - 14))
            self.minimap.raise_()

    # ---------------- 工程管理 ----------------
    def canvas_base_dir(self) -> Path:
        return PROJECT_ROOT / "outputs" / "canvas"

    def cache_limit_mb(self) -> int:
        try:
            return max(64, int(self.settings.value(SETTINGS_KEY_CACHE_MB, DEFAULT_CACHE_MB) or DEFAULT_CACHE_MB))
        except Exception:  # noqa: BLE001
            return DEFAULT_CACHE_MB

    def _ensure_project_dir(self) -> Path:
        if self.project_dir is not None:
            return self.project_dir
        base = self.canvas_base_dir()
        base.mkdir(parents=True, exist_ok=True)
        name = time.strftime("画布-%Y%m%d-%H%M%S")
        pdir = cio.project_dir(base, name)
        if pdir.exists():
            pdir = cio.project_dir(base, f"{name}-{uuid.uuid4().hex[:4]}")
        pdir = cio.ensure_project_dirs(pdir)
        self.project_dir = pdir
        self._update_project_label()
        return pdir

    def _update_project_label(self) -> None:
        if self.project_dir is None:
            text = "未保存工程"
        else:
            dirty = " *" if self.is_dirty() else ""
            text = f"{self.project_dir.name}{dirty}"
        self.project_label.setText(text)
        self.project_label.setToolTip(str(self.project_dir) if self.project_dir else "首次保存/导入资源时自动创建 outputs/canvas/ 下的工程目录")

    def is_dirty(self) -> bool:
        return not self.scene.undo_stack.isClean()

    def new_project(self, *, force: bool = False) -> None:
        if self._busy:
            return
        if not force and self.is_dirty():
            ans = QMessageBox.question(self, "新建工程", "当前工程有未保存修改，确定放弃并新建？")
            if ans != QMessageBox.StandardButton.Yes:
                return
        self._autosave_timer.stop()
        self.project_dir = None
        self._last_export = None
        self.export_label.setText("")
        self.scene.new_graph()
        self.view.reset_view()
        self._refresh_thumbnails()
        self._refresh_property_panel()
        self._update_project_label()
        self._set_status("已新建空白工程。")

    def _on_new_clicked(self) -> None:
        self.new_project()

    def save_project(self) -> Path | None:
        if self._busy:
            return self.project_dir
        try:
            pdir = self._ensure_project_dir()
            center = self.view.mapToScene(self.view.viewport().rect().center())
            self.scene.graph.viewport = {"x": round(float(center.x()), 1), "y": round(float(center.y()), 1), "zoom": round(float(self.view.zoom), 3)}
            self.scene.graph.app_version = APP_VERSION
            cio.save_project(self.scene.graph, pdir)
            self.scene.undo_stack.setClean()
            self._autosave_timer.stop()
            self._update_project_label()
            self._set_status(f"已保存：{cio.project_file(pdir)}")
            return pdir
        except Exception as exc:  # noqa: BLE001
            self._set_status(f"保存失败：{exc}")
            return None

    def open_project(self, pdir: str | Path, *, ask_restore: bool = True) -> bool:
        if self._busy:
            return False
        pdir = Path(pdir)
        try:
            graph = cio.load_project(pdir)
            info = cio.autosave_info(pdir)
            if ask_restore and info and info.get("newer_than_main"):
                ans = QMessageBox.question(self, "恢复自动保存", "检测到比工程文件更新的自动保存，是否恢复？")
                if ans == QMessageBox.StandardButton.Yes:
                    try:
                        graph = cio.load_autosave(pdir)
                    except Exception as exc:  # noqa: BLE001
                        self._set_status(f"自动保存读取失败，已使用主工程文件：{exc}")
            self.project_dir = pdir
            self.scene.load_graph(graph)
            vp = graph.viewport or {}
            self.view.set_zoom(float(vp.get("zoom", 1.0) or 1.0))
            self.view.centerOn(float(vp.get("x", 0.0) or 0.0), float(vp.get("y", 0.0) or 0.0))
            self.scene.undo_stack.setClean()
            self._refresh_thumbnails()
            self._refresh_property_panel()
            self._update_project_label()
            self._set_status(f"已打开工程：{pdir.name}")
            return True
        except Exception as exc:  # noqa: BLE001
            self._set_status(f"打开失败：{exc}")
            return False

    def _on_open_clicked(self) -> None:
        if self._busy:
            return
        start = self.project_dir.parent if self.project_dir else self.canvas_base_dir()
        start.mkdir(parents=True, exist_ok=True)
        path, _ = QFileDialog.getOpenFileName(self, "打开创意画布工程", str(start), f"创意画布工程 (*{cio.PROJECT_EXT})")
        if not path:
            return
        p = Path(path)
        self.open_project(p.parent if p.is_file() else p)

    # ---------------- 自动保存 ----------------
    def _on_graph_changed(self) -> None:
        self._autosave_timer.start()
        self._update_project_label()

    def _do_autosave(self) -> None:
        if self._busy or self.project_dir is None:
            return
        try:
            cio.save_autosave(self.scene.graph, self.project_dir)
            self.project_label.setText(f"{self.project_dir.name} · 自动保存 {time.strftime('%H:%M:%S')}")
        except Exception:  # noqa: BLE001
            pass

    # ---------------- 节点操作 ----------------
    def add_node(self, node_type: str, pos: tuple[float, float] | None = None) -> Node | None:
        if self._busy or node_type not in NODE_TYPES:
            return None
        if pos is None:
            center = self.view.mapToScene(self.view.viewport().rect().center())
            n = len(self.scene.graph.nodes) % 6
            pos = (center.x() - 120.0 + n * 26.0, center.y() - 90.0 + n * 22.0)
        node = self.scene.create_node(node_type, pos)
        if node is not None:
            item = self.scene.node_item(node.id)
            if item is not None:
                self.scene.clearSelection()
                item.setSelected(True)
            self._set_status(f"已添加节点：{node.title}（{node_type}）")
        return node

    def _on_edge_rejected(self, msg: str) -> None:
        self._set_status(f"连线无效：{msg}")

    def _mark_downstream_stale(self, node_id: str) -> None:
        g = self.scene.graph
        stack = [node_id]
        seen = {node_id}
        changed = False
        while stack:
            cur = stack.pop()
            for e in g.edges:
                if e.src == cur and e.dst not in seen:
                    seen.add(e.dst)
                    stack.append(e.dst)
                    try:
                        target = g.node(e.dst)
                    except GraphError:
                        continue
                    if target.status != "stale":
                        target.status = "stale"
                        changed = True
                    item = self.scene.node_item(e.dst)
                    if item is not None:
                        item.refresh()
        if changed:
            g.touch()
            self.scene.notify_changed()

    def _on_title_edited(self) -> None:
        if self._loading_panel or self._selected_node_id is None:
            return
        title = self.node_title_edit.text().strip()
        if title:
            self.scene.rename_node(self._selected_node_id, title)

    # ---------------- 属性面板 ----------------
    def _on_toggle_panel(self, checked: bool) -> None:
        self.panel.setVisible(bool(checked))

    def _clear_form(self) -> None:
        while self._form.count():
            item = self._form.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

    def _on_selection_changed(self) -> None:
        try:
            self._refresh_property_panel()
        except RuntimeError:
            # 关闭/销毁阶段 Qt 对象可能已被 C++ 侧释放
            pass

    def _refresh_property_panel(self) -> None:
        nodes = self.scene.selected_nodes()
        if len(nodes) != 1:
            self._selected_node_id = None
            self._loading_panel = True
            try:
                self.node_title_edit.clear()
                self.node_title_edit.setEnabled(False)
                self.thumb_label.clear()
                if len(nodes) > 1:
                    self.node_meta_label.setText(f"已选中 {len(nodes)} 个节点（属性面板仅支持单选编辑）")
                elif self.scene.selected_edges():
                    e = self.scene.selected_edges()[0]
                    self.node_meta_label.setText(f"已选中连线：{e.src}.{e.src_port} → {e.dst}.{e.dst_port}\n按 Delete 删除，Ctrl+Z 撤销。")
                else:
                    self.node_meta_label.setText("未选中节点。单击节点查看和编辑属性；双击输入图/蒙版节点可编辑图片或蒙版。")
                self._clear_form()
            finally:
                self._loading_panel = False
            return

        node = nodes[0]
        self._selected_node_id = node.id
        self._loading_panel = True
        try:
            self.node_title_edit.setEnabled(True)
            self.node_title_edit.setText(node.title or NODE_TYPES[node.type].label)
            self.node_meta_label.setText(self._node_meta_text(node))
            self._paint_thumb(node)
            self._clear_form()
            spec = NODE_TYPES[node.type]
            for key, pspec in spec.params.items():
                label = QLabel(key)
                label.setToolTip(f"参数 {key}")
                w = self._make_param_widget(node, key, pspec)
                self._form.addRow(label, w)
        finally:
            self._loading_panel = False

    def _node_meta_text(self, node: Node) -> str:
        spec = NODE_TYPES[node.type]
        from app.ui.graph.node_item import STATUS_LABELS

        lines = [
            f"类型：{spec.label}（{node.type}）",
            f"状态：{STATUS_LABELS.get(node.status, node.status)}",
        ]
        if node.cache_key:
            lines.append(f"缓存键：{node.cache_key[:16]}")
        if node.params.get("error"):
            lines.append(f"错误：{node.params['error']}")
        return "\n".join(lines)

    def _paint_thumb(self, node: Node) -> None:
        src = self._thumbnail_source(node)
        if src is None:
            self.thumb_label.setPixmap(QPixmap())
            self.thumb_label.setText("（暂无缩略图）")
            return
        pm = QPixmap(str(src))
        if pm.isNull():
            self.thumb_label.setPixmap(QPixmap())
            self.thumb_label.setText("（缩略图读取失败）")
            return
        self.thumb_label.setText("")
        self.thumb_label.setPixmap(pm.scaled(238, 150, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))

    def _make_param_widget(self, node: Node, key: str, pspec: dict[str, Any]) -> QWidget:
        ptype = pspec.get("type")
        value = node.params.get(key, pspec.get("default"))
        if ptype == "asset":
            host = QWidget()
            hl = QHBoxLayout(host)
            hl.setContentsMargins(0, 0, 0, 0)
            hl.setSpacing(4)
            edit = QLineEdit(str(value or ""))
            edit.setReadOnly(True)
            edit.setPlaceholderText("（未选择）")
            edit.setToolTip("资源 ID（实际文件在工程 assets/ 中）")
            btn = QPushButton("选择…")
            btn.setToolTip("选择本地图片并复制到工程 assets/")
            btn.clicked.connect(lambda checked=False, nid=node.id, k=key: self._pick_asset_for_node(nid, k))
            hl.addWidget(edit, 1)
            hl.addWidget(btn)
            return host
        if ptype == "int":
            spin = QSpinBox()
            spin.setRange(int(pspec.get("min", -999999)), int(pspec.get("max", 999999)))
            spin.setValue(int(value if value is not None else pspec.get("default", 0)))
            spin.valueChanged.connect(lambda v, nid=node.id, k=key: self._commit_param(nid, k, int(v)))
            return spin
        if ptype == "float":
            dspin = QDoubleSpinBox()
            dspin.setDecimals(3)
            dspin.setSingleStep(0.05)
            dspin.setRange(float(pspec.get("min", -9999.0)), float(pspec.get("max", 9999.0)))
            dspin.setValue(float(value if value is not None else pspec.get("default", 0.0)))
            dspin.valueChanged.connect(lambda v, nid=node.id, k=key: self._commit_param(nid, k, float(v)))
            return dspin
        if ptype == "choice":
            combo = QComboBox()
            for ch in pspec.get("choices", []):
                combo.addItem(str(ch), ch)
            idx = combo.findData(value)
            if idx < 0:
                idx = combo.findData(pspec.get("default"))
            if idx >= 0:
                combo.setCurrentIndex(idx)
            combo.currentIndexChanged.connect(lambda _i, nid=node.id, k=key, c=combo: self._commit_param(nid, k, c.currentData()))
            return combo
        if ptype == "bool":
            chk = QCheckBox()
            chk.setChecked(bool(value))
            chk.toggled.connect(lambda v, nid=node.id, k=key: self._commit_param(nid, k, bool(v)))
            return chk
        # str
        if ptype == "text" or key == "text":
            te = QPlainTextEdit()
            te.setPlainText(str(value or ""))
            te.setMinimumHeight(80)
            te.textChanged.connect(lambda nid=node.id, k=key, w=te: self._commit_param(nid, k, w.toPlainText()))
            return te
        edit = QLineEdit(str(value or ""))
        edit.editingFinished.connect(lambda nid=node.id, k=key, w=edit: self._commit_param(nid, k, w.text()))
        return edit

    def _commit_param(self, node_id: str, key: str, value: Any) -> None:
        if self._loading_panel or self._busy:
            return
        self.scene.set_param(node_id, key, value)
        self._mark_downstream_stale(node_id)
        try:
            node = self.scene.graph.node(node_id)
        except GraphError:
            return
        if node.status == "done" and node.type in ("inpaint_lama", "upscale", "outfit"):
            # 参数已改，原结果不再对应当前参数
            self.scene.set_node_status(node_id, "idle")
        item = self.scene.node_item(node_id)
        if item is not None:
            item.refresh()
        self._refresh_thumbnail(node_id)

    # ---------------- 资源与蒙版 ----------------
    def _pick_asset_for_node(self, node_id: str, key: str) -> None:
        if self._busy:
            return
        start = Path.home() / "Pictures"
        if not start.exists():
            start = Path.home()
        path, _ = QFileDialog.getOpenFileName(self, "选择图片", str(start), IMAGE_FILTER)
        if path:
            self.assign_asset(node_id, key, Path(path))

    def assign_asset(self, node_id: str, key: str, src_path: str | Path) -> Any:
        """把外部图片复制进工程 assets/ 并写入节点参数（image_input 的 asset_id 或 mask_edit 的 mask_asset_id）。"""
        node = self.scene.graph.node(node_id)
        pdir = self._ensure_project_dir()
        kind = "mask" if key == "mask_asset_id" else "image"
        prefix = "mask_" if kind == "mask" else ""
        asset = cio.import_asset(self.scene.graph, pdir, src_path, kind=kind, prefix=prefix)
        self.scene.set_param(node_id, key, asset.id)
        if node.status in ("done", "failed", "stale"):
            self.scene.set_node_status(node_id, "idle")
        self._mark_downstream_stale(node_id)
        self._refresh_thumbnails()
        self._refresh_property_panel()
        self._set_status(f"已导入{'蒙版' if kind == 'mask' else '图片'}：{asset.rel_path}（{asset.w}x{asset.h}）")
        return asset

    def _preview_rgb_for_node(self, node_id: str) -> np.ndarray | None:
        """为蒙版编辑寻找底图：沿上游 image 输入回溯，优先输入图资源，其次缓存输出。"""
        g = self.scene.graph
        pdir = self.project_dir
        visited: set[str] = set()

        def walk(nid: str) -> np.ndarray | None:
            if nid in visited:
                return None
            visited.add(nid)
            try:
                node = g.node(nid)
            except GraphError:
                return None
            if node.type == "image_input":
                aid = str(node.params.get("asset_id") or "")
                if pdir and aid:
                    try:
                        p = cio.resolve_asset(pdir, g.asset(aid))
                        if p.is_file():
                            return load_rgb(p)
                    except Exception:  # noqa: BLE001
                        return None
                return None
            if pdir and node.cache_key:
                cp = pdir / "cache" / f"{node.cache_key[:16]}.png"
                if cp.is_file():
                    try:
                        return load_rgb(cp)
                    except Exception:  # noqa: BLE001
                        pass
            for e in g.edges:
                if e.dst == nid and e.dst_port == "image":
                    img = walk(e.src)
                    if img is not None:
                        return img
            return None

        return walk(node_id)

    def assign_mask_array(self, node_id: str, mask: np.ndarray) -> Any:
        """把蒙版数组保存为工程 assets PNG 并写回 mask_edit 节点（供界面与测试复用）。"""
        from PIL import Image

        node = self.scene.graph.node(node_id)
        pdir = self._ensure_project_dir()
        tmp_dir = pdir / "cache"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        tmp = tmp_dir / f"tmp_mask_{uuid.uuid4().hex[:8]}.png"
        arr = np.asarray(mask)
        if arr.dtype != np.uint8:
            arr = np.clip(arr, 0, 255).astype(np.uint8)
        Image.fromarray(arr, mode="L").save(tmp, format="PNG")
        try:
            asset = cio.import_asset(self.scene.graph, pdir, tmp, kind="mask", prefix="mask_")
        finally:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
        self.scene.set_param(node_id, "mask_asset_id", asset.id)
        if node.status in ("done", "failed", "stale"):
            self.scene.set_node_status(node_id, "idle")
        self._mark_downstream_stale(node_id)
        self._refresh_thumbnails()
        self._refresh_property_panel()
        self._set_status(f"蒙版已写回工程：{asset.rel_path}")
        return asset

    def open_mask_editor(self, node_id: str) -> bool:
        node = self.scene.graph.node(node_id)
        if self._busy:
            return False
        rgb = self._preview_rgb_for_node(node_id)
        dlg = MaskEditDialog(rgb, parent=self)
        if dlg.exec() != MaskEditDialog.DialogCode.Accepted:
            return False
        mask = dlg.mask()
        if mask is None or not bool(mask.any()):
            self._set_status("未涂抹任何区域，蒙版未改动。")
            return False
        self.assign_mask_array(node_id, mask)
        return True

    def on_node_double_clicked(self, node_id: str) -> None:
        try:
            node = self.scene.graph.node(node_id)
        except GraphError:
            return
        if self._busy:
            return
        if node.type == "image_input":
            self._pick_asset_for_node(node_id, "asset_id")
        elif node.type == "mask_edit":
            self.open_mask_editor(node_id)
        else:
            self._refresh_property_panel()

    # ---------------- 缩略图 ----------------
    def _thumbnail_source(self, node: Node) -> Path | None:
        pdir = self.project_dir
        if pdir is None:
            return None
        g = self.scene.graph
        aid = ""
        if node.type == "image_input":
            aid = str(node.params.get("asset_id") or "")
        elif node.type == "mask_edit":
            aid = str(node.params.get("mask_asset_id") or "")
        if aid:
            try:
                p = cio.resolve_asset(pdir, g.asset(aid))
                if p.is_file():
                    return p
            except Exception:  # noqa: BLE001
                pass
        if node.cache_key:
            cp = pdir / "cache" / f"{node.cache_key[:16]}.png"
            if cp.is_file():
                return cp
        return None

    def _refresh_thumbnails(self) -> None:
        for node in self.scene.graph.nodes:
            item = self.scene.node_item(node.id)
            if item is None:
                continue
            src = self._thumbnail_source(node)
            pm = QPixmap(str(src)) if src is not None else None
            item.set_thumbnail(pm if pm is not None and not pm.isNull() else None)

    def _refresh_thumbnail(self, node_id: str) -> None:
        try:
            node = self.scene.graph.node(node_id)
        except GraphError:
            return
        item = self.scene.node_item(node_id)
        if item is None:
            return
        src = self._thumbnail_source(node)
        pm = QPixmap(str(src)) if src is not None else None
        item.set_thumbnail(pm if pm is not None and not pm.isNull() else None)

    # ---------------- 运行 ----------------
    def run_pipeline(self) -> None:
        if self._busy:
            return
        graph = self.scene.graph
        try:
            execution_plan(graph)
        except GraphError as exc:
            self._set_status(f"无法运行：{exc}")
            return
        pdir = self._ensure_project_dir()
        limit_mb = self.cache_limit_mb()
        engines = dict(self._engine_overrides) if self._engine_overrides else None

        def job(progress, cancel_event):
            return run_chain(graph, pdir, progress=progress, cancel_event=cancel_event, engines=engines, limit_mb=limit_mb)

        self.export_label.setText("")
        self.start_job(job, self._on_run_success)

    def _on_run_success(self, result: Any) -> None:
        res = result if isinstance(result, dict) else {}
        for node in self.scene.graph.nodes:
            item = self.scene.node_item(node.id)
            if item is not None:
                item.refresh()
        self._refresh_thumbnails()
        self._refresh_property_panel()
        self._update_project_label()
        if res.get("batch"):
            self._last_outputs = {}
            items = res.get("items") or []
            ok_n = int(res.get("success", 0) or 0)
            total = int(res.get("total", len(items)) or len(items))
            last_path = None
            for item in items:
                results = item.get("results") or {}
                if results:
                    last_path = next(reversed(list(results.values())), None)
            if last_path:
                self._last_export = last_path
                self.export_label.setText(f"最近导出：{last_path}")
                self.open_out_btn.setEnabled(True)
            if res.get("ok"):
                self._set_status(f"批量运行完成：成功 {ok_n}/{total} 个样本。")
            else:
                err = res.get("error") or "部分样本失败"
                self._set_status(f"批量运行结束：成功 {ok_n}/{total}，{err}。")
            return
        if res.get("ok"):
            self._last_outputs = res.get("outputs") or {}
            cached_n = len(res.get("cached") or [])
            results = res.get("results") or {}
            export_path = next(reversed(list(results.values())), None) if results else None
            self._last_export = export_path
            if len(results) > 1:
                self.export_label.setText(f"已导出 {len(results)} 个结果，最近：{export_path}")
                self.open_out_btn.setEnabled(True)
                self._set_status(f"运行完成（缓存命中 {cached_n} 个节点），共导出 {len(results)} 个结果。")
            elif export_path:
                self.export_label.setText(f"已导出：{export_path}")
                self.open_out_btn.setEnabled(True)
                self._set_status(f"运行完成（缓存命中 {cached_n} 个节点），已导出：{export_path}")
            else:
                self._set_status(f"运行完成（缓存命中 {cached_n} 个节点）。")
        else:
            self._last_outputs = res.get("outputs") or {}
            failed = res.get("failed_node")
            if failed and self.scene.node_item(failed) is not None:
                self.scene.clearSelection()
                self.scene.node_item(failed).setSelected(True)
            self._set_status(f"运行失败：{res.get('error', '未知错误')}")

    # ---------------- 分支对比 ----------------
    def collect_compare_items(self) -> list[tuple[str, Any]]:
        """收集上次运行结果中所有分支终点（叶子节点）的图片输出，供分支对比使用。"""
        graph = self.scene.graph
        runnable = {n.id for n in graph.nodes if NODE_TYPES[n.type].runnable}
        if not runnable or not self._last_outputs:
            return []
        has_out_edges = {e.src for e in graph.edges if e.src in runnable and e.dst in runnable}
        items: list[tuple[str, Any]] = []
        for node in graph.nodes:
            if node.id not in runnable or node.id in has_out_edges:
                continue
            out = (self._last_outputs.get(node.id) or {}).get("ports") or {}
            img = out.get("image")
            if img is None:
                continue
            label = node.title or NODE_TYPES[node.type].label
            items.append((label, img))
        return items

    def open_compare_dialog(self) -> CompareDialog | None:
        items = self.collect_compare_items()
        if not items:
            self._set_status("暂无可对比的分支输出：请先运行包含导出或分支终点的链路。")
            return None
        dlg = CompareDialog(items, self)
        dlg.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self._last_compare_dialog = dlg
        dlg.show()
        self._set_status(f"已打开分支对比（{len(items)} 个分支输出）。")
        return dlg

    # ---------------- 批量运行 ----------------
    def _on_batch_clicked(self) -> None:
        if self._busy:
            return
        files, _ = QFileDialog.getOpenFileNames(self, "选择批量处理的图片", "", IMAGE_FILTER)
        if not files:
            return
        self.run_batch_files(files)

    def run_batch_files(self, paths: list[str] | tuple[str, ...]) -> bool:
        """导入所选图片为工程资源并启动批量运行（每个样本替换「输入图」节点后重跑整图）。"""
        if self._busy:
            return False
        graph = self.scene.graph
        try:
            execution_plan(graph)
        except GraphError as exc:
            self._set_status(f"无法批量运行：{exc}")
            return False
        input_node = next((n for n in graph.nodes if n.type == "image_input"), None)
        if input_node is None:
            self._set_status("无法批量运行：画布中缺少「输入图」节点。")
            return False
        if not paths:
            self._set_status("未选择批量输入图片。")
            return False
        pdir = self._ensure_project_dir()
        asset_ids: list[str] = []
        for p in paths:
            try:
                asset = cio.import_asset(graph, pdir, p, kind="image", prefix="batch_")
            except Exception as exc:  # noqa: BLE001
                self._set_status(f"批量输入导入失败：{p}（{exc}）")
                return False
            asset_ids.append(asset.id)
        limit_mb = self.cache_limit_mb()
        engines = dict(self._engine_overrides) if self._engine_overrides else None

        def job(progress, cancel_event):
            return run_batch(
                graph,
                pdir,
                input_node.id,
                asset_ids,
                progress=progress,
                cancel_event=cancel_event,
                engines=engines,
                limit_mb=limit_mb,
            )

        self.export_label.setText("")
        self.start_job(job, self._on_run_success)
        return True

    def _on_worker_failed(self, message: str) -> None:
        # 不使用阻塞式弹窗，结果统一落在状态栏与节点状态上
        self._set_busy(False)
        self._pending_success = None
        if message == "已取消":
            for node in self.scene.graph.nodes:
                if node.status in ("running", "queued"):
                    node.status = "idle"
                    item = self.scene.node_item(node.id)
                    if item is not None:
                        item.refresh()
            self._set_status("已取消运行，未修改原文件。")
        else:
            for node in self.scene.graph.nodes:
                if node.status in ("running", "queued"):
                    node.status = "idle"
                    item = self.scene.node_item(node.id)
                    if item is not None:
                        item.refresh()
            self._set_status(f"处理失败：{message}")

    # ---------------- 缓存与退出 ----------------
    def _on_cache_limit_changed(self, value: int) -> None:
        self.settings.setValue(SETTINGS_KEY_CACHE_MB, int(value))
        try:
            self.settings.sync()
        except Exception:  # noqa: BLE001
            pass
        self._set_status(f"画布缓存上限已设为 {int(value)} MB（超出后运行/写缓存时按最久未用自动清理）。")

    def _open_export_location(self) -> None:
        if self._last_export:
            try:
                open_in_explorer(self._last_export)
            except Exception as exc:  # noqa: BLE001
                self._set_status(f"无法打开导出位置：{exc}")

    def clear_cache(self) -> None:
        if self._busy:
            return
        if self.project_dir is None:
            self._set_status("当前工程尚未创建缓存目录。")
            return
        try:
            store = CacheStore(self.project_dir / "cache", self.cache_limit_mb())
            n = store.clear()
            self._set_status(f"已清理画布缓存 {n} 个文件。")
        except Exception as exc:  # noqa: BLE001
            self._set_status(f"清理缓存失败：{exc}")

    def shutdown(self) -> None:
        if self._autosave_timer.isActive():
            self._autosave_timer.stop()
        try:
            if self.project_dir is not None and self.is_dirty():
                cio.save_autosave(self.scene.graph, self.project_dir)
        except Exception:  # noqa: BLE001
            pass
        super().shutdown()
