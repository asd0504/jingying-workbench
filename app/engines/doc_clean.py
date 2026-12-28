"""文稿净化引擎：格式修正 + 去 AI 格式与水印，合并为一个模块输出。

支持输入：.docx / .txt / .md / .markdown
支持输出：.docx（标准中文排版）/ .txt（纯文本）
"""

from __future__ import annotations

import os
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor
from docx.table import Table
from docx.text.paragraph import Paragraph

SUPPORTED_DOC_SUFFIXES = {".docx", ".txt", ".md", ".markdown"}

INVISIBLE_RE = re.compile(r"[\ufeff\u200b-\u200f\u202a-\u202e\u2060\u00ad]")
HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
EMOJI_RE = re.compile(
    "["
    "\U0001F000-\U0001FAFF"
    "\U00002600-\U000027BF"
    "\U0001F1E6-\U0001F1FF"
    "\uFE0F"
    "]"
)

AI_WATERMARK_LINE_PATTERNS = [
    re.compile(
        r"^[（(\[【]?\s*(?:本(?:文|稿|文档|内容)|全文|以上(?:内容|全文)?|此(?:文|内容)|该(?:文|文档))?"
        r"\s*(?:内容)?\s*(?:由|使用|经|系)?\s*(?:AI|A\.I\.|AIGC|人工智能|大模型|ChatGPT|GPT(?:-\d[\w.]*)?|"
        r"Claude|Gemini|豆包|文心一言|通义千问|Kimi|DeepSeek|讯飞星火|智谱清言)"
        r"(?:\s*(?:助手|工具|技术))?\s*(?:生成|创作|撰写|辅助生成|自动生成|合成|输出)(?:内容)?"
        r"\s*[）)\]】]?\s*[。.!！]?$",
        re.I,
    ),
    re.compile(
        r"^[（(\[【]\s*(?:AI|AIGC|人工智能|大模型)\s*(?:生成|创作|辅助生成|自动生成|合成)?(?:内容)?\s*[）)\]】][。.!！]?$",
        re.I,
    ),
    re.compile(r"^(?:AI|AIGC)\s*[-_ ]?\s*(?:generated|生成)(?:\s+content)?[。.!！]?$", re.I),
    re.compile(r"^(?:generated|created|written)\s+by\s+(?:an?\s+)?(?:AI|ChatGPT|GPT|Claude|Gemini|Copilot).*$", re.I),
    re.compile(r"^this\s+(?:content|article|document)\s+(?:was|is)\s+(?:generated|created|written)\s+by\s+AI.*$", re.I),
    re.compile(
        r"^免责声明[：:]\s*(?:本文|本内容|以上内容|此内容)?.*(?:AI|AIGC|人工智能).*(?:生成|创作|合成).*$",
        re.I,
    ),
    re.compile(r"^(?:——|--|—|–)\s*(?:本文|本内容|内容)?\s*(?:由)?\s*(?:AI|AIGC|人工智能).*(?:生成|创作|合成).*$", re.I),
]

AI_INLINE_TAG_RE = re.compile(
    r"[（(\[【]\s*(?:AI|AIGC|人工智能|大模型)\s*(?:生成|创作|辅助生成|自动生成|合成)(?:内容)?\s*[）)\]】]",
    re.I,
)
AI_TRAILING_DASH_RE = re.compile(
    r"\s*(?:——|--|—|–)\s*(?:本(?:文|内容)?\s*)?(?:内容)?\s*由\s*(?:AI|AIGC|人工智能|大模型|ChatGPT|GPT(?:-\d[\w.]*)?|Claude|Gemini|豆包|文心一言|通义千问|Kimi|DeepSeek)(?:\s*[A-Za-z0-9._-]+)?\s*(?:生成|创作|辅助生成|合成)(?:内容)?\s*[。.!！]?\s*$",
    re.I,
)
AI_TRAILING_COMMA_RE = re.compile(
    r"[，,]\s*(?:本(?:文|内容)?\s*)?(?:内容)?\s*由\s*(?:AI|AIGC|人工智能|大模型|ChatGPT|GPT(?:-\d[\w.]*)?|Claude|Gemini|豆包|文心一言|通义千问|Kimi|DeepSeek)(?:\s*[A-Za-z0-9._-]+)?\s*(?:生成|创作|辅助生成|合成)(?:内容)?\s*[。.!！]?\s*$",
    re.I,
)


@dataclass
class Block:
    kind: str = "body"  # heading / body / bullet / number
    text: str = ""
    level: int = 0


@dataclass
class CleanResult:
    blocks: list[Block] = field(default_factory=list)
    text: str = ""
    removed: Counter = field(default_factory=Counter)
    notes: list[str] = field(default_factory=list)

    @property
    def removed_total(self) -> int:
        return int(sum(self.removed.values()))

    def summary_lines(self) -> list[str]:
        labels = {
            "ai_watermark": "AI 水印/声明",
            "ai_tag": "AI 标识标签",
            "markdown": "Markdown/AI 格式标记",
            "emoji": "装饰性 Emoji/符号",
            "invisible": "不可见字符",
            "html": "HTML 注释/标签",
            "whitespace": "排版/标点修正",
            "header_watermark": "页眉页脚水印",
        }
        lines = []
        for key, count in self.removed.items():
            if count:
                lines.append(f"{labels.get(key, key)}：{count} 处")
        return lines


@dataclass
class DocCleanInfo:
    path: str
    suffix: str
    raw_text: str
    structured_text: str = ""
    notes: list[str] = field(default_factory=list)


def _read_text_file(path: Path) -> str:
    data = path.read_bytes()
    for enc in ("utf-8-sig", "utf-16", "gb18030", "big5"):
        try:
            return data.decode(enc)
        except (UnicodeDecodeError, UnicodeError):
            continue
    return data.decode("utf-8", errors="replace")


def extract_document(path: str | os.PathLike[str]) -> DocCleanInfo:
    """读取文稿内容，保留 DOCX 标题级别与页眉页脚水印检测结果。"""
    p = Path(path)
    suffix = p.suffix.lower()
    notes: list[str] = []
    if suffix not in SUPPORTED_DOC_SUFFIXES:
        raise ValueError(f"不支持的文稿格式：{suffix}，支持 DOCX / TXT / MD")
    if suffix == ".docx":
        doc = Document(str(p))
        # 检测页眉/页脚文字或水印图形
        watermark_hits = 0
        for section in doc.sections:
            for label, part in (("页眉", section.header), ("页脚", section.footer)):
                try:
                    xml = part._element.xml.lower()
                except Exception:
                    xml = ""
                has_shape = any(
                    key in xml
                    for key in ("powerpluswatermarkobject", "watermark", "w:pict", "v:shape", "v:imagedata")
                )
                text = "\n".join(par.text for par in part.paragraphs).strip()
                has_ai_text = bool(text and AI_WATERMARK_LINE_PATTERNS[0].match(text.splitlines()[0].strip()))
                if has_shape or has_ai_text:
                    watermark_hits += 1
                    detail = "水印图形/图片" if has_shape else "AI 标识文字"
                    notes.append(f"检测到{label}{detail}，输出将重建为不含页眉页脚的干净文档")
        inline = doc.element.body.xpath(".//*[local-name()='txbxContent']")
        textbox_texts: list[str] = []
        for box in inline:
            for t in box.xpath(".//*[local-name()='t']"):
                if t.text and t.text.strip() and t.text.strip() not in textbox_texts:
                    textbox_texts.append(t.text.strip())
        if textbox_texts:
            notes.append(f"文档含文本框文字 {len(textbox_texts)} 处（将按正文提取）")
        lines: list[str] = []
        seen_textboxes: set[str] = set()
        for child in doc.element.body.iterchildren():
            if child.tag == qn("w:p"):
                par = Paragraph(child, doc)
                text = par.text.strip()
                if not text:
                    # 空段落本身无正文，但可能挂有文本框内容
                    pass
                else:
                    style_name = ""
                    level = 0
                    try:
                        style_name = par.style.name or ""
                    except Exception:
                        pass
                    m = re.match(r"Heading\s+(\d+)", style_name, re.I)
                    if m:
                        level = max(1, min(6, int(m.group(1))))
                    elif style_name.lower() == "title":
                        level = 1
                    lines.append(f"\x02H{level}\x02{text}" if level else text)
                # 正文文本框（常见于 AI 排版稿/水印文字框）：按正文提取，输出重建时不再带文本框
                try:
                    boxes = child.xpath(".//*[local-name()='txbxContent']//*[local-name()='t']")
                except Exception:
                    boxes = []
                for t in boxes:
                    tt = (t.text or "").strip()
                    if tt and tt != text and tt not in seen_textboxes:
                        seen_textboxes.add(tt)
                        lines.append(tt)
            elif child.tag == qn("w:tbl"):
                try:
                    table = Table(child, doc)
                except Exception:
                    continue
                for row in table.rows:
                    cells = []
                    for cell in row.cells:
                        ct = " ".join(pp.text.strip() for pp in cell.paragraphs if pp.text.strip())
                        if ct:
                            cells.append(ct)
                    if cells:
                        lines.append(" | ".join(cells))
        raw = "\n".join(lines)
        display = re.sub(r"\x02H[1-6]\x02", "", raw)
        if watermark_hits:
            notes.append("提示：DOCX 输出只保留净化后的文字与标准排版，原图片/页眉页脚/水印不会带入新文件")
        return DocCleanInfo(path=str(p), suffix=suffix, raw_text=display, structured_text=raw, notes=notes)
    raw = _read_text_file(p)
    return DocCleanInfo(path=str(p), suffix=suffix, raw_text=raw, structured_text=raw, notes=notes)


def _clean_inline(s: str, *, remove_ai: bool, stats: Counter) -> str:
    if remove_ai:
        new = AI_INLINE_TAG_RE.sub("", s)
        if new != s:
            stats["ai_tag"] += 1
            s = new
        new = AI_TRAILING_DASH_RE.sub("", s)
        if new != s:
            stats["ai_watermark"] += 1
            s = new
        new = AI_TRAILING_COMMA_RE.sub("。", s)
        if new != s:
            stats["ai_watermark"] += 1
            s = new
        # Markdown 图片/链接/行内代码/强调/删除线
        orig = s
        s = re.sub(r"!\[([^\]]*)\]\([^)]*\)", "", s)
        s = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", s)
        s = re.sub(r"`([^`]+)`", r"\1", s)
        s = re.sub(r"(\*\*|__)(.+?)\1", r"\2", s)
        s = re.sub(r"~~(.+?)~~", r"\1", s)
        s = re.sub(r"(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)", r"\1", s)
        s = re.sub(r"\\([\\`*_{}\[\]()#+\-.!~])", r"\1", s)
        s = re.sub(r"<br\s*/?>", "\n", s, flags=re.I)
        s = re.sub(r"<[^>]+>", "", s)
        if s != orig:
            stats["markdown"] += 1
        new = EMOJI_RE.sub("", s)
        if new != s:
            stats["emoji"] += max(1, len(s) - len(new))
            s = new
    return s


def _fix_text(s: str, stats: Counter) -> str:
    orig = s
    s = s.replace("\u3000", " ").replace("\xa0", " ")
    s = re.sub(r"[ \t]+", " ", s).strip()
    # 中文之间多余空格
    s = re.sub(r"(?<=[\u4e00-\u9fff])[ \t]+(?=[\u4e00-\u9fff])", "", s)
    # 标点前空格与括号后空格
    s = re.sub(r"\s+([，。；：！？、）】》])", r"\1", s)
    s = re.sub(r"([（【《])\s+", r"\1", s)
    # 中文语境半角标点转全角
    s = re.sub(r"\s+([,;:!?])(?=[\u4e00-\u9fff])", r"\1", s)
    s = re.sub(r"(?<=[\u4e00-\u9fff]),(?=[\u4e00-\u9fff])", "，", s)
    s = re.sub(r"(?<=[\u4e00-\u9fff]);(?=[\u4e00-\u9fff])", "；", s)
    s = re.sub(r"(?<=[\u4e00-\u9fff]):(?=[\u4e00-\u9fff])", "：", s)
    s = re.sub(r"(?<=[\u4e00-\u9fff])\?(?=[\u4e00-\u9fff]|$)", "？", s)
    s = re.sub(r"(?<=[\u4e00-\u9fff])!(?=[\u4e00-\u9fff]|$)", "！", s)
    s = re.sub(r"(?<=[\u4e00-\u9fff])\.(?=[\u4e00-\u9fff]|$)", "。", s)
    # 中文语境半角括号转全角
    s = re.sub(r"\(([^()]*[\u4e00-\u9fff][^()]*)\)", r"（\1）", s)
    # 重复标点收敛
    s = re.sub(r"([，。；：！？])\1+", r"\1", s)
    s = s.strip()
    if s != orig:
        stats["whitespace"] += 1
    return s


def clean_text(raw_text: str, *, fix_format: bool = True, remove_ai: bool = True) -> CleanResult:
    """核心清洗：格式修正与去 AI 格式/水印合并处理。"""
    stats: Counter = Counter()
    notes: list[str] = []
    text = raw_text.replace("\r\n", "\n").replace("\r", "\n")
    if remove_ai:
        no_comments = HTML_COMMENT_RE.sub("", text)
        if no_comments != text:
            stats["html"] += 1
            text = no_comments
    # 不可见字符（始终清理，属于排版修复）
    inv = INVISIBLE_RE.findall(text)
    if inv:
        stats["invisible"] += len(inv)
        text = INVISIBLE_RE.sub("", text)

    blocks: list[Block] = []
    in_code_fence = False
    for raw_line in text.split("\n"):
        line = raw_line.rstrip()
        stripped = line.strip()
        if not stripped:
            continue

        # 代码围栏：去掉围栏行，保留内部文本（属去 AI/Markdown 格式）
        if remove_ai and (stripped.startswith("```") or stripped.startswith("~~~")):
            stats["markdown"] += 1
            in_code_fence = not in_code_fence
            continue
        if in_code_fence:
            cleaned = _clean_inline(stripped, remove_ai=remove_ai, stats=stats)
            if fix_format:
                cleaned = _fix_text(cleaned, stats)
            if cleaned:
                blocks.append(Block(kind="body", text=cleaned))
            continue

        # AI 水印/声明整行
        if remove_ai:
            is_wm = any(p.match(stripped) for p in AI_WATERMARK_LINE_PATTERNS)
            if is_wm:
                stats["ai_watermark"] += 1
                continue

        # DOCX 标题结构化标记
        forced_level = 0
        tm = re.match(r"^\x02H([1-6])\x02(.*)$", stripped)
        if tm:
            forced_level = int(tm.group(1))
            stripped = tm.group(2).strip()
            line = stripped

        # Markdown 标题（格式修正时也转换为规范标题）
        level = 0
        heading_only_md = False
        m = re.match(r"^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$", line)
        if m:
            level = len(m.group(1))
            stripped = m.group(2).strip()
            if remove_ai:
                stats["markdown"] += 1
            heading_only_md = True
        if forced_level:
            level = forced_level
            heading_only_md = True
        # 分隔线
        if remove_ai and re.match(r"^\s{0,3}([-*_])(?:\s*\1){2,}\s*$", line):
            stats["markdown"] += 1
            continue
        # 引用
        if remove_ai and re.match(r"^\s*>\s?", line):
            stripped = re.sub(r"^\s*>\s?", "", line).strip()
            stats["markdown"] += 1
        # Markdown 表格
        if remove_ai and stripped.startswith("|") and stripped.endswith("|") and stripped.count("|") >= 2:
            if re.match(r"^\|?[\s:|-]+\|?$", stripped):
                stats["markdown"] += 1
                continue
            cells = [c.strip() for c in stripped.strip("|").split("|")]
            stripped = " | ".join(c for c in cells if c)
            stats["markdown"] += 1
        # 列表
        bullet = False
        num_text = None
        if remove_ai:
            lm = re.match(r"^(\s{0,3})([-*+])\s+(.*)$", line)
            if lm:
                stripped = lm.group(3).strip()
                bullet = True
                stats["markdown"] += 1
            nm = re.match(r"^(\s{0,3})(\d+)[.)、]\s+(.*)$", line)
            if nm:
                stripped = f"{nm.group(2)}. {nm.group(3).strip()}"
                num_text = stripped
                stats["markdown"] += 1
            bm = re.match(r"^[·•]\s+(.*)$", stripped)
            if bm:
                stripped = bm.group(1).strip()
                bullet = True

        if heading_only_md:
            cleaned = _clean_inline(stripped, remove_ai=remove_ai, stats=stats)
            if fix_format:
                cleaned = _fix_text(cleaned, stats)
                # 保留「第一章 绪论」这类章节序号与标题之间的分隔空格
                cleaned = re.sub(
                    r"^(第[一二三四五六七八九十百千0-9]+[章节部分篇讲])(?=[^\s\W])",
                    r"\1 ",
                    cleaned,
                )
            if cleaned:
                blocks.append(Block(kind="heading", text=cleaned, level=level))
            continue

        cleaned = _clean_inline(stripped, remove_ai=remove_ai, stats=stats)
        if fix_format:
            cleaned = _fix_text(cleaned, stats)
        cleaned = cleaned.strip()
        if not cleaned:
            continue

        if bullet:
            blocks.append(Block(kind="bullet", text=cleaned))
        elif num_text is not None:
            blocks.append(Block(kind="number", text=cleaned))
        else:
            blocks.append(Block(kind="body", text=cleaned))

    # 组装纯文本
    out_parts: list[str] = []
    prev_kind = None
    for b in blocks:
        if b.kind == "bullet":
            part = f"· {b.text}"
        else:
            part = b.text
        if prev_kind in ("bullet", "number") and b.kind in ("bullet", "number"):
            out_parts.append("\n" + part)
        else:
            if out_parts:
                out_parts.append("\n\n" + part)
            else:
                out_parts.append(part)
        prev_kind = b.kind
    clean_plain = "".join(out_parts).strip() + ("\n" if blocks else "")
    return CleanResult(blocks=blocks, text=clean_plain, removed=stats, notes=notes)


def _set_style_font(style, name: str, size: float, bold: bool = False, color: tuple[int, int, int] = (0, 0, 0)) -> None:
    style.font.name = name
    style.font.size = Pt(size)
    style.font.bold = bold
    style.font.color.rgb = RGBColor(*color)
    rpr = style.element.get_or_add_rPr()
    rfonts = rpr.get_or_add_rFonts()
    rfonts.set(qn("w:eastAsia"), name)
    rfonts.set(qn("w:ascii"), name)
    rfonts.set(qn("w:hAnsi"), name)


def _set_run_font(run, name: str = "宋体", size: float = 12, bold: bool = False) -> None:
    run.font.name = name
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.color.rgb = RGBColor(0, 0, 0)
    rpr = run._element.get_or_add_rPr()
    rfonts = rpr.get_or_add_rFonts()
    rfonts.set(qn("w:eastAsia"), name)
    rfonts.set(qn("w:ascii"), name)
    rfonts.set(qn("w:hAnsi"), name)


def build_clean_docx(blocks: list[Block], output_path: str | os.PathLike[str], *, title: str = "") -> Path:
    """按标准中文文稿排版生成新的 DOCX（A4、宋体小四、1.5 倍行距、首行缩进 2 字符）。"""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(f"{out.stem}.part{out.suffix}")
    if tmp.exists():
        tmp.unlink()
    doc = Document()
    section = doc.sections[0]
    section.page_width = Cm(21.0)
    section.page_height = Cm(29.7)
    section.top_margin = Cm(2.54)
    section.bottom_margin = Cm(2.54)
    section.left_margin = Cm(2.54)
    section.right_margin = Cm(2.54)

    normal = doc.styles["Normal"]
    _set_style_font(normal, "宋体", 12, False)
    normal.paragraph_format.line_spacing = 1.5
    normal.paragraph_format.space_after = Pt(4)
    normal.paragraph_format.first_line_indent = Pt(24)
    normal.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY

    for lvl, size in ((1, 18), (2, 15), (3, 14)):
        try:
            st = doc.styles[f"Heading {lvl}"]
            _set_style_font(st, "黑体", size, True)
            st.paragraph_format.first_line_indent = None
            st.paragraph_format.space_before = Pt(12)
            st.paragraph_format.space_after = Pt(6)
            st.paragraph_format.line_spacing = 1.5
            st.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.LEFT
        except KeyError:
            pass

    for b in blocks:
        if b.kind == "heading":
            lvl = max(1, min(3, int(b.level or 1)))
            para = doc.add_paragraph(style=f"Heading {lvl}")
            run = para.add_run(b.text)
            _set_run_font(run, "黑体", {1: 18, 2: 15, 3: 14}[lvl], bold=True)
        elif b.kind == "bullet":
            para = doc.add_paragraph()
            para.paragraph_format.first_line_indent = None
            para.paragraph_format.left_indent = Pt(12)
            run = para.add_run(f"· {b.text}")
            _set_run_font(run, "宋体", 12)
        elif b.kind == "number":
            para = doc.add_paragraph()
            para.paragraph_format.first_line_indent = None
            para.paragraph_format.left_indent = Pt(12)
            run = para.add_run(b.text)
            _set_run_font(run, "宋体", 12)
        else:
            para = doc.add_paragraph()
            run = para.add_run(b.text)
            _set_run_font(run, "宋体", 12)

    cp = doc.core_properties
    cp.author = ""
    cp.last_modified_by = ""
    cp.comments = ""
    cp.keywords = ""
    cp.subject = ""
    cp.title = title or out.stem
    try:
        doc.save(str(tmp))
        if not tmp.exists() or tmp.stat().st_size == 0:
            raise RuntimeError("生成的 DOCX 为空")
        os.replace(tmp, out)
    except BaseException:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
        raise
    return out


@dataclass
class DocCleanResult:
    output_path: str
    clean: CleanResult
    info: DocCleanInfo
    output_format: str


def clean_document_file(
    input_path: str | os.PathLike[str],
    output_path: str | os.PathLike[str],
    *,
    fix_format: bool = True,
    remove_ai: bool = True,
) -> DocCleanResult:
    """读取文稿 → 合并执行格式修正与去 AI 格式/水印 → 写出单个净化结果。"""
    if not fix_format and not remove_ai:
        raise ValueError("请至少勾选「格式修正」或「去 AI 格式与水印」中的一项。")
    info = extract_document(input_path)
    cleaned = clean_text(info.structured_text or info.raw_text, fix_format=fix_format, remove_ai=remove_ai)
    if info.notes:
        cleaned.notes.extend(info.notes)
    out = Path(output_path)
    out_suffix = out.suffix.lower()
    if out_suffix == ".docx":
        if not fix_format:
            # 仍然按干净文档重建，避免把页眉水印带出
            pass
        build_clean_docx(cleaned.blocks, out, title=Path(input_path).stem)
        fmt = "docx"
    elif out_suffix in (".txt", ".md"):
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_name(f"{out.stem}.part{out.suffix}")
        try:
            tmp.write_text(cleaned.text, encoding="utf-8-sig")
            os.replace(tmp, out)
        finally:
            if tmp.exists():
                try:
                    tmp.unlink()
                except OSError:
                    pass
        fmt = "txt"
    else:
        raise ValueError("文稿输出仅支持 .docx 或 .txt")
    return DocCleanResult(output_path=str(out), clean=cleaned, info=info, output_format=fmt)