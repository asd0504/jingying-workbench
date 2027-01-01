"""文稿差异高亮：对比净化前后的文本，输出 HTML 高亮与统计。

- 段落/行级先对齐（difflib.SequenceMatcher）
- 被替换的块内再做字符级对比，删除部分用 <del>，新增部分用 <ins>
- 纯函数、不依赖 Qt，可直接用于预览或导出 HTML 报告
"""

from __future__ import annotations

import difflib
import html
from dataclasses import dataclass, field
from typing import Any

_CSS = """
body { font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif; font-size: 10.5pt;
       color: #222; background: #fff; line-height: 1.65; }
h3 { font-size: 11pt; margin: 0 0 8px 0; }
.line { margin: 0 0 2px 0; padding: 1px 4px; border-radius: 3px; white-space: pre-wrap; }
.eq { color: #333; }
.del { background: #ffe3e3; }
.ins { background: #e0f6e4; }
.rep { background: #fff7e0; }
del { color: #b42318; background: #ffd6d6; text-decoration: line-through; }
ins { color: #17663a; background: #c9f2d4; text-decoration: none; }
.summary { font-size: 9.5pt; color: #555; margin: 0 0 10px 0; }
.legend { font-size: 9pt; color: #666; margin-top: 10px; }
.tag-del { color: #b42318; }
.tag-ins { color: #17663a; }
"""


@dataclass
class DiffResult:
    html: str
    deleted_chars: int = 0
    inserted_chars: int = 0
    changed_blocks: int = 0
    before_chars: int = 0
    after_chars: int = 0
    similarity: float = 1.0
    blocks: list[dict[str, Any]] = field(default_factory=list)

    def summary_lines(self) -> list[str]:
        return [
            f"原文 {self.before_chars} 字 → 净化稿 {self.after_chars} 字",
            f"删除 {self.deleted_chars} 字 · 新增 {self.inserted_chars} 字 · 改动 {self.changed_blocks} 处",
            f"文本相似度 {self.similarity * 100:.1f}%",
        ]


def _esc(text: str) -> str:
    return html.escape(text, quote=False)


def _inline_diff(old: str, new: str) -> str:
    """字符级差异 → HTML 片段（保留换行）。"""
    sm = difflib.SequenceMatcher(None, old, new, autojunk=False)
    parts: list[str] = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            parts.append(_esc(old[i1:i2]))
        elif tag == "delete":
            parts.append(f"<del>{_esc(old[i1:i2])}</del>")
        elif tag == "insert":
            parts.append(f"<ins>{_esc(new[j1:j2])}</ins>")
        else:  # replace
            parts.append(f"<del>{_esc(old[i1:i2])}</del>")
            parts.append(f"<ins>{_esc(new[j1:j2])}</ins>")
    return "".join(parts).replace("\n", "<br>")


def diff_documents(before: str, after: str) -> DiffResult:
    """计算净化前后差异并生成带样式的 HTML。"""
    before = before or ""
    after = after or ""
    old_lines = before.splitlines()
    new_lines = after.splitlines()
    sm = difflib.SequenceMatcher(None, old_lines, new_lines, autojunk=False)

    rows: list[str] = []
    blocks: list[dict[str, Any]] = []
    deleted = inserted = changed = 0

    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            for line in old_lines[i1:i2]:
                rows.append(f'<div class="line eq">{_esc(line) if line else "&nbsp;"}</div>')
            blocks.append({"kind": "equal", "lines": i2 - i1})
        elif tag == "delete":
            for line in old_lines[i1:i2]:
                rows.append(f'<div class="line del"><del>{_esc(line) if line else "&nbsp;"}</del></div>')
                deleted += len(line)
            changed += 1
            blocks.append({"kind": "delete", "lines": i2 - i1, "chars": sum(len(x) for x in old_lines[i1:i2])})
        elif tag == "insert":
            for line in new_lines[j1:j2]:
                rows.append(f'<div class="line ins"><ins>{_esc(line) if line else "&nbsp;"}</ins></div>')
                inserted += len(line)
            changed += 1
            blocks.append({"kind": "insert", "lines": j2 - j1, "chars": sum(len(x) for x in new_lines[j1:j2])})
        else:  # replace
            old_block = "\n".join(old_lines[i1:i2])
            new_block = "\n".join(new_lines[j1:j2])
            inner = difflib.SequenceMatcher(None, old_block, new_block, autojunk=False)
            for t2, a1, a2, b1, b2 in inner.get_opcodes():
                if t2 in ("delete", "replace"):
                    deleted += a2 - a1
                if t2 in ("insert", "replace"):
                    inserted += b2 - b1
            rows.append(f'<div class="line rep">{_inline_diff(old_block, new_block)}</div>')
            changed += 1
            blocks.append({
                "kind": "replace",
                "old_lines": i2 - i1,
                "new_lines": j2 - j1,
                "old": old_block,
                "new": new_block,
            })

    similarity = round(sm.ratio(), 4) if (before or after) else 1.0
    res = DiffResult(
        html="",
        deleted_chars=deleted,
        inserted_chars=inserted,
        changed_blocks=changed,
        before_chars=len(before),
        after_chars=len(after),
        similarity=similarity,
        blocks=blocks,
    )
    summary = "；".join(res.summary_lines())
    body = "\n".join(rows) if rows else '<div class="line eq">（无内容）</div>'
    res.html = (
        f"<!DOCTYPE html><html lang=\"zh-CN\"><head><meta charset=\"utf-8\">"
        f"<title>文稿差异报告</title><style>{_CSS}</style></head><body>"
        f"<h3>文稿净化 · 差异高亮</h3>"
        f"<div class=\"summary\">{_esc(summary)}</div>"
        f"{body}"
        f"<div class=\"legend\">图例：<del>红色删除线</del> 为净化时移除的内容；"
        f"<ins>绿色底</ins> 为净化后新增/修正的内容。</div>"
        f"</body></html>"
    )
    return res


def diff_stats(before: str, after: str) -> dict[str, Any]:
    r = diff_documents(before, after)
    return {
        "before_chars": r.before_chars,
        "after_chars": r.after_chars,
        "deleted_chars": r.deleted_chars,
        "inserted_chars": r.inserted_chars,
        "changed_blocks": r.changed_blocks,
        "similarity": r.similarity,
    }


__all__ = ["DiffResult", "diff_documents", "diff_stats"]