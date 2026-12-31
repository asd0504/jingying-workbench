"""模型部署页：NVIDIA 4–24GB 显存矩阵、按档位推荐模型、外部后端（Ollama / sd.cpp / ComfyUI）检测与路径配置。"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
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
                "覆盖 NVIDIA 4GB / 6GB / 8GB / 12GB / 16GB / 24GB 六档显存；模型与外部运行时均不随安装包分发、不自动下载。",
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
        row.addWidget(self.refresh_btn)
        row.addWidget(self.open_models_btn)
        row.addStretch(1)
        top.body.addLayout(row)
        col.addWidget(top)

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
                if st.get("running"):
                    mark = "✓ 运行中"
                elif st.get("installed"):
                    mark = "✓ 已检测到"
                else:
                    mark = "○ 未配置"
                detail = st.get("detail", "")
                if bid == "ollama" and st.get("models"):
                    detail += "：" + "、".join(st["models"][:6])
                lbl.setText(f"{mark} · {detail}")
            edit = self.backend_path_edits.get(bid)
            if edit is not None and not edit.hasFocus():
                edit.setText(deploy.saved_backend_path(bid) or st.get("path", ""))
        self.steps_label.setText("\n".join(self._steps()))

    def _steps(self) -> list[str]:
        return [
            "1. 内置模型（LaMa 去水印 / SD1.5 文生图 / SDXL 换装 / Wan 2.1 离线视频）：到对应功能页点击使用，未下载时会弹窗确认许可证后按需下载。",
            "2. 本地对话：点击下方「下载 / 说明」安装 Ollama，启动后到「对话助手」切到本地模式，模型名可填 qwen3:4b（4–6GB）或 qwen3.5:9b（8GB+）。",
            "3. GGUF / 更低显存 / CPU 图像与视频：安装 stable-diffusion.cpp，选择 sd.exe 路径后保存；模型文件请按官方仓库说明手动放置。",
            "4. 复杂工作流：可选安装 ComfyUI，启动后本页会检测 http://127.0.0.1:8188 状态。",
            "5. 所有外部后端与模型目录都不会自动下载，需你手动安装；卸载应用不会自动删除模型目录（安装卸载时可单独勾选删除模型）。",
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


__all__ = ["DeployPage"]