# 净影工作台 · 功能扩展方案（分析与依赖调研）

> 日期：2026-12-28  
> 状态：已按本方案落地为 v0.3.0 六模块工作台，并于 v0.4.0 扩展为七模块（+ API 与 MCP）、六套主题、视频/文稿格式转换扩展；视频高清定为 Lanczos「快速高清」，暂不做 AI 超分；在线模式已实现 OpenAI 兼容 API 配置/测试/文本对话与 MCP Server，图像类在线能力待接（见 ONLINE_OFFLINE_PLAN.md）。  
> 现有基础：v0.2.0，图片/视频去水印已可用；环境 Python 3.12.16 + PySide6 6.12.1 + torch 2.11.0+cu128 + FFmpeg 7.1；RTX 4050 Laptop 6GB，内存 15.8GB，J 盘可用 253.6GB。

---

## 1. 总体形态：一个工作台，五个模块

把现有「图片/视频去水印」窗口升级为统一工作台，左侧导航切换模块，右侧复用同一套素材预览区、参数区和底部任务队列：

```
┌──────────────────────────────────────────────────────────────┐
│  净影工作台                                      设备状态 · 设置 │
├────────────┬─────────────────────────────────────────────────┤
│ 去水印      │                                                 │
│ 格式转换    │        素材预览 / 画布 / 对比 / 时间轴             │
│ 视频高清    │                                                 │
│ 分离音视频  │─────────────────────────────────────────────────│
│ AI 换装     │        当前模块参数 · 开始/预览/导出              │
├────────────┴─────────────────────────────────────────────────┤
│  任务队列：素材名 · 类型 · 进度 · 耗时 · 取消/重试（串行占用 GPU）│
└──────────────────────────────────────────────────────────────┘
```

- **公共组件**：文件拖放与批量入队、缩略图/预览画布、参数面板、任务队列（GPU 任务自动串行）、模型管理页（按需下载 + SHA256 + 许可提示）、统一输出规则（默认另存，不覆盖原文件）。
- **代码组织建议**：保留 `app/engines`、`app/runtime` 中已有 LaMa/FFmpeg 能力，把界面拆为 `app/ui/workbench/` + `app/ui/modules/{watermark,convert,hd,av_split,outfit}/`，公共任务服务放 `app/core/job_queue.py`、`model_manager.py`。
- **运行原则**：CPU 类任务（格式转换、音视频分离）可并行；GPU 类任务（去水印、视频高清、AI 换装）进入同一队列串行执行，避免 6GB 显存互相挤爆。

---

## 2. 各功能工作原理与实现方案

### 2.1 格式转换（图片 / 音频 / 视频）

**原理**：解码（decode）→ 可选处理（方向/缩放/色彩/像素格式）→ 编码（encode）→ 封装（mux）。

- **图片**：Pillow/OpenCV 解码；保留 EXIF 方向与透明通道；输出按目标格式决定是否保留 alpha（PNG/WebP 保留，JPG 合成白底）；可调 JPG/WebP/AVIF 质量与尺寸。
- **音频**：FFmpeg 抽取音频流重编码：MP3（libmp3lame）、M4A/AAC、FLAC、WAV（PCM）、OGG（Opus/Vorbis）；可选码率、采样率。
- **视频**：
  - **快速无损（remux）**：`-c copy` 只换容器（MP4/MKV/MOV），不重编码，秒级完成；
  - **重编码转换**：目标容器 + 编码器 + CRF/码率；音频兼容时直通、不兼容时转 AAC。
  - 进度用 `ffmpeg -progress pipe:1 -nostats` 解析，支持取消。
  - 容器编解码匹配：WebM 只放 VP8/VP9/AV1 + Opus/Vorbis；MP4 默认 H.264/H.265 + AAC；GIF/WebP 动图单独处理。

**本机实测可用的 FFmpeg 7.1 编码器**（无需另装 FFmpeg）：

| 类别 | 本地已支持 |
| --- | --- |
| 视频 | libx264、h264_nvenc、libx265、hevc_nvenc、libvpx / libvpx-vp9、libaom-av1、av1_nvenc、mpeg4、wmv2、prores、GIF、libwebp_anim（无 libsvtav1） |
| 音频 | AAC、libmp3lame、FLAC、libopus、libvorbis、pcm_s16le |
| 图片（Pillow 13 实测） | JPG、PNG、WebP、AVIF（Pillow 13 原生已启用）、TIFF、JPEG2000 均内置支持 |

**依赖结论**：

- 不需要 `moviepy`、`ffmpeg-python`、`pydub`、`pillow-avif-plugin`（Pillow 13 已原生 AVIF；FFmpeg 直接 subprocess 管道最稳）。
- 可选新增：`pillow-heif==1.9.0`（Python ≥3.11、要求 Pillow ≥13，正好匹配当前 13.0.0），用于 iPhone 常见的 HEIC/HEIF 转 JPG/PNG；体积小，无模型。

---

### 2.2 视频高清（超分辨率增强）

**原理**：逐帧解码 → 超分放大 → 写回帧序列 → 与音轨重新封装。

提供两档模式：

1. **快速高清（不下载模型）**：FFmpeg `scale=flags=lanczos` 放大 + 轻量 `unsharp` 锐化 / 可选 `hqdn3d` 降噪；速度接近实时（取决于编码），适合只是在播放器/屏幕上更清晰。
2. **AI 超分（Real-ESRGAN）**：
   - 模型：`RealESRGAN_x2plus`（2 倍通用）、`RealESRGAN_x4plus`（4 倍通用）、`RealESRGAN_x4plus_anime_6B`（4 倍动漫）。
   - 流程：FFmpeg rawvideo 管道取帧 → 按 tile（建议 256/384，重叠 16~32px 羽化拼接）送 RRDBNet 推理 → 可选 Lanczos 缩到目标分辨率（例如 4x 后缩到 1080p/4K）→ FFmpeg libx264/libx265 编码 + 原音频直通。
   - 6GB 显存策略：FP16；tile 从 256 起步，OOM 依次降到 192/128；单帧推理，不驻留多帧；显存不足回退 CPU（很慢）。
   - 体验：导出前支持 **3 秒片段预览 + 耗时估算**；整段处理显示帧进度、可取消、临时文件写 J 盘并在结束/取消时清理。

**依赖结论**：

- **不需要安装 `realesrgan` 这个 PyPI 包**：它依赖 `basicsr` + `gfpgan` + `facexlib` + 非 headless 的 opencv-python，在 Python 3.12 / torchvision 0.26 下兼容性风险高且会污染现有环境。
- 直接内置精简版 RRDBNet 网络定义（约 100~150 行 PyTorch 代码），只加载官方 `.pth` 权重；现有 torch/torchvision/numpy/opencv 已足够。
- 权重文件小且官方 GitHub Release 实测可访问（HTTP 200）：

| 权重 | 实测大小 | 用途 |
| --- | --- | --- |
| `RealESRGAN_x2plus.pth` | 67,061,725 bytes（≈64MB） | 通用 2× |
| `RealESRGAN_x4plus.pth` | 67,040,989 bytes（≈64MB） | 通用 4× |
| `RealESRGAN_x4plus_anime_6B.pth` | 17,938,799 bytes（≈17MB） | 动漫/插画 4× |

- 许可：Real-ESRGAN 代码 BSD-3-Clause，权重与第三方组件发布前按官方仓库条款复核。
- **限制要提前说明**：逐帧超分没有时序约束，运动画面可能有轻微纹理闪烁；真正时序一致的视频超分（BasicVSR++/RealBasicVSR）需要 mmcv 系列重依赖且在 6GB 上非常慢，不纳入首版。1080p 长视频 AI 超分预计很慢（参考量级 1~3 fps，需实测后用基准脚本回填），会明确提示耗时估算。

---

### 2.3 分离音视频

**原理**：FFmpeg 解复用（demux）后按流复制，**不重编码、无损且几乎瞬间完成**。

- **提取音频**：`-vn -map 0:a:<track> -c:a copy` → 输出 M4A/原始流；若目标格式不支持原音频编码（如把 PCM 放 M4A）则自动重编码为 AAC/MP3/FLAC/WAV，并在界面提示“无损/转码”。
- **提取无声视频**：`-an -map 0:v:0 -c:v copy` → 输出 MP4/MKV/MOV 等；容器不支持原视频编码时提示并自动重编码（或让用户选目标编码）。
- **一次完成**：同一个源文件同时导出 `_video.mp4` 与 `_audio.m4a/.wav/.mp3`。
- 支持多音轨选择（ffprobe 列出轨道）、批量处理、输出校验（ffprobe 核对轨道数与时长）。

**依赖结论**：零新增依赖，完全使用现有 FFmpeg/ffprobe 封装；只需在 `app/runtime/ffmpeg.py` 增加流探测与 `-progress` 解析。

---

### 2.4 AI 换装（仅限 AI 图）

**原理**：基于**局部重绘（Inpainting）**的服装替换。用户用画笔/矩形圈出要换掉的衣物区域（蒙版内 = 重绘，蒙版外 = 原图像素保持不变），输入新服装描述，扩散模型在蒙版内按提示词生成新衣服；脸、头发、背景、未遮住的皮肤都天然保留。

流程：

```
载入 AI 图 → 确认“此图为 AI 生成”（门禁）
  → 画笔/矩形涂抹衣物区域（后续可加人体解析自动选衣服）
  → 输入服装描述（中文可用，内置中→英提示词模板/简单翻译映射）+ 负面提示词
  → SD1.5 Inpainting（FP16，512×768 或 512×512）
  → 羽化贴回原图 → 前后对比 → 导出 PNG/JPG
```

**技术选型对比（针对 RTX 4050 6GB）**：

| 方案 | 模型/显存 | 6GB 可行性 | 优点 | 问题 | 结论 |
| --- | --- | --- | --- | --- | --- |
| **SD1.5 Inpainting + 文字提示词** | fp16 权重约 2.0GB（UNet 1.64 + TE 0.23 + VAE 0.16）；含 safety checker 约 2.6GB | ✅ 512×768 配合 attention slicing / VAE tiling | 依赖少、速度快、蒙版外像素不变；AI 插画/立绘风格能覆盖常见换装 | 需要用户描述服装；复杂服装版型依赖提示词质量 | **首版推荐** |
| SDXL Inpainting | fp16 权重约 6.6GB（UNet 4.9 + 双文本编码器 1.56 + VAE 0.16） | ⚠️ 超过 6GB，需 CPU offload；本机 15.8GB 内存偏紧，速度慢 | 画质/复杂场景更好 | 权重太大、慢、易爆内存 | 二期可选，不先做 |
| CatVTON（上传衣服图直接穿） | SD1.5 底座 + 注意力权重 189MB + SCHP 255MB + DensePose 244MB ≈ 3.3GB | ✅~⚠️ 可尝试，但需额外人体解析/姿态依赖，Windows 安装复杂 | 可直接用服装参考图 | 许可 **CC-BY-NC-SA-4.0（非商用）**；面向真人试衣而非插画；依赖 detectron2/SCHP 安装麻烦 | 不推荐首版；若必须“服装图输入”再评估 |
| IDM-VTON / OOTDiffusion / FLUX Fill | 7GB~20GB+ | ❌ 6GB 不可行或极慢 | 效果更强 | 显存/依赖/体积超标 | 排除 |

**SD1.5 模型与许可（实测仓库信息）**：

- 仓库：`sd-legacy/stable-diffusion-inpainting`（镜像 `stable-diffusion-v1-5/stable-diffusion-inpainting`），`StableDiffusionInpaintPipeline`。
- 许可：CreativeML OpenRAIL-M（需遵守其使用限制）。
- 仓库总大小 14.18GB，是因为同时放了 `.ckpt`/`.bin`/`.fp16` 多份；**实际只需下载 fp16 组件约 2.0~2.6GB**：
  - UNet fp16：1639.5MB
  - Text Encoder fp16：234.7MB
  - VAE fp16：159.7MB
  - Safety Checker fp16：579.9MB（可选加载，保留便于合规）
- 生成参数建议：steps 24~30，CFG 6.5~7.5，denoise=1.0（整块重绘），DPM++ 2M Karras/Euler a；负面提示词处理畸形与多余衣物。
- 自动衣服选区（可选二期）：`transformers` 已包含 SegFormer 架构，可加载衣服人体解析模型（约百 MB 级）自动生成 upper-clothes/pants/dress 蒙版；首版先用现有画笔/矩形，不增加复杂度。

**“仅限 AI 图”的落实**：

- 进入换装模块前弹出/展示一次性确认，并在每次处理前要求勾选「我确认这是 AI 生成图，非真人照片」。
- 可选做轻量元数据提示：PNG 的 `parameters`/`Software` 等字段命中 Stable Diffusion / NovelAI / Midjourney 等关键词时自动勾选提示；不命中仍由用户显式确认（截图/压缩图元数据常丢失，不能只靠检测）。
- 界面明确说明：不支持真人照片换装/身份仿冒，导出文件可附带 AI 生成标记说明。

**依赖结论（已做 uv dry-run，仅解析未安装）**：

- 新增 Python 包：`diffusers==0.43.0`、`transformers==5.27.1`、`accelerate==1.16.0`、`safetensors==0.8.0`；如后续用 LoRA 再加 `peft==0.22.0`。
- 与当前环境解析结果：**55 个包解析成功，预计新装 39 个**（含 huggingface-hub 2.8.0、tokenizers 0.23.3、regex、tqdm、pydantic 等），**不替换/降级现有 torch 2.11.0+cu128、numpy 2.5.5、PySide6 6.12.1**。
- 模型下载需走 HF 镜像（直连 huggingface.co 在本机超时；`hf-mirror.com` 可访问，实测拉取 LaMa 约 11MB/s），新增下载脚本 + SHA256 校验。
- 磁盘占用：Python 包约 150~300MB + SD1.5 fp16 约 2.6GB（+ 可选衣服解析模型），J 盘剩余 253.6GB，空间充足；不写 C 盘。

---

## 3. 依赖清单汇总（调研结论）

| 功能 | 新增 Python 依赖 | 新增模型/工具 | 备注 |
| --- | --- | --- | --- |
| 工作台框架/任务队列 | 无（PySide6 现有） | 无 | 重构现有 UI 为模块化 |
| 格式转换 | 可选 `pillow-heif==1.9.0` | 无（现有 FFmpeg 7.1 + Pillow 13） | Pillow 13 已确认原生支持 AVIF/WebP/TIFF/JPG2000 |
| 视频高清 | 无（内置精简 RRDBNet 代码） | Real-ESRGAN `x2plus` / `x4plus` / `anime_6B`，合计约 145MB | 不等同于安装 `realesrgan` PyPI 包 |
| 分离音视频 | 无 | 无 | FFmpeg 流复制，无损快速 |
| AI 换装（首版） | `diffusers`、`transformers`、`accelerate`、`safetensors`（可选 `peft`） | SD1.5 Inpainting fp16 约 2.6GB（SFW safety checker 含） | dry-run 无冲突；模型走 HF 镜像 |
| 未来可选 | `peft`（LoRA）、人体解析（SegFormer） | CatVTON（非商用）/ SDXL（需 offload） | 不在首版范围 |

结论：除 AI 换装需要新增一套 diffusers 依赖和约 2.6GB 模型外，其余三项功能几乎都靠现有 FFmpeg + Pillow + PyTorch 完成，不引入臃肿的视频剪辑框架。

---

## 4. 实施顺序建议（待确认后动手）

1. **阶段 A：工作台外壳** — 左侧模块导航、公共预览/参数/任务队列、输出设置；把现有图片/视频去水印迁入「去水印」模块，保持 CLI 与测试通过。
2. **阶段 B：格式转换 + 分离音视频** — 先做无模型、见效快的两项；图片/音频/视频转换 + 无损分离/转码提取 + 批量队列；视需要装 `pillow-heif`。
3. **阶段 C：视频高清** — 快速模式 + Real-ESRGAN AI 超分（x2/x4/anime 切换、tile 自适应、3 秒预览、耗时估算、进度取消），下载 3 个权重并做基准测试。
4. **阶段 D：AI 换装（AI 图）** — 安装 diffusers 依赖 + 下载 SD1.5 fp16；实现 AI 图确认门禁、衣物蒙版（先画笔/矩形）、提示词模板、生成参数、前后对比、导出；实测 6GB 显存与单张耗时；后续再加自动衣服识别/服装参考图路线。
5. **后续**：原计划的去马赛克、模型管理页、PyInstaller + NSIS 安装包。

---

## 5. 需要你确认的点

1. **AI 换装的输入方式**：首版按「文字描述服装 + 画笔蒙版」做（6GB 最稳、最快落地），还是必须支持「上传服装参考图自动穿到角色身上」？（后者要上 CatVTON/IP-Adapter，依赖重且 CatVTON 为非商用许可）
2. **视频高清模型**：是否通用写实（x2plus/x4plus）+ 动漫（anime_6B）三个权重都准备？（合计约 145MB，推荐都装、界面可切换）
3. **实施顺序**：按「工作台外壳 → 格式转换/分离音视频 → 视频高清 → AI 换装」推进是否可以？
4. **输出默认位置**：建议默认另存到原文件同目录（`原名_clean` / `原名_hd` / `原名_converted` 等，不覆盖原文件），需要批量时可选统一输出目录；是否认可？