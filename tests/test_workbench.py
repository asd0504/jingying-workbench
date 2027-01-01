from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw, PngImagePlugin
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Inches, Pt

from app.engines.doc_clean import (
    build_clean_docx,
    clean_document_file,
    clean_text,
    extract_document,
)
from app.engines.convert import convert_file, media_kind, target_formats_for_kind
from app.engines.quick_hd import compute_target, quick_hd, upscale_image, upscale_video
from app.engines.av_split import split_av
from app.engines.common import probe_av


def test_convert_image_formats(tmp_path: Path, sample_image) -> None:
    src, _ = sample_image
    jpg_out = tmp_path / "out.jpg"
    webp_out = tmp_path / "out.webp"
    saved = convert_file(src, jpg_out, quality=90)
    assert saved == jpg_out and jpg_out.exists() and jpg_out.stat().st_size > 1000
    with Image.open(jpg_out) as im:
        assert im.format == "JPEG"
        assert im.size == (480, 270)
    saved = convert_file(src, webp_out, quality=85)
    assert saved == webp_out and webp_out.stat().st_size > 500
    with Image.open(webp_out) as im:
        assert im.format == "WEBP"
    with pytest.raises(ValueError):
        convert_file(src, src)


def test_convert_video_and_audio(tmp_path: Path, sample_video) -> None:
    src, _ = sample_video
    mkv_out = tmp_path / "out.mkv"
    saved = convert_file(src, mkv_out, fast_copy=True)
    assert saved == mkv_out and mkv_out.stat().st_size > 1000
    info = probe_av(mkv_out)
    assert info["has_video"] and info["has_audio"]
    assert info["width"] == 256 and info["height"] == 144

    mp3_out = tmp_path / "out.mp3"
    saved = convert_file(src, mp3_out)
    assert saved == mp3_out and mp3_out.stat().st_size > 500
    ainfo = probe_av(mp3_out)
    assert ainfo["has_audio"] and not ainfo["has_video"]

    # 目标格式推荐列表与目标类型匹配
    suffixes = [s for s, _ in target_formats_for_kind("video")]
    assert ".mp4" in suffixes and ".mp3" in suffixes
    assert media_kind(src) == "video"


def test_quick_hd_target_and_image(tmp_path: Path, sample_image) -> None:
    assert compute_target(1280, 720, short_side=1080) == (1920, 1080)
    assert compute_target(720, 1280, short_side=1080) == (1080, 1920)
    assert compute_target(720, 1280, scale=1.5) == (1080, 1920)
    assert compute_target(100, 100, scale=2.0) == (200, 200)
    with pytest.raises(ValueError):
        compute_target(1920, 1080, short_side=1080)
    with pytest.raises(ValueError):
        compute_target(0, 100, scale=2.0)

    src, _ = sample_image
    out = tmp_path / "big.png"
    saved = upscale_image(src, out, short_side=540, sharpen=True)
    assert saved == out and out.exists()
    with Image.open(out) as im:
        assert im.size == (960, 540)
        assert im.format == "PNG"
    with pytest.raises(ValueError):
        upscale_image(src, tmp_path / "same.png", short_side=270)


def test_quick_hd_video_short_side_and_scale(tmp_path: Path, sample_video) -> None:
    src, _ = sample_video
    out = tmp_path / "hd_short.mp4"
    saved = quick_hd(src, out, short_side=288, sharpen=True, crf=20)
    assert saved == out
    info = probe_av(out)
    assert info["width"] == 512 and info["height"] == 288
    assert info["has_audio"]

    # 只传 scale 时，默认短边 1080 不应覆盖倍率（256×144 × 2 = 512×288）
    out2 = tmp_path / "hd_scale.mp4"
    saved = quick_hd(src, out2, scale=2.0, sharpen=False)
    assert saved == out2
    info2 = probe_av(out2)
    assert info2["width"] == 512 and info2["height"] == 288
    with pytest.raises(ValueError):
        quick_hd(src, tmp_path / "too_small.mp4", short_side=144)


def test_split_av_outputs(tmp_path: Path, sample_video) -> None:
    src, _ = sample_video
    result = split_av(src, export_video=True, export_audio=True, audio_format="copy", output_dir=tmp_path)
    video_path = Path(result["video"])
    audio_path = Path(result["audio"])
    assert video_path.exists() and audio_path.exists()
    assert "无声" in video_path.name and "音频" in audio_path.name
    vinfo = probe_av(video_path)
    assert vinfo["has_video"] and not vinfo["has_audio"]
    assert vinfo["width"] == 256 and vinfo["height"] == 144
    ainfo = probe_av(audio_path)
    assert ainfo["has_audio"] and not ainfo["has_video"]
    assert ainfo["audio_codec"] == "aac"

    # 再分离一次不能覆盖已有文件
    result2 = split_av(src, export_video=True, export_audio=False, output_dir=tmp_path)
    assert Path(result2["video"]).name != video_path.name
    assert "video" not in [k for k in result2 if k == "audio"]

    mp3 = split_av(src, export_video=False, export_audio=True, audio_format="mp3", output_dir=tmp_path)
    assert Path(mp3["audio"]).suffix == ".mp3"
    assert "video" not in mp3
    assert probe_av(mp3["audio"])["audio_codec"] == "mp3"

    with pytest.raises(ValueError):
        split_av(tmp_path / "missing.mp4")


def test_doc_clean_text_rules() -> None:
    raw = (
        "# 第一章  绪论(测试)\n\n"
        "本文由AI生成\n"
        "这是**第一段**，由AI生成。\n"
        "——本文由AI生成\n"
        "另一段包含（AI生成）标签,和你 好。\n\n"
        "- 第一点 ✨\n"
        "- 第二点\n\n"
        "1. 有序项\n"
        "```python\nprint('hi')\n```\n"
        "<!-- hidden -->\n"
        "> 引用文字\n"
        "| A | B |\n|---|---|\n| 1 | 2 |\n"
    )
    result = clean_text(raw, fix_format=True, remove_ai=True)
    text = result.text
    assert "本文由AI生成" not in text
    assert "由AI生成" not in text and "——" not in text
    assert "AI生成" not in text
    assert "✨" not in text
    assert "**" not in text and "# " not in text and "```" not in text
    assert "hidden" not in text
    assert "第一章  绪论(测试)" not in text
    assert "第一章 绪论（测试）" in text
    assert "另一段包含标签，和你 好。" in text or ("另一段包含标签，和你" in text and "好。" in text)
    assert "· 第一点" in text and "· 第二点" in text
    assert "1. 有序项" in text
    assert "A | B" in text and "1 | 2" in text
    assert result.removed["ai_watermark"] >= 1
    assert result.removed["markdown"] >= 1

    # 仅格式修正：保留 Markdown 标记与 AI 声明，但仍修正标点和空格
    only_fmt = clean_text("你好 ,世界  (测试)", fix_format=True, remove_ai=False)
    assert only_fmt.text.strip() == "你好，世界 （测试）"


def test_doc_clean_docx_watermark_strip_and_layout(tmp_path: Path) -> None:
    src = tmp_path / "draft.docx"
    doc = Document()
    # 页眉加 AI 声明，页脚加文字水印；正文插入一张图片
    doc.sections[0].header.paragraphs[0].text = "本文由AI生成"
    doc.sections[0].footer.paragraphs[0].text = "内部水印"
    doc.add_heading("AI 时代的学习", level=1)
    doc.add_paragraph("这是第 1 段(说明),它包含 多余 空格。")
    pic = Image.new("RGB", (60, 40), (200, 30, 30))
    pic_path = tmp_path / "pic.png"
    pic.save(pic_path)
    doc.add_picture(str(pic_path), width=Inches(0.5))
    doc.add_paragraph("本文由AI生成")
    doc.save(src)

    info = extract_document(src)
    assert any("页眉" in n for n in info.notes)
    assert info.structured_text.startswith("\x02H1\x02")

    out_docx = tmp_path / "clean.docx"
    result = clean_document_file(src, out_docx, fix_format=True, remove_ai=True)
    assert out_docx.exists() and result.output_format == "docx"
    new = Document(out_docx)
    texts = [p.text for p in new.paragraphs if p.text.strip()]
    assert "AI 时代的学习" in texts
    assert any("（说明）" in t for t in texts)
    assert all("AI生成" not in t for t in texts)
    assert new.sections[0].header.paragraphs[0].text == ""
    assert new.sections[0].footer.paragraphs[0].text == ""
    assert len(new.inline_shapes) == 0
    # 标准排版：A4、宋体小四、1.5 倍行距、首行缩进
    normal = new.styles["Normal"]
    assert normal.font.size is not None and normal.font.size.pt == 12
    assert normal.paragraph_format.line_spacing == 1.5
    assert new.sections[0].page_width.cm == pytest.approx(21.0, abs=0.05)
    # 标题段落样式为 Heading 1
    heading = [p for p in new.paragraphs if p.text.strip() == "AI 时代的学习"][0]
    assert heading.style.name.startswith("Heading")

    # 输出 TXT
    out_txt = tmp_path / "clean.txt"
    result2 = clean_document_file(src, out_txt, fix_format=True, remove_ai=True)
    assert out_txt.exists() and result2.output_format == "txt"
    txt = out_txt.read_text(encoding="utf-8-sig")
    assert "AI生成" not in txt and "内部水印" not in txt

    # 两个开关都关闭应拒绝
    with pytest.raises(ValueError):
        clean_document_file(src, tmp_path / "x.txt", fix_format=False, remove_ai=False)
    with pytest.raises(ValueError):
        clean_document_file(tmp_path / "x.doc", tmp_path / "y.txt")


def test_doc_clean_markdown_to_docx(tmp_path: Path) -> None:
    src = tmp_path / "note.md"
    src.write_text("# 标题\n\n段落一，**重点**。\n本文由 AI 生成\n（AI生成）\n", encoding="utf-8")
    out = tmp_path / "note_clean.docx"
    clean_document_file(src, out)
    doc = Document(out)
    texts = [p.text for p in doc.paragraphs if p.text.strip()]
    assert "标题" in texts
    assert not any("AI" in t and "生成" in t for t in texts)


def test_outfit_prompt_and_metadata(tmp_path: Path) -> None:
    from app.engines.outfit import (
        build_outfit_prompts,
        detect_ai_image,
        inpaint_outfit,
        translate_outfit_description,
    )

    assert "dress" in translate_outfit_description("黑色修身连衣裙")
    prompt, negative = build_outfit_prompts("白色衬衫 + 深色长裤")
    assert "white button-up shirt" in prompt and "trousers" in prompt
    assert "lowres" in negative

    plain = tmp_path / "plain.png"
    Image.new("RGB", (64, 64), (128, 128, 128)).save(plain)
    likely, evidence = detect_ai_image(plain)
    assert likely is False and evidence == []

    ai_meta = PngImagePlugin.PngInfo()
    ai_meta.add_text("Software", "Stable Diffusion WebUI")
    ai_png = tmp_path / "ai.png"
    Image.new("RGB", (64, 64), (128, 128, 128)).save(ai_png, pnginfo=ai_meta)
    likely2, evidence2 = detect_ai_image(ai_png)
    assert likely2 is True and evidence2

    arr = np.full((64, 64, 3), 200, dtype=np.uint8)
    mask = np.zeros((64, 64), dtype=np.uint8)
    with pytest.raises(ValueError, match="蒙版太小"):
        inpaint_outfit(arr, mask, "蓝色外套", steps=2, max_side=512)
    mask[10:50, 10:50] = 255
    with pytest.raises(ValueError, match="服装描述"):
        inpaint_outfit(arr, mask, "   ", steps=2, max_side=512)


def test_outfit_offline_generation_if_model_ready(tmp_path: Path) -> None:
    from app.engines.outfit import inpaint_outfit, model_ready

    if not model_ready():
        pytest.skip("SD1.5 inpainting 模型未下载完整，跳过实际生成测试")

    arr = np.full((512, 512, 3), 210, dtype=np.uint8)
    drawing = Image.fromarray(arr)
    d = ImageDraw.Draw(drawing)
    d.rectangle([150, 100, 360, 420], fill=(42, 48, 62))
    arr = np.asarray(drawing, dtype=np.uint8).copy()
    mask = np.zeros((512, 512), dtype=np.uint8)
    mask[100:420, 150:360] = 255

    res = inpaint_outfit(arr, mask, "红色连衣裙", steps=4, guidance=7.0, seed=123, max_side=512)
    out = res["rgb"]
    assert out.shape == arr.shape and out.dtype == np.uint8
    assert res["seed"] == 123
    assert "red dress" in res["prompt"]
    # 蒙版外几乎不改变，蒙版内有变化
    outside = float(np.abs(out.astype(np.int16) - arr.astype(np.int16))[mask == 0].mean())
    inside = float(np.abs(out.astype(np.int16) - arr.astype(np.int16))[mask > 0].mean())
    assert outside < 2.0
    assert inside > 1.0
    Image.fromarray(out).save(tmp_path / "outfit.png")