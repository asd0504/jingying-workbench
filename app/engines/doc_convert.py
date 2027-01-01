"""文稿格式转换引擎：DOCX / TXT / MD / HTML / RTF 互转。

与「文稿净化」分开：这里只做结构转换，不清洗 AI 格式/水印，
适合在「格式转换」模块里把一种文稿格式转换成另一种。
支持输入：.docx / .txt / .md / .markdown / .html / .htm / .rtf
支持输出：.docx / .txt / .md / .html / .htm / .rtf
（旧版 .doc 不支持，请先在 Word 中另存为 .docx）
"""

from __future__ import annotations

import html as html_lib
import os
import re
from html.parser import HTMLParser
from pathlib import Path

from app.engines.common import atomic_output, unique_path
from app.engines.doc_clean import Block, _read_text_file, build_clean_docx, extract_document

DOCUMENT_INPUT_SUFFIXES = {".docx", ".txt", ".md", ".markdown", ".html", ".htm", ".rtf"}
DOCUMENT_OUTPUT_SUFFIXES = {".docx", ".txt", ".md", ".html", ".htm", ".rtf"}
DOCUMENT_LABELS = {
    ".docx": "Word 文稿",
    ".txt": "纯文本",
    ".md": "Markdown",
    ".markdown": "Markdown",
    ".html": "HTML 网页",
    ".htm": "HTML 网页",
    ".rtf": "RTF 富文本",
}


# ---------- 读取：各种格式 → 统一 Block 列表 ----------

def _parse_structured_docx(raw: str) -> list[Block]:
    blocks: list[Block] = []
    for line in raw.splitlines():
        m = re.match(r"^\x02H([1-6])\x02(.*)$", line)
        if m:
            text = m.group(2).strip()
            if text:
                blocks.append(Block(kind="heading", text=text, level=int(m.group(1))))
        else:
            text = line.strip()
            if text:
                blocks.append(Block(kind="body", text=text))
    return blocks


def _parse_plain_text(raw: str) -> list[Block]:
    blocks: list[Block] = []
    for line in raw.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        text = line.strip()
        if text:
            blocks.append(Block(kind="body", text=text))
    return blocks


def _parse_markdown(raw: str) -> list[Block]:
    blocks: list[Block] = []
    in_code = False
    code_lines: list[str] = []
    for raw_line in raw.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = raw_line.rstrip()
        stripped = line.strip()
        if stripped.startswith("```") or stripped.startswith("~~~"):
            if in_code:
                for cl in code_lines:
                    if cl.strip():
                        blocks.append(Block(kind="body", text=cl.rstrip()))
                code_lines = []
                in_code = False
            else:
                in_code = True
            continue
        if in_code:
            code_lines.append(line)
            continue
        if not stripped:
            continue
        m = re.match(r"^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$", line)
        if m:
            blocks.append(Block(kind="heading", text=m.group(2).strip(), level=len(m.group(1))))
            continue
        if re.match(r"^\s{0,3}([-*_])(?:\s*\1){2,}\s*$", line):
            continue
        if stripped.startswith("|") and stripped.endswith("|") and stripped.count("|") >= 2:
            if re.match(r"^\|?[\s:|-]+\|?$", stripped):
                continue
            cells = [c.strip() for c in stripped.strip("|").split("|")]
            blocks.append(Block(kind="body", text=" | ".join(c for c in cells if c)))
            continue
        qm = re.match(r"^\s*>\s?(.*)$", line)
        if qm:
            text = qm.group(1).strip()
            if text:
                blocks.append(Block(kind="body", text=text))
            continue
        bm = re.match(r"^\s{0,3}[-*+]\s+(.*)$", line)
        if bm:
            blocks.append(Block(kind="bullet", text=bm.group(1).strip()))
            continue
        nm = re.match(r"^\s{0,3}(\d+)[.)、]\s+(.*)$", line)
        if nm:
            blocks.append(Block(kind="number", text=f"{nm.group(1)}. {nm.group(2).strip()}"))
            continue
        blocks.append(Block(kind="body", text=stripped))
    if in_code:
        for cl in code_lines:
            if cl.strip():
                blocks.append(Block(kind="body", text=cl.rstrip()))
    return blocks


class _HTMLBlockParser(HTMLParser):
    _BLOCK_TAGS = {"p", "div", "section", "article", "blockquote", "pre", "li", "td", "th"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.blocks: list[Block] = []
        self._buf: list[str] = []
        self._skip_depth = 0
        self._heading = 0
        self._list_item = False
        self._table_row: list[str] = []
        self._in_table_cell = False
        self._cell_buf: list[str] = []
        self._in_table = 0

    def _flush(self, kind: str = "body", level: int = 0) -> None:
        text = re.sub(r"\s+", " ", "".join(self._buf)).strip()
        self._buf = []
        if text:
            self.blocks.append(Block(kind=kind, text=text, level=level))

    def handle_starttag(self, tag: str, attrs) -> None:
        tag = tag.lower()
        if tag in ("script", "style", "head"):
            self._skip_depth += 1
            return
        if tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            self._flush()
            self._heading = int(tag[1])
            return
        if tag == "li":
            self._flush()
            self._list_item = True
            return
        if tag == "table":
            self._flush()
            self._in_table += 1
            return
        if tag == "tr" and self._in_table:
            self._table_row = []
            return
        if tag in ("td", "th") and self._in_table:
            self._in_table_cell = True
            self._cell_buf = []
            return
        if tag == "br":
            if self._in_table_cell:
                self._cell_buf.append(" ")
            else:
                self._buf.append(" ")
            return
        if tag in self._BLOCK_TAGS and not self._in_table_cell:
            self._flush()

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in ("script", "style", "head"):
            self._skip_depth = max(0, self._skip_depth - 1)
            return
        if tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            if self._heading:
                self._flush(kind="heading", level=self._heading)
                self._heading = 0
            return
        if tag == "li":
            self._flush(kind="bullet" if self._list_item else "body")
            self._list_item = False
            return
        if tag in ("td", "th") and self._in_table_cell:
            txt = re.sub(r"\s+", " ", "".join(self._cell_buf)).strip()
            if txt:
                self._table_row.append(txt)
            self._cell_buf = []
            self._in_table_cell = False
            return
        if tag == "tr" and self._in_table:
            if self._table_row:
                self.blocks.append(Block(kind="body", text=" | ".join(self._table_row)))
                self._table_row = []
            return
        if tag == "table" and self._in_table:
            self._in_table = max(0, self._in_table - 1)
            return
        if tag in self._BLOCK_TAGS and not self._in_table_cell:
            self._flush()

    def handle_data(self, data: str) -> None:
        if self._skip_depth:
            return
        if self._in_table_cell:
            self._cell_buf.append(data)
        else:
            self._buf.append(data)

    def close(self) -> None:
        super().close()
        self._flush()


def _parse_html(raw: str) -> list[Block]:
    parser = _HTMLBlockParser()
    parser.feed(raw)
    parser.close()
    return parser.blocks


def _decode_rtf_fragment(raw: str) -> str:
    """极简 RTF 文本解码：处理常见 \\uN、\\'hh、\\par 和转义。"""
    # 剥离常见非正文信息组（字体表/颜色表/样式表/文档信息/图片）
    def strip_group(text: str, names: tuple[str, ...]) -> str:
        pattern = re.compile(r"\{\\(?:" + "|".join(names) + r")\b[^{}]*(?:\{[^{}]*\}[^{}]*)*\}")
        prev = None
        while prev != text:
            prev = text
            text = pattern.sub("", text)
        return text

    s = strip_group(raw, ("fonttbl", "colortbl", "stylesheet", "info", "pict", "object", "themedata", "datastore"))
    s = s.replace("\\par", "\n").replace("\\line", "\n").replace("\\tab", "\t")
    s = re.sub(r"\\'([0-9a-fA-F]{2})", lambda m: bytes([int(m.group(1), 16)]).decode("cp1252", errors="ignore"), s)
    s = re.sub(
        r"\\u(-?\d+)\??",
        lambda m: chr(int(m.group(1)) % 65536),
        s,
    )
    s = re.sub(r"\\[a-zA-Z]+-?\d* ?", "", s)
    s = s.replace("\\{", "\x01").replace("\\}", "\x02").replace("\\\\", "\\")
    s = s.replace("{", "").replace("}", "")
    s = s.replace("\x01", "{").replace("\x02", "}")
    s = s.replace("\r", "")
    return s


def _parse_rtf(raw: str) -> list[Block]:
    text = _decode_rtf_fragment(raw)
    return _parse_plain_text(text)


def read_document_blocks(path: str | os.PathLike[str]) -> list[Block]:
    p = Path(path)
    suffix = p.suffix.lower()
    if not p.exists() or not p.is_file():
        raise ValueError(f"文稿文件不存在：{p}")
    if suffix not in DOCUMENT_INPUT_SUFFIXES:
        raise ValueError(f"不支持的文稿输入格式：{suffix}（支持 DOCX/TXT/MD/HTML/RTF）")
    if suffix == ".docx":
        info = extract_document(p)
        return _parse_structured_docx(info.structured_text or info.raw_text)
    raw = _read_text_file(p)
    if suffix in (".md", ".markdown"):
        return _parse_markdown(raw)
    if suffix in (".html", ".htm"):
        return _parse_html(raw)
    if suffix == ".rtf":
        return _parse_rtf(raw)
    return _parse_plain_text(raw)


# ---------- 写出：Block 列表 → 各种格式 ----------

def _write_txt(blocks: list[Block]) -> str:
    parts: list[str] = []
    for b in blocks:
        if b.kind == "bullet":
            parts.append("· " + b.text)
        elif b.kind == "number":
            parts.append(b.text)
        else:
            parts.append(b.text)
    return "\n\n".join(parts) + ("\n" if parts else "")


def _write_markdown(blocks: list[Block]) -> str:
    parts: list[str] = []
    for b in blocks:
        if b.kind == "heading":
            lvl = max(1, min(6, int(b.level or 1)))
            parts.append("#" * lvl + " " + b.text)
        elif b.kind == "bullet":
            parts.append("- " + b.text)
        elif b.kind == "number":
            parts.append(b.text)
        else:
            parts.append(b.text)
    return "\n\n".join(parts) + ("\n" if parts else "")


def _write_html(blocks: list[Block], title: str) -> str:
    body_parts: list[str] = []
    in_ul = False
    for b in blocks:
        if b.kind != "bullet" and in_ul:
            body_parts.append("</ul>")
            in_ul = False
        if b.kind == "heading":
            lvl = max(1, min(6, int(b.level or 1)))
            body_parts.append(f"<h{lvl}>{html_lib.escape(b.text)}</h{lvl}>")
        elif b.kind == "bullet":
            if not in_ul:
                body_parts.append("<ul>")
                in_ul = True
            body_parts.append(f"<li>{html_lib.escape(b.text)}</li>")
        elif b.kind == "number":
            body_parts.append(f'<p class="num">{html_lib.escape(b.text)}</p>')
        else:
            body_parts.append(f"<p>{html_lib.escape(b.text)}</p>")
    if in_ul:
        body_parts.append("</ul>")
    body = "\n".join(body_parts)
    t = html_lib.escape(title or "文档")
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>{t}</title>
<style>
body {{ font-family: "Microsoft YaHei", "PingFang SC", sans-serif; line-height: 1.8; max-width: 860px; margin: 40px auto; padding: 0 24px; color: #222; }}
h1, h2, h3, h4, h5, h6 {{ font-weight: 700; line-height: 1.4; }}
p {{ text-indent: 2em; margin: 0.6em 0; }}
p.num {{ text-indent: 0; margin-left: 2em; }}
ul {{ margin: 0.6em 0; }}
li {{ margin: 0.3em 0; }}
</style>
</head>
<body>
{body}
</body>
</html>
"""


def _rtf_escape(text: str) -> str:
    out: list[str] = []
    for ch in text:
        code = ord(ch)
        if ch in "\\{}":
            out.append("\\" + ch)
        elif ch == "\t":
            out.append("\\tab ")
        elif code < 128:
            out.append(ch)
        elif code <= 0xFFFF:
            out.append(f"\\u{code if code < 32768 else code - 65536}?")
        else:
            # 代理对（emoji 等）
            code2 = code - 0x10000
            hi = 0xD800 + (code2 >> 10)
            lo = 0xDC00 + (code2 & 0x3FF)
            out.append(f"\\u{hi - 65536}?\\u{lo - 65536}?")
    return "".join(out)


def _write_rtf(blocks: list[Block]) -> str:
    lines = [r"{\rtf1\ansi\ansicpg1252\deff0{\fonttbl{\f0 Microsoft YaHei;}}\uc1"]
    for b in blocks:
        text = _rtf_escape(("· " if b.kind == "bullet" else "") + b.text)
        if b.kind == "heading":
            lvl = max(1, min(3, int(b.level or 1)))
            size = {1: 36, 2: 30, 3: 26}[lvl]
            lines.append(rf"\pard\sa160\b\fs{size} {text}\b0\par")
        elif b.kind == "bullet":
            lines.append(rf"\pard\li360\sa80 {text}\par")
        elif b.kind == "number":
            lines.append(rf"\pard\li360\sa80 {text}\par")
        else:
            lines.append(rf"\pard\sa100\fs24 {text}\par")
    lines.append("}")
    return "\n".join(lines)


def convert_document_file(
    input_path: str | os.PathLike[str],
    output_path: str | os.PathLike[str],
    *,
    progress_cb=None,
    cancel_event=None,
) -> Path:
    """把一种文稿格式转换为另一种，不修改源文件。"""
    from app.engines.common import CancelledError

    src = Path(input_path)
    dst = Path(output_path)
    if not src.exists() or not src.is_file():
        raise ValueError(f"源文件不存在：{src}")
    if dst.resolve() == src.resolve():
        raise ValueError("输出路径不能与原文件相同，请另存为新文件。")
    out_suffix = dst.suffix.lower()
    if out_suffix not in DOCUMENT_OUTPUT_SUFFIXES:
        raise ValueError(f"不支持的文稿输出格式：{out_suffix}（支持 DOCX/TXT/MD/HTML/RTF）")
    if cancel_event is not None and cancel_event.is_set():
        raise CancelledError("已取消")
    if progress_cb:
        progress_cb(10, "正在读取文稿…")
    blocks = read_document_blocks(src)
    if cancel_event is not None and cancel_event.is_set():
        raise CancelledError("已取消")
    if progress_cb:
        progress_cb(60, "正在生成目标文稿…")
    if out_suffix == ".docx":
        build_clean_docx(blocks, dst, title=src.stem)
    elif out_suffix == ".txt":
        text = _write_txt(blocks)
        atomic_output(dst, lambda tmp: tmp.write_text(text, encoding="utf-8-sig"))
    elif out_suffix == ".md":
        text = _write_markdown(blocks)
        atomic_output(dst, lambda tmp: tmp.write_text(text, encoding="utf-8"))
    elif out_suffix in (".html", ".htm"):
        text = _write_html(blocks, src.stem)
        atomic_output(dst, lambda tmp: tmp.write_text(text, encoding="utf-8"))
    elif out_suffix == ".rtf":
        text = _write_rtf(blocks)
        atomic_output(dst, lambda tmp: tmp.write_text(text, encoding="ascii", errors="ignore"))
    else:  # pragma: no cover - 上面已校验
        raise ValueError(f"不支持的文稿输出格式：{out_suffix}")
    if progress_cb:
        progress_cb(100, "文稿转换完成")
    return dst


def describe_document(path: str | os.PathLike[str]) -> str:
    p = Path(path)
    suffix = p.suffix.lower()
    size_mb = p.stat().st_size / 1024**2 if p.exists() else 0.0
    label = DOCUMENT_LABELS.get(suffix, suffix)
    try:
        blocks = read_document_blocks(p)
        chars = sum(len(b.text) for b in blocks)
        return f"{label} · {len(blocks)} 段 · {chars} 字 · {size_mb:.2f} MB"
    except Exception:
        return f"{label} · {size_mb:.2f} MB"


def default_converted_document_path(input_path: str | os.PathLike[str], target_suffix: str) -> Path:
    src = Path(input_path)
    return unique_path(src.with_name(src.stem + "_converted" + target_suffix))