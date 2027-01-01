"""模型部署页：NVIDIA 4–24GB 显存矩阵、按档位推荐模型、外部后端（Ollama / sd.cpp / ComfyUI）检测、路径配置与 Ollama 按需拉取。"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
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

from app.engines import deploy, model_catalog
from app.runtime.gpu_profile import active_profile, gpu_matrix
from app.ui.pages.shared import BaseTaskPage, MainCard, header_block, open_in_explorer, section_label


class DeployPage(BaseTaskPage):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._status: dict[str, dict] = {}
        self._profile: dict = {}
        self._recommended_models: list[dict] = []
        self.backend_path_edits: dict[str, QLineEdit] = {}
        self.backend_status_labels: dict[str, QLabel] = {}
        self._build_ui()
        self.refresh_all(probe=True)

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(22, 14, 22, 12)
        outer.setSpacing(10)
        outer.addWidget(
            header_block(
                "模型部署",
                "覆盖 NVIDIA 4GB / 6GB / 8GB / 12GB / 16GB / 24GB 六档显存；模型与外部运行时均不随安装包分发、不自动下载，仅在你确认后由本机 Ollama 按需拉取模型。",
            )[0]
        )

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        wrap = QWidget()
        wrap.setObjectName("scrollBody")
        col = QVBoxLayout(wrap)
        col.setContentsMargins(0, 0, 6, 6)
        col.setSpacing(12)
        scroll.setWidget(wrap)
        outer.addWidget(scroll, 1)

        # 当前显卡
        top = MainCard()
        top.body.addWidget(section_label("当前显卡与显存档位"))
        self.profile_label = QLabel("")
        self.profile_label.setObjectName("infoLabel")
        self.profile_label.setWordWrap(True)
        self.profile_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        top.body.addWidget(self.profile_label)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.refresh_btn = QPushButton("重新检测")
        self.refresh_btn.setObjectName("primaryBtn")
        self.refresh_btn.clicked.connect(lambda: self.refresh_all(probe=True))
        self.open_models_btn = QPushButton("打开模型目录")
        self.open_models_btn.setObjectName("secondaryBtn")
        self.open_models_btn.clicked.connect(self._open_models_dir)
        self.copy_diag_btn = QPushButton("复制诊断摘要")
        self.copy_diag_btn.setObjectName("toolBtn")
        self.copy_diag_btn.setToolTip("复制显卡、后端状态与已装模型摘要，便于排查或反馈问题")
        self.copy_diag_btn.clicked.connect(self._on_copy_diagnostics)
        row.addWidget(self.refresh_btn)
        row.addWidget(self.open_models_btn)
        row.addWidget(self.copy_diag_btn)
        row.addStretch(1)
        top.body.addLayout(row)
        col.addWidget(top)

        # 部署就绪清单
        checklist = MainCard()
        checklist.body.addWidget(section_label("部署就绪清单"))
        self.checklist_label = QLabel("")
        self.checklist_label.setObjectName("infoLabel")
        self.checklist_label.setWordWrap(True)
        self.checklist_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        checklist.body.addWidget(self.checklist_label)
        col.addWidget(checklist)

        # 显存矩阵
        matrix = MainCard()
        matrix.body.addWidget(section_label("NVIDIA 4–24GB 显存覆盖矩阵"))
        self.matrix_label = QLabel("")
        self.matrix_label.setObjectName("infoLabel")
        self.matrix_label.setWordWrap(True)
        self.matrix_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        matrix.body.addWidget(self.matrix_label)
        col.addWidget(matrix)

        # 我的推荐
        rec = MainCard()
        rec.body.addWidget(section_label("按当前档位推荐的模型"))
        self.recommend_label = QLabel("")
        self.recommend_label.setObjectName("infoLabel")
        self.recommend_label.setWordWrap(True)
        self.recommend_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        rec.body.addWidget(self.recommend_label)
        self.license_label = QLabel("")
        self.license_label.setObjectName("infoLabel")
        self.license_label.setWordWrap(True)
        self.license_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.license_label.setStyleSheet("color: #e8a33d;")
        rec.body.addWidget(self.license_label)
        hint = QLabel("内置管线模型可在各功能页按需下载；catalog 模型需通过 Ollama / stable-diffusion.cpp / ComfyUI 等外部后端手动部署，本应用不自动下载。标有「非商用 / 有条件 / 待核」的模型仅作目录说明，不提供下载，使用前请核对官方许可。")
        hint.setObjectName("hintLabel")
        hint.setWordWrap(True)
        rec.body.addWidget(hint)
        col.addWidget(rec)

        # 外部后端
        backends = MainCard()
        backends.body.addWidget(section_label("外部后端（可选）"))
        self._backend_desc_labels: dict[str, QLabel] = {}
        self.ollama_start_btn: QPushButton | None = None
        for b in deploy.BACKENDS:
            box = QWidget()
            lay = QVBoxLayout(box)
            lay.setContentsMargins(0, 4, 0, 4)
            lay.setSpacing(4)
            title = QLabel(b["name"])
            title.setObjectName("sectionTitle")
            lay.addWidget(title)
            status = QLabel("检测中…")
            status.setObjectName("infoLabel")
            status.setWordWrap(True)
            status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            lay.addWidget(status)
            path_row = QHBoxLayout()
            path_row.setSpacing(6)
            path_edit = QLineEdit()
            path_edit.setPlaceholderText("可执行文件或安装目录路径（留空则自动查找）")
            path_row.addWidget(path_edit, 1)
            choose_btn = QPushButton("选择…")
            save_btn = QPushButton("保存路径")
            download_btn = QPushButton("下载 / 说明")
            download_btn.setObjectName("toolBtn")
            path_row.addWidget(choose_btn)
            path_row.addWidget(save_btn)
            path_row.addWidget(download_btn)
            if b["id"] == "ollama":
                start_btn = QPushButton("启动服务")
                start_btn.setObjectName("toolBtn")
                start_btn.setToolTip("已安装但服务未运行时，调用本机 ollama serve；不会自动安装或下载任何内容")
                start_btn.clicked.connect(self._on_start_ollama)
                path_row.addWidget(start_btn)
                self.ollama_start_btn = start_btn
            lay.addLayout(path_row)
            hint_lbl = QLabel(b["hint"])
            hint_lbl.setObjectName("hintLabel")
            hint_lbl.setWordWrap(True)
            lay.addWidget(hint_lbl)
            backends.body.addWidget(box)
            self.backend_path_edits[b["id"]] = path_edit
            self.backend_status_labels[b["id"]] = status
            self._backend_desc_labels[b["id"]] = hint_lbl
            choose_btn.clicked.connect(lambda checked=False, bid=b["id"]: self._choose_backend_path(bid))
            save_btn.clicked.connect(lambda checked=False, bid=b["id"]: self._save_backend_path(bid))
            download_btn.clicked.connect(lambda checked=False, url=b["download_url"]: QDesktopServices.openUrl(QUrl(url)))
        col.addWidget(backends)

        # Ollama 本地模型管理（仅用户确认后拉取）
        om = MainCard()
        om.body.addWidget(section_label("Ollama 本地模型（按需拉取）"))
        hint_o = QLabel("模型不随安装包分发、不会静默下载。仅在下方选择模型并点击「拉取所选模型」，核对体积并确认后，才调用本机 Ollama 的 /api/pull 拉取；拉取中可随时点底部「取消」。")
        hint_o.setObjectName("hintLabel")
        hint_o.setWordWrap(True)
        om.body.addWidget(hint_o)
        self.ollama_recommend_label = QLabel("")
        self.ollama_recommend_label.setObjectName("infoLabel")
        self.ollama_recommend_label.setWordWrap(True)
        self.ollama_recommend_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        om.body.addWidget(self.ollama_recommend_label)
        prow = QHBoxLayout()
        prow.setSpacing(6)
        prow.addWidget(QLabel("模型标签"))
        self.pull_tag_combo = QComboBox()
        self.pull_tag_combo.setEditable(True)
        self.pull_tag_combo.setMinimumWidth(200)
        self.pull_tag_combo.setToolTip("可从推荐列表选择，也可手动填写 Ollama 模型标签（如 qwen3:4b）")
        prow.addWidget(self.pull_tag_combo)
        self.pull_btn = QPushButton("拉取所选模型")
        self.pull_btn.setObjectName("primaryBtn")
        self.pull_btn.clicked.connect(self._on_pull_clicked)
        self.copy_cmd_btn = QPushButton("复制安装/拉取命令")
        self.copy_cmd_btn.setObjectName("toolBtn")
        self.copy_cmd_btn.clicked.connect(self._on_copy_commands)
        self.copy_pull_cmd_btn = QPushButton("复制拉取命令")
        self.copy_pull_cmd_btn.setObjectName("toolBtn")
        self.copy_pull_cmd_btn.clicked.connect(self._on_copy_pull_command)
        self.refresh_models_btn = QPushButton("重新检测模型")
        self.refresh_models_btn.setObjectName("toolBtn")
        self.refresh_models_btn.clicked.connect(self._on_recheck_models)
        self.open_ollama_download_btn = QPushButton("打开 Ollama 下载页")
        self.open_ollama_download_btn.setObjectName("secondaryBtn")
        self.open_ollama_download_btn.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl("https://ollama.com/download/windows"))
        )
        prow.addWidget(self.pull_btn)
        prow.addWidget(self.copy_cmd_btn)
        prow.addWidget(self.copy_pull_cmd_btn)
        prow.addWidget(self.refresh_models_btn)
        prow.addWidget(self.open_ollama_download_btn)
        prow.addStretch(1)
        om.body.addLayout(prow)
        self.pull_hint_label = QLabel("")
        self.pull_hint_label.setObjectName("hintLabel")
        self.pull_hint_label.setWordWrap(True)
        om.body.addWidget(self.pull_hint_label)
        col.addWidget(om)

        # 步骤
        steps = MainCard()
        steps.body.addWidget(section_label("部署顺序"))
        self.steps_label = QLabel("")
        self.steps_label.setObjectName("infoLabel")
        self.steps_label.setWordWrap(True)
        self.steps_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        steps.body.addWidget(self.steps_label)
        col.addWidget(steps)
        col.addStretch(1)

        self.progress_bar = self.make_progress_bar()
        outer.addWidget(self.progress_bar)
        outer.addLayout(self.make_status_area())
        self._set_status("模型不会自动下载；请按需配置。")

    def controls_for_busy(self) -> list:
        return [
            getattr(self, "refresh_btn", None),
            getattr(self, "pull_btn", None),
            getattr(self, "ollama_start_btn", None),
            getattr(self, "refresh_models_btn", None),
            getattr(self, "copy_cmd_btn", None),
            getattr(self, "copy_diag_btn", None),
        ]

    def refresh_actions(self) -> None:
        ollama_st = self._status.get("ollama", {}) if isinstance(self._status, dict) else {}
        running = bool(ollama_st.get("running"))
        installed = bool(ollama_st.get("installed"))
        if hasattr(self, "pull_btn"):
            self.pull_btn.setEnabled((not self._busy) and running)
        if hasattr(self, "ollama_start_btn") and self.ollama_start_btn is not None:
            self.ollama_start_btn.setEnabled((not self._busy) and installed and not running)

    # ---------------- 数据刷新 ----------------
    def refresh_all(self, probe: bool = True) -> None:
        prof = active_profile(refresh=True)
        self._profile = prof
        det = prof.get("detected") or prof.get("name", "未知显卡")
        self.profile_label.setText(
            f"设备：{det}（{prof.get('name')}） · 显存 {prof.get('vram_gb', 0):.1f} GB · "
            f"CUDA：{'可用' if prof.get('cuda') else '不可用（CPU 回退）'}\n"
            f"显存档位：{prof.get('vram_label')}（{prof.get('vram_range')}） · "
            f"引擎档位：{prof.get('tier_label')}（{prof.get('tier_range')}）\n"
            f"LaMa 长边：{prof.get('lama_max_side')} px · 换装：{prof.get('outfit_max_side')} px / {prof.get('outfit_steps')} 步\n"
            + "；".join(prof.get("notes", [])[-2:])
        )

        cur = prof.get("vram_tier", "v4")
        lines = []
        for row in gpu_matrix():
            mark = "▶ " if row["key"] == cur else "   "
            lines.append(
                f"{mark}{row['label']}（{row['range']}） · 图像：{' / '.join(row['image'][:2])} · "
                f"视频：{' / '.join(row['video'][:2])}"
            )
        self.matrix_label.setText("\n".join(lines))

        rec = model_catalog.recommendations(prof)
        labels = [
            ("图像生成", "image"), ("视频生成", "video"), ("AI 超分", "upscale"),
            ("去水印/修复", "restore"), ("本地对话", "chat"),
        ]
        rlines = []
        restricted: list[str] = []
        for title, key in labels:
            items = rec.get(key) or []
            if not items:
                rlines.append(f"{title}：当前档位无推荐（可切到在线模式或更高显存档位）")
                continue
            texts = []
            for m in items[:4]:
                status = {"integrated": "已接入", "external": "外部后端", "catalog": "目录"}.get(m["status"], m["status"])
                if model_catalog.is_restricted_license(m):
                    tier = m.get("license_tier", "")
                    short = {"conditional": "有条件许可", "non_commercial": "非商用", "unknown": "许可待核"}.get(tier, "许可待核")
                    texts.append(f"{m['name']}（{m['size']}，{status}，⚠{short}）")
                else:
                    texts.append(f"{m['name']}（{m['size']}，{status}）")
            rlines.append(f"{title}：{'、'.join(texts)}")
        self.recommend_label.setText("\n".join(rlines))

        # 受限许可提示：当前档位推荐里出现 conditional / non_commercial / unknown 时列出
        seen: set[str] = set()
        for key in ("image", "video", "upscale", "restore", "chat"):
            for m in rec.get(key) or []:
                if model_catalog.is_restricted_license(m) and m["id"] not in seen:
                    seen.add(m["id"])
                    restricted.append(f"{m['name']}：{m['license']}（{model_catalog.license_tier_label(m)}）")
        if restricted:
            self.license_label.setText("⚠ 许可提示（不提供自动下载，使用前请核对官方条款）：\n" + "\n".join(restricted))
        else:
            self.license_label.setText("")

        if probe:
            self._status = {s["id"]: s for s in deploy.backend_status_all(timeout=0.25)}
        for bid, st in self._status.items():
            lbl = self.backend_status_labels.get(bid)
            if lbl is not None:
                if bid == "ollama":
                    state = st.get("state") or ("ready" if st.get("running") and st.get("models") else "running_no_models" if st.get("running") else "installed_not_running" if st.get("installed") else "not_installed")
                    state_label = st.get("state_label") or deploy.OLLAMA_STATE_LABELS.get(state, state)
                    icon = "●" if state == "ready" else ("◐" if state in ("running_no_models", "installed_not_running") else "○")
                    mark = f"{icon} {state_label}"
                elif st.get("running"):
                    mark = "✓ 运行中"
                elif st.get("installed"):
                    mark = "✓ 已检测到"
                else:
                    mark = "○ 未配置"
                detail = st.get("detail", "")
                if bid == "ollama":
                    models = st.get("models") or []
                    detail += " · 已安装模型：" + ("、".join(models[:8]) if models else "无")
                    if st.get("checked_at"):
                        detail += f"（检测于 {st['checked_at']}）"
                lbl.setText(f"{mark} · {detail}")
            edit = self.backend_path_edits.get(bid)
            if edit is not None and not edit.hasFocus():
                edit.setText(deploy.saved_backend_path(bid) or st.get("path", ""))

        # Ollama 推荐模型 + 下拉联动
        ollama_st = self._status.get("ollama", {})
        installed_models = ollama_st.get("models") or []
        self._recommended_models = deploy.recommended_ollama_models(prof, installed_models=installed_models)
        om_lines = []
        for item in self._recommended_models:
            flag = "✓ 已安装" if item["installed"] else "○ 未安装"
            lic = "" if model_catalog.license_tier_label({"license_tier": item.get("license_tier", "unknown")}).startswith("宽松") else f"，{item.get('license', '')}"
            om_lines.append(f"{flag} · {item['name']} · {item['tag']}（{item['size']}{lic}）")
        self.ollama_recommend_label.setText(
            "当前档位推荐 Ollama 对话模型：\n" + ("\n".join(om_lines) if om_lines else "当前档位无推荐 Ollama 对话模型。")
        )
        prev_tag = self.pull_tag_combo.currentText().strip()
        tags = [m["tag"] for m in self._recommended_models]
        self.pull_tag_combo.blockSignals(True)
        self.pull_tag_combo.clear()
        for m in self._recommended_models:
            self.pull_tag_combo.addItem(m["tag"])
            idx = self.pull_tag_combo.count() - 1
            self.pull_tag_combo.setItemData(idx, f"{m['name']} · 约 {m['size']} · {'已安装' if m['installed'] else '未安装'}", Qt.ItemDataRole.ToolTipRole)
        self.pull_tag_combo.setEditText(prev_tag or (tags[0] if tags else ""))
        self.pull_tag_combo.blockSignals(False)

        self.checklist_label.setText(self._checklist_text(prof, ollama_st, installed_models))
        self.steps_label.setText("\n".join(self._steps()))
        self.refresh_actions()

    def _checklist_text(self, prof: dict, ollama_st: dict, installed_models: list[str]) -> str:
        state = ollama_st.get("state") or ("ready" if ollama_st.get("running") and installed_models else "running_no_models" if ollama_st.get("running") else "installed_not_running" if ollama_st.get("installed") else "not_installed")
        state_label = ollama_st.get("state_label") or deploy.OLLAMA_STATE_LABELS.get(state, state)
        installed_flag = bool(ollama_st.get("installed"))
        running = bool(ollama_st.get("running"))
        rec_installed = [m for m in self._recommended_models if m.get("installed")]
        default_tag = self._recommended_models[0]["tag"] if self._recommended_models else "qwen3:4b"
        default_size = self._recommended_models[0]["size"] if self._recommended_models else "约 2.5 GB"
        lines = [
            "部署就绪清单（完成后可在「对话助手」本地模式使用；未完成项不会阻塞其他功能）",
            f"{'✅' if prof.get('name') else '⬜'} 1. 检测显卡：{prof.get('detected') or prof.get('name', '未知显卡')} · {prof.get('vram_gb', 0):.1f} GB（{prof.get('vram_label', '')}）",
            f"{'✅' if installed_flag else '⬜'} 2. 安装 Ollama：{state_label}",
            f"{'✅' if running else '⬜'} 3. 启动 Ollama 服务：{'运行中' if running else '未运行（已安装时可点「启动服务」，否则先安装 Ollama）'}",
            f"{'✅' if rec_installed else '⬜'} 4. 拉取对话模型：{'已安装 ' + '、'.join(m['tag'] for m in rec_installed) if rec_installed else f'尚未拉取，推荐 {default_tag}（{default_size}）'}",
        ]
        return "\n".join(lines)

    def _steps(self) -> list[str]:
        return [
            "1. 内置模型（LaMa 去水印 / SD1.5 文生图 / SDXL 换装 / Wan 2.1 离线视频）：到对应功能页点击使用，未下载时会弹窗确认许可证后按需下载。",
            "2. 本地对话：点击下方 Ollama「下载 / 说明」安装 Ollama → 本页点「启动服务」→ 在「Ollama 本地模型」选择推荐模型并点击「拉取所选模型」，核对体积并确认后由 Ollama 拉取（有进度、可取消）→ 到「对话助手」选择已安装模型。",
            "3. GGUF / 更低显存 / CPU 图像与视频：安装 stable-diffusion.cpp，选择 sd.exe 路径后保存；模型文件请按官方仓库说明手动放置。",
            "4. 复杂工作流：可选安装 ComfyUI，启动后本页会检测 http://127.0.0.1:8188 状态。",
            "5. 所有外部后端与模型目录都不会自动下载；模型仅由你手动安装或在本页确认后拉取，卸载应用不会自动删除模型目录（安装卸载时可单独勾选删除模型）。",
        ]

    def _open_models_dir(self) -> None:
        try:
            from app.engines.model_manager import models_dir

            d = Path(models_dir())
            d.mkdir(parents=True, exist_ok=True)
            open_in_explorer(d)
        except Exception as exc:  # noqa: BLE001
            self._set_status(f"打开模型目录失败：{exc}")

    def _choose_backend_path(self, bid: str) -> None:
        current = self.backend_path_edits[bid].text().strip()
        if bid == "comfyui":
            path = QFileDialog.getExistingDirectory(self, "选择 ComfyUI 安装目录", current or str(Path.home()))
        else:
            path, _ = QFileDialog.getOpenFileName(self, "选择可执行文件", current or str(Path.home()), "程序 (*.exe);;所有文件 (*)")
        if path:
            self.backend_path_edits[bid].setText(path)
            self._save_backend_path(bid)

    def _save_backend_path(self, bid: str) -> None:
        try:
            val = deploy.set_backend_path(bid, self.backend_path_edits[bid].text().strip())
        except Exception as exc:  # noqa: BLE001
            self._set_status(f"保存失败：{exc}")
            return
        self._set_status(f"已保存 {bid} 路径：{val or '（已清空，自动查找）'}")
        self.refresh_all(probe=True)

    # ---------------- 复制 / 启动 / 拉取 ----------------
    def _copy_to_clipboard(self, text: str, ok_msg: str) -> None:
        try:
            cb = QApplication.clipboard()
            if cb is not None:
                cb.setText(text)
            self._set_status(ok_msg)
        except Exception as exc:  # noqa: BLE001
            self._set_status(f"复制失败：{exc}")

    def _on_copy_diagnostics(self) -> None:
        try:
            text = deploy.diagnostic_summary(self._profile or None, list(self._status.values()) or None)
        except Exception as exc:  # noqa: BLE001
            self._set_status(f"生成诊断摘要失败：{exc}")
            return
        self._copy_to_clipboard(text, "已复制部署诊断摘要到剪贴板（不含 API Key）。")

    def _current_tag(self) -> str:
        tag = self.pull_tag_combo.currentText().strip()
        if tag:
            return tag
        return self._recommended_models[0]["tag"] if self._recommended_models else "qwen3:4b"

    def _on_copy_commands(self) -> None:
        tag = self._current_tag()
        self._copy_to_clipboard(deploy.install_commands_text(tag), f"已复制 Ollama 安装与拉取命令（示例模型 {tag}）。")

    def _on_copy_pull_command(self) -> None:
        tag = self.pull_tag_combo.currentText().strip()
        if not tag:
            self._set_status("请先选择或填写模型标签（如 qwen3:4b）。")
            return
        try:
            cmd = deploy.pull_command(tag)
        except Exception as exc:  # noqa: BLE001
            self._set_status(f"生成拉取命令失败：{exc}")
            return
        self._copy_to_clipboard(cmd, f"已复制拉取命令：{cmd}")

    def _on_recheck_models(self) -> None:
        if self._busy:
            return
        self.refresh_all(probe=True)
        st = self._status.get("ollama", {})
        self._set_status(f"Ollama 状态：{st.get('state_label', '未知')} · 已安装模型 {len(st.get('models') or [])} 个。")

    def _on_start_ollama(self) -> None:
        if self._busy:
            return

        def job(progress, cancel):
            progress(0, 0, "正在尝试启动 Ollama 服务…")
            return deploy.start_ollama(timeout=8.0)

        def done(res):
            msg = (res or {}).get("message", "") if isinstance(res, dict) else str(res or "")
            self._set_status(msg or "已尝试启动 Ollama 服务。")
            self.refresh_all(probe=True)

        self.start_job(job, done)

    def _on_pull_clicked(self) -> None:
        self.pull_model_tag(self.pull_tag_combo.currentText().strip(), confirm=True)

    def pull_model_tag(self, tag: str, *, confirm: bool = True) -> bool:
        """确认后调用 Ollama 拉取模型；返回是否已启动拉取任务。"""
        tag = (tag or "").strip()
        if self._busy:
            return False
        if not tag:
            self._set_status("请选择或填写要拉取的模型标签（如 qwen3:4b）。")
            return False
        st = self._status.get("ollama", {}) or {}
        if not st.get("running"):
            self._set_status("Ollama 服务未运行：请先安装并启动 Ollama（可点「启动服务」），再拉取模型。")
            return False
        meta = next(
            (m for m in self._recommended_models if deploy.normalize_ollama_tag(m["tag"]) == deploy.normalize_ollama_tag(tag)),
            None,
        )
        size = meta.get("size", "") if meta else ""
        if confirm:
            msg = (
                f"将通过本机 Ollama 拉取模型：{tag}"
                + (f"（约 {size}）" if size else "")
                + "。\n\n模型由 Ollama 从其模型库下载，可能占用数 GB 磁盘空间；拉取过程中可点击底部「取消」中止。是否继续？"
            )
            ans = QMessageBox.question(
                self, "确认拉取模型", msg,
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if ans != QMessageBox.StandardButton.Yes:
                self._set_status("已取消拉取（未下载任何内容）。")
                return False

        def job(progress, cancel):
            def cb(pct, status_text):
                progress(int(pct), 100, f"正在拉取 {tag}（{pct}%）：{status_text}")

            return deploy.pull_model(tag, progress_cb=cb, cancel_event=cancel)

        def done(res):
            self._set_status(f"模型 {tag} 拉取完成，已刷新模型列表。")
            self.refresh_all(probe=True)

        self.start_job(job, done)
        return True

    def _on_worker_failed(self, message: str) -> None:
        # 部署页不弹阻塞对话框，统一用状态栏反馈（与对话助手一致）
        self._set_busy(False)
        self._pending_success = None
        if "取消" in (message or ""):
            self._set_status("已取消拉取，未安装新模型。")
        else:
            self._set_status(f"操作失败：{message}")
        if self._status:
            self.refresh_actions()


__all__ = ["DeployPage"]
