# 净影 · 去水印与去马赛克工具 — 底层架构与运行原理

> 项目代号：净影（暂定）  
> 项目路径：`J:\dev\watermark-mosaic-studio`  
> 版本：v0.1 架构方案（2026-12-28）  
> 状态：M0 立项与架构梳理完成，尚未安装依赖、尚未写业务代码

---

## 1. 项目定位与边界

### 1.1 做什么

一款**本地离线运行**的桌面软件，面向图片与视频：

| 能力 | 说明 | 优先级 |
| --- | --- | --- |
| 图片去水印 | 手动涂抹/框选/套索圈出水印区域，AI 补全背景（文字、Logo、半透明水印） | M1（MVP） |
| 批量图片去水印 | 同一套选区模板应用到一组图片，队列处理 | M1 |
| 视频去水印 | 固定水印选区，或移动水印关键帧跟踪；逐帧修复并保留原音频 | M2 |
| 去马赛克（图片） | 识别马赛克块大小，通用纹理超分 / 人脸修复 | M3 |
| 去马赛克（视频） | 逐帧修复 + 人脸/区域稳定，降低闪烁 | M3 |
| 自动识别水印区域 | OCR 文本行 + 简单 Logo 候选，减少手动画选区 | M4（可选） |
| 隐私打码（加马赛克） | 手动/自动人脸、车牌打码或高斯模糊，给视频/图片加马赛克 | M4（可选） |

### 1.2 关键限制（必须诚实面对）

- **去水印是补全，不是还原**：被水印遮住的原始像素已经丢失，模型只能根据周围纹理生成“看起来合理”的内容。大面积遮挡、复杂纹理、人脸/文字区域可能留下痕迹。
- **去马赛克是不可逆的**：马赛克是信息论意义上的有损处理。AI 可以重建看似合理的人脸或纹理，但**不能还原真实身份、真实文字、真实车牌**；重马赛克（大块）效果非常有限。
- **合规边界**：仅处理自己拍摄、自己拥有版权或已获授权的素材；不得用于去除他人作品版权水印后分发，不得用于破解他人隐私打码。软件本地运行、不上传，首次导出前给出一次性提示。
- **平台策略**：v1 只做 Windows 10/11 桌面端。本机是 RTX 4050 Laptop 6GB，移动端跑不动这些模型，不做 Android/iOS 重推理。

---

## 2. 技术选型结论

### 2.1 推荐栈

| 层 | 选型 | 理由 |
| --- | --- | --- |
| 语言/运行时 | Python 3.12（uv 管理虚拟环境） | 图像/视频/AI 模型生态最完整，开发迭代最快 |
| 桌面 GUI | PySide6（Qt 6） | 成熟的文件拖放、画布、时间轴、任务队列控件；Windows 打包成熟 |
| 图像处理 | OpenCV（headless）+ NumPy + Pillow + SciPy | 框选/笔刷/蒙版、形态学、滤波、EXIF、图像读写 |
| AI 推理 | PyTorch + torchvision（CUDA 版） | LaMa / ProPainter / Real-ESRGAN / CodeFormer 等模型原生 PyTorch，6GB 显存可用 FP16 + 分块 |
| 视频 I/O | 系统 FFmpeg 7.1（`ffmpeg.exe` / `ffprobe.exe`） | 解码/编码/封装/音轨直通，支持 `libx264`、`libx265`、`h264_nvenc` |
| 打包 | PyInstaller（onedir）+ NSIS 安装包 | 与现有校园课表项目同一套 NSIS 工具链，生成安装包和免安装目录 |
| 测试 | pytest + pytest-qt | 核心管线与界面分别测试 |

### 2.2 为什么不直接用 Tauri 2 + Rust

- 模型生态（LaMa、ProPainter、Real-ESRGAN、CodeFormer）都在 Python/PyTorch；Rust 侧要么自己重写推理和前后处理，要么仍然启一个 Python sidecar，等于同时维护两套运行时。
- 视频逐帧修复需要大量张量操作和动态分块，Python + PyTorch 代码量最少、排查最快。
- 架构上把 **UI（PySide6）→ 应用服务（任务/项目）→ 引擎（模型/FFmpeg）** 分层；如果以后想要 Tauri 的界面风格，可以保留 Python 引擎按 JSON 任务协议暴露，替换表现层即可，核心不用重写。

### 2.3 已确认的本机环境（2026-12-28 实测）

| 项 | 结果 | 对项目的影响 |
| --- | --- | --- |
| GPU | NVIDIA GeForce RTX 4050 Laptop GPU，6141 MiB（6GB），驱动 621.14 | FP16 + 分块推理；不能直接跑全尺寸 ProPainter / SDXL |
| C 盘 | 仅剩约 5.0 GB | **虚拟环境、uv 缓存、模型、临时帧全部放 J 盘** |
| J 盘 | 剩余约 261.7 GB | 项目、`.venv`、`models/`、缓存、输出都放 J 盘 |
| FFmpeg | `C:\Users\chuqi\.local\ffmpeg\bin\ffmpeg.exe`，7.1-essentials | 已验证含 `libx264`、`libx265`、`h264_nvenc`、`h264_amf`、`h264_qsv` |
| ffprobe | 同目录 `ffprobe.exe` | 读取分辨率、帧率、时长、音轨、旋转信息 |
| uv | `C:\Users\chuqi\.local\bin\uv.exe` | 创建项目 `.venv` 并安装依赖；需设置 `UV_CACHE_DIR=J:\dev\.cache\uv` |
| Python | 不在全局 PATH | 由 uv 安装/托管 3.12 解释器，不依赖系统 Python |
| Git / NSIS | `J:\dev\tools\Git`、`J:\dev\tools\nsis\3.10\nsis-3.10` | 版本管理、后续 Windows 安装包 |

---

## 3. 分层架构

```
┌────────────────────────────────────────────────────────────────────┐
│ 表现层 app/ui（PySide6）                                            │
│  MainWindow / MediaCanvas（图片画布·笔刷·框选·套索） / VideoTimeline │
│  MaskPanel / ModelPanel / JobQueuePanel / ExportDialog / Settings  │
├────────────────────────────────────────────────────────────────────┤
│ 应用服务层 app/core                                                 │
│  ProjectStore（非破坏式工程） / JobManager（队列·取消·恢复）          │
│  CommandHistory（撤销/重做） / PreviewCache（低清预览缓存）           │
├────────────────────────────────────────────────────────────────────┤
│ 引擎管线层 app/engines                                              │
│  InpaintEngine：LaMa 图片修复 / 视频逐帧修复 / ProPainter 精细模式   │
│  RestoreEngine：Real-ESRGAN 通用纹理 / CodeFormer/GFPGAN 人脸        │
│  AddMosaicEngine：像素化/高斯模糊（可选）                            │
│  Detectors（可选）：RapidOCR 文本水印 / 人脸 / 车牌 / 马赛克网格检测  │
│  Tracker：CSRT/KCF + 光流 + 关键帧，用于移动水印/移动区域跟踪         │
├────────────────────────────────────────────────────────────────────┤
│ 运行时支撑 app/runtime                                              │
│  DeviceManager（CUDA/CPU 探测） / VramGuard（预算·分块·OOM 重试）     │
│  ModelRegistry（模型清单·按需下载·SHA256 校验·LRU 卸载）              │
│  FFmpegRunner（探测·解码管道·编码·音轨直通·进度·取消）                │
├────────────────────────────────────────────────────────────────────┤
│ 系统与外部依赖                                                       │
│  FFmpeg/ffprobe · PyTorch CUDA · 模型权重（models/） · Windows 文件框 │
└────────────────────────────────────────────────────────────────────┘
```

### 3.1 模块目录规划

```
watermark-mosaic-studio/
├─ PROJECT.md                 # 工作记忆：状态/决策/环境/下一步
├─ README.md                  # 项目说明
├─ pyproject.toml             # 依赖与工具配置
├─ .gitignore
├─ docs/
│  └─ ARCHITECTURE.md         # 本文件
├─ models/                   # 模型权重（不进 git，按需下载）
│  └─ README.md               # 模型清单与许可说明
├─ app/
│  ├─ main.py                 # 入口：QApplication + MainWindow
│  ├─ ui/                     # 窗口、画布、时间轴、任务队列
│  ├─ core/                   # 工程数据、任务、撤销栈、导出
│  ├─ engines/                # 修复/还原/打码/跟踪/检测引擎
│  └─ runtime/                # 设备、显存、模型仓库、FFmpeg 封装
├─ tests/                     # 单测 + 样本素材（小文件）
├─ scripts/                   # 模型下载、打包、基准测试脚本
├─ assets/                    # 图标、示例 UI 资源
└─ outputs/                   # 默认导出目录（不进 git）
```

---

## 4. 核心数据模型（非破坏式）

所有处理都**不修改原文件**。编辑状态保存为工程的 sidecar 文件（`xxx.wmproj.json`），图片/视频只记录路径与选区，导出另存为新文件。

```jsonc
// JobSpec：一次处理任务（运行前落盘，崩溃后可恢复）
{
  "id": "job_20261228_001",
  "media": {
    "path": "D:/素材/demo.mp4",
    "type": "video",            // image | video
    "width": 1920, "height": 1080,
    "fps": 30.0, "duration": 12.5,
    "rotation": 0,
    "hasAudio": true
  },
  "mode": "video_inpaint",      // image_inpaint | video_inpaint | image_restore | video_restore | add_mosaic
  "regions": [
    // 水印/马赛克 ROI：按帧区间或全时段；坐标基于原始分辨率
    { "t0": 0.0, "t1": 12.5, "x": 1520, "y": 40, "w": 360, "h": 90,
      "track": "static",        // static | track（关键帧跟踪）
      "keyframes": []           // [{t, x, y, w, h}] 用于移动水印
    }
  ],
  "mask": { "kind": "rect+brush", "feather": 4, "dilate": 6 },
  "engine": {
    "inpaint": "lama",          // lama | propainter
    "restore": "realesrgan",    // realesrgan | codeformer | gfpgan
    "device": "cuda:0",         // 自动回退 cpu
    "fp16": true,
    "tile": 512,
    "quality": "high"           // preview | high
  },
  "output": {
    "dir": "D:/素材/out",
    "name": "demo_clean.mp4",
    "video": { "codec": "libx264", "crf": 17, "preset": "medium", "audio": "copy" }
  }
}
```

- **Mask（蒙版）**：与媒体原始分辨率同尺寸的单通道 8bit 图；界面只保存矢量笔刷/矩形/套索指令 + 位图缓存，方便再次编辑。
- **项目档**：当前媒体的 `JobSpec` + 历史选区 + 预览图路径；关闭后可重新打开继续编辑。
- **撤销/重做**：Command 模式只对“选区编辑”做栈（不会保存每一步模型推理结果），避免大内存占用。

---

## 5. 运行原理（按功能）

### 5.1 图片去水印（M1 核心）

流程：

```
打开图片
  → 探测与规范化：EXIF 方向校正、色彩模式（RGB/RGBA/16bit）、尺寸
  → 用户圈选区（矩形 / 笔刷加选 / 擦除 / 套索）
  → 生成二值蒙版：膨胀 dilate(6~12px) 覆盖水印边缘光晕，再预留羽化 feather(2~6px)
  → 取 ROI 局部块：蒙版外扩上下文边距（如 64~128px），避免整图推理
  → 补齐尺寸到 8 的倍数，归一化到 [0,1]，FP16 送入 LaMa
  → 得到补全后的 ROI，按羽化 alpha 融合回原图
  → 可选：局部颜色匹配 / 轻微噪点匹配，消除补丁色差与“塑料感”
  → 导出（PNG 保留透明通道；JPG 质量 95 可调；默认写入新文件名，不覆盖原图）
```

**LaMa 的原理**：大感受野掩码修复网络（Fast Fourier Convolutions），训练目标是让模型根据未被遮挡的上下文预测被遮挡区域。它对大面积规则纹理（墙面、天空、桌面、纯色背景）效果最好；对复杂纹理（树叶、人群、文字）会生成近似内容。

**快速预览 vs 高质量导出**：
- 预览：把 ROI 缩到 256~512px 或只跑低分辨率，几百毫秒到 1~2 秒出效果，方便反复调选区。
- 导出：原分辨率 ROI + 分块（tile）推理，质量最高。

**为什么只算 ROI**：1080p 全图跑 LaMa 在 6GB 上又慢又占显存，而水印通常只占一小块；只把 ROI（带上下文）送进模型，显存和耗时都只和 ROI 大小相关。

### 5.2 视频去水印（M2 核心）

视频不能用“逐帧独立修复”就完事，否则补丁会闪、纹理跳变。采用**分块管道 + 时序稳定**两层设计：

```
ffprobe 获取元数据（分辨率/帧率/时长/旋转/音轨/码率）
  → 用户圈选水印区域：
       固定水印：一个矩形/笔刷蒙版覆盖全时段
       移动水印：首帧框选 + 关键帧修正；CSRT/KCF 跟踪 + 光流估计 + ECC 对齐
       场景切换检测（帧差/直方图突变）时自动暂停跟踪，提示补关键帧
  → FFmpeg 解码为 rawvideo (rgb24) 经管道送入 Python，按块（chunk）处理
  → 每帧按 ROI 裁剪 → LaMa 局部补全 → 输出补丁
  → 时序一致化：
       快速模式：光流把上一帧补丁 warp 到当前帧，按置信度与当前补丁融合，抑制闪烁
       精细模式：ProPainter（光流引导的时空 Transformer），对短片段/低分辨率分块跑
  → 修补后的帧通过管道回写 FFmpeg，与原视频音轨合并封装
  → 导出 MP4（H.264/H.265，yuv420p，CRF 16~18，+faststart；音频优先 -c:a copy）
```

**两种视频引擎的取舍（6GB 显存）**：

| 模式 | 引擎 | 显存需求 | 适用 |
| --- | --- | --- | --- |
| 快速（默认） | LaMa 局部 ROI + 光流时序平滑 | 约 1.5~3 GB | 1080p/长视频，固定位置水印，几分钟内可完成 |
| 精细 | ProPainter 分块/降分辨率 | 6GB 仅能跑小分辨率短片（需 FP16、chunk、CPU offload） | 10~30 秒短视频、复杂纹理/移动水印，速度慢 |

**长视频工程约束**：
- 不一次性把所有帧读进内存/磁盘；按 `chunk_size`（例如 16~32 帧或按秒数）解码处理编码，临时文件写 J 盘，结束后清理。
- 进度 = 已处理帧 / 总帧数；支持取消（终止 FFmpeg 管道并清理临时目录）。
- 音频：优先 `-c:a copy` 原样复制；若原音频编码 MP4 不兼容（如 PCM/部分 MKV 音频）则转 AAC 192k。
- 旋转与 HDR：手机竖拍视频带 rotation 元数据，需先统一方向；10bit/HDR 视频先按普通 8bit 处理并提示（M2 先不做 HDR 色调映射）。
- 编码：优先 `libx264`（兼容性）；检测到 NVENC 可选 `h264_nvenc` 加速，但质量以 libx264 为准。

### 5.3 去马赛克（M3）

先明确：**去马赛克 ≠ 恢复真实细节**。流程：

```
用户选择区域（或整图）
  → 马赛克网格检测（可选辅助）：梯度/频谱/自相关估计块大小（常见 8/16/32px）
  → 路线 A 通用纹理：Real-ESRGAN 分块超分（x2/x4）→ 缩回原尺寸或按需输出放大版
  → 路线 B 人脸：人脸检测（RetinaFace/SCRFD 或 OpenCV YuNet）→ 对齐裁剪 → CodeFormer（fidelity 权重可调）/GFPGAN → 羽化贴回
  → 路线 C 快速基础：OpenCV 去块/锐化/双边滤波（几乎不生成新细节，仅改善观感）
  → 视频：逐帧检测 + 区域跟踪 + 轻量时序平滑，降低人脸身份闪烁
```

- **通用纹理**用 Real-ESRGAN：把马赛克块的锯齿/低频块状边缘映射为高频纹理，适合皮肤以外的背景、头发、衣物；对文字/车牌基本无法还原真实内容。
- **人脸修复**用 CodeFormer/GFPGAN：生成先验强，小/中马赛克下能补出可信五官，但生成的是“另一个合理的人脸”，不能当作真实人脸。
- **视频去马赛克**会很慢（Real-ESRGAN 逐帧通常只有 1~3 fps），默认只修复选区 ROI，并给出耗时预估；支持只导出片段。

### 5.4 隐私打码（M4 可选）

- 手动框选/笔刷，或自动人脸/车牌检测。
- 算法确定：像素化（先最近邻缩小再放大）、高斯模糊、纯色遮挡；可调块大小/强度。
- 视频用与去水印相同的跟踪器让遮挡块跟随目标；导出保留音轨。

---

## 6. 工作模式

### 6.1 交互模式

1. **单图精修**：适合一两次处理。拖入 → 涂抹 → 预览 → 导出。
2. **批量图片**：拖入多张图片，选一套选区模板（按比例或像素坐标适配）→ 批量队列 → 逐张输出到目标目录。
3. **视频片段/长片**：时间轴预览 → 选区 → 3~5 秒试处理预览 → 确认后整段导出。
4. **去马赛克工作区**：选区域 → 选模型（通用/人脸/基础）→ 参数（超分倍率、fidelity）→ 预览对比（左原图/右结果）→ 导出。
5. **隐私打码工作区（可选）**：画遮挡块 → 调样式 → 导出。

### 6.2 运行模式

| 模式 | 行为 | 产物 |
| --- | --- | --- |
| 预览（preview） | ROI 降采样、少分块、快速模型，结果缓存 | 界面内临时预览，不落盘（或缓存到 J 盘临时目录） |
| 高质量导出（high） | 原分辨率 ROI，tile 分块，FP16 | 用户指定目录下的新文件（默认 `原名_clean` / `原名_restored`） |
| 批处理队列 | 多个 Job 串行（6GB 显存一次只驻留一个重模型） | 每项独立输出 + 失败可重试 |
| GPU/CPU 自动降级 | 启动探测 CUDA；OOM 自动降 tile 重试；再失败切 CPU | 结果不变，速度变慢 |
| 离线 | 除“下载模型”外不联网；模型一次下载后校验 SHA256 | 本地 `models/` |

### 6.3 6GB 显存运行策略（关键）

- 统一 FP16 推理（CPU 回退 FP32）。
- **单模型驻留 + LRU 卸载**：同一时刻只把一个重模型放在显存；切换功能时 `del model; torch.cuda.empty_cache()`。
- 分块推理：LaMa/Real-ESRGAN 的 tile 从 512 起步；OOM 依次降 384 → 256 → CPU。
- ProPainter 仅在小分辨率/短 chunk 下启用，并在 UI 明确标注“6GB 显存下较慢”。
- 设置 `PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True` 降低显存碎片；任务间主动回收。
- 预估：图片去水印 1~3 秒/处；1080p 视频快速模式约 0.02~0.06 秒/帧（含解码/编码更慢，约 30~90 秒/分钟素材，视 ROI 大小）；去马赛克图片约 5~20 秒/张，视频逐帧按 fps 估算。**实际数值在 M1 用基准脚本实测后回填。**

---

## 7. 依赖清单

### 7.1 Python 依赖（核心）

| 包 | 用途 | 备注 |
| --- | --- | --- |
| `PySide6` | 桌面 GUI | Qt 6，约 200MB 安装体积 |
| `numpy` | 张量/数组 | 与 torch 版本匹配 |
| `opencv-python-headless` | 图像处理、形态学、光流、跟踪、视频读写辅助 | headless 避免与 Qt 冲突 |
| `pillow` | 图片读写、EXIF、PNG/WebP 透明通道 | — |
| `scipy` | 数组滤波/插值/距离变换 | — |
| `einops` | 模型张量重排（LaMa/ProPainter 依赖） | — |
| `platformdirs` | 定位用户数据目录 | 小依赖 |
| `psutil` | 内存/磁盘/进程监控 | 任务调度与退出清理 |

### 7.2 AI 依赖（GPU）

| 包 | 用途 | 安装注意 |
| --- | --- | --- |
| `torch`、`torchvision` | 所有神经网络推理 | **必须装 CUDA 轮子**，不是 PyPI 默认 CPU 版；按当前稳定版选择 cu12x 索引，例如 `uv pip install torch torchvision --index-url https://download.pytorch.org/whl/cu124`（版本以安装当天官方可用为准）；安装位置为项目 `.venv`（J 盘） |
| `pytorch` 相关 | 模型定义：LaMa 网络结构、ProPainter、Real-ESRGAN、CodeFormer/GFPGAN | 前两者可把官方推理代码精简后放进 `app/engines/`（避免引入训练框架与无关依赖） |

> 不要同时装 `onnxruntime-gpu` 与 PyTorch CUDA，DLL 易冲突；OCR/人脸检测优先用 CPU ONNX 或 PyTorch 轻量模型。

### 7.3 可选依赖（按里程碑启用）

| 包/工具 | 用于 | 里程碑 |
| --- | --- | --- |
| `rapidocr-onnxruntime` | OCR 检测文字水印区域（自动选区建议） | M4 |
| `insightface` / OpenCV YuNet | 人脸检测（去马赛克定位、自动打码） | M3/M4 |
| `pytest`、`pytest-qt` | 测试 | M1 起 |
| `pyinstaller` | 打包 Windows 可执行目录 | M2 末/M4 |
| NSIS 3.10 | 生成 Windows 安装包 | 发布阶段 |

### 7.4 模型清单（权重不进 git，按需下载）

| 模型 | 规模（约） | 作用 | 6GB 适配 | 许可提示 |
| --- | --- | --- | --- | --- |
| LaMa（big-lama） | 约 200 MB | 图片/视频局部补全主力 | ✅ FP16 ROI/分块 | 使用前核对官方仓库许可与权重条款 |
| ProPainter | 数百 MB | 视频时空修复（精细模式） | ⚠️ 仅低分辨率/短 chunk | 核对官方许可（仅非商用需确认） |
| Real-ESRGAN（x4plus/general） | 约 18~65 MB | 通用纹理超分/去块 | ✅ 分块 | BSD-3-Clause（代码）/权重许可以官方为准 |
| CodeFormer | 约 0.36 GB | 人脸修复（高保真生成） | ✅ 512 人脸裁剪 | 仅非商业研究许可需核对，注意伦理 |
| GFPGAN v1.4 | 约 0.35 GB | 人脸修复轻量备选 | ✅ | 核对官方许可 |
| RapidOCR 中英文模型（可选） | 数十 MB | 文本水印候选框 | ✅ CPU | Apache-2.0 |
| 人脸/车牌检测（可选） | 数 MB~数十 MB | 自动打码 | ✅ | 按模型分别核对 |

- 存储位置：`J:\dev\watermark-mosaic-studio\models\`（开发期）或 `%LOCALAPPDATA%\JingYing\models`（安装后，仍可通过设置改到 J 盘）；每个文件带 SHA256 清单，下载脚本校验后才启用。
- 首次启动不自动静默下载；在「模型管理」页明确列出名称、大小、许可和下载按钮。

### 7.5 系统依赖

- Windows 10 1809+ / Windows 11 x64，NVIDIA 驱动（当前 621.14 已满足 CUDA 12 需求）。
- FFmpeg/ffprobe 7.x：开发期调用现有 `C:\Users\chuqi\.local\ffmpeg\bin\`；发布期将精简版 `ffmpeg.exe`/`ffprobe.exe` 随安装包附带（或首次启动检测并引导配置路径）。
- 磁盘：安装 `.venv` + CUDA torch + 模型预计 7~10 GB，全部放 J 盘；输出与临时帧按素材大小另算。
- 环境变量建议：`UV_CACHE_DIR=J:\dev\.cache\uv`，避免占用只剩 5GB 的 C 盘；虚拟环境在 `J:\dev\watermark-mosaic-studio\.venv`。

---

## 8. 风险与对策

| 风险 | 影响 | 对策 |
| --- | --- | --- |
| 6GB 显存 OOM | 推理中断 | tile 自适应降级、FP16、单模型驻留、CPU 回退；任务失败不损坏原文件 |
| 视频修补闪烁 | 观感差 | 光流时序融合；ProPainter 精细模式；限制单帧补丁变化幅度 |
| 大面积水印补全失败 | 结果不自然 | 预览阶段提示；缩小 ROI 分块；允许换引擎/重新涂抹；不承诺无痕 |
| 去马赛克伦理/预期 | 用户误以为能还原真实信息 | 首次使用弹窗 + 结果页明确“生成内容非真实”；默认不自动识别敏感内容 |
| 模型许可（商用/非商用） | 分发风险 | 模型清单记录许可；安装包默认不带权重，由用户按许可下载 |
| 视频编码兼容 | 导出文件无法播放/无声音 | 默认 libx264 + AAC/copy 兜底；导出后 ffprobe 自检；保留原音频 |
| 大文件/长视频 | 磁盘/内存爆 | 流式管道 + chunk + 临时目录监控；导出前预估时长与空间 |
| C 盘空间不足 | 安装失败/系统卡 | 项目相关全部放 J；安装器允许选择目录；uv 缓存重定向到 J |
| 版权/隐私滥用 | 合规风险 | 仅本地、使用前提示、不内置版权水印库或人肉搜索功能 |

---

## 9. 里程碑与验收

| 阶段 | 内容 | 验收标准 |
| --- | --- | --- |
| **M0 立项（当前）** | 项目目录、架构文档、依赖清单、git 初始化 | 本文档 + 目录结构完成 |
| **M1 图片去水印 MVP** | 安装依赖；PySide6 单图窗口；画布笔刷/矩形/套索/撤销；LaMa 推理；预览/导出；批量队列雏形 | 用真实带水印图片测试：选区可编辑、导出不覆盖原图、1080p 单处 ≤5 秒、无显存崩溃；pytest 管线单测通过 |
| **M2 视频去水印** | FFmpeg 管道、固定水印 ROI、关键帧跟踪、快速模式 LaMa + 光流、音频直通、取消/进度、NVENC 可选 | 10~30 秒 1080p 视频导出可播放、音画同步、无明显闪烁；取消后无残留进程/临时文件 |
| **M3 去马赛克** | 图片 Real-ESRGAN 分块 + 人脸 CodeFormer/GFPGAN；块网格检测辅助；视频逐帧 ROI + 稳定；限制提示 | 对比预览、参数可调、耗时预估准确、6GB 不 OOM |
| **M4 可选增强与发布** | OCR 文字水印自动候选、自动人脸/车牌打码、模型管理页、PyInstaller onedir + NSIS 安装包 | 新机器安装可运行；模型按需下载校验；三件交付：安装包、免安装目录、说明文档 |

---

## 10. 开发前需要确认的 4 个问题

1. **平台**：只做 Windows 桌面端，还是也要考虑后续其他平台？（推荐先 Windows，本地 6GB GPU 才跑得动）
2. **优先顺序**：是否按「图片去水印 → 视频去水印 → 去马赛克 → 可选加马赛克」推进？还是你最急需的是视频去水印？
3. **模型分发**：安装包默认不带模型、首次在软件内按需下载（安装包小、需联网一次），还是做一个离线全量包（体积大）？
4. **“去马赛克”范围**：只做去马赛克，还是同时保留“给图片/视频加马赛克/隐私打码”作为辅助功能？

---

## 11. v0.3.0 工作台落地补充（2026-12-28）

> 第 1–10 节为立项时的规划；以下为实际实现后的结构与运行方式。

### 11.1 分层与页面

```
app/main.py
└─ app/ui/main_window.py（MainWindow：左侧导航 sideBar + QStackedWidget 六页）
   ├─ 0 去水印（原图片/视频页面，保留全部测试属性）
   ├─ 1 QuickHdPage（app/ui/pages/hd_page.py）
   ├─ 2 ConvertPage（convert_page.py）
   ├─ 3 AvSplitPage（av_page.py）
   ├─ 4 OutfitPage（outfit_page.py）
   └─ 5 DocCleanPage（doc_page.py）
      公共：app/ui/pages/shared.py（BaseTaskPage / MainCard / SideCard）
            app/ui/worker.py（QThread Worker：progress/succeeded/failed）
app/engines/：
  common.py        ffprobe/ffmpeg 进度管道、取消、唯一路径、原子输出
  convert.py       图片 Pillow；音视频 FFmpeg 流复制/重编码
  quick_hd.py      Lanczos 快速高清（图片 Pillow / 视频 FFmpeg）
  av_split.py      无声视频 + 音频分离
  doc_clean.py     文稿净化与 DOCX 重建
  outfit.py        SD1.5 Inpainting 换装
  lama.py / image_ops.py / video_pipeline.py（原有去水印）
app/runtime/：device.py（设备探测）、ffmpeg.py（FFmpeg 封装）
app/cli.py：image / video / info / convert / hd / split / doc
```

所有长任务经 `Worker(QThread)` 在后台执行，引擎通过 `progress_cb(pct, msg)` 和 `cancel_event` 汇报/取消；输出先写同目录 `*.part.<ext>` 再 `os.replace` 原子替换，失败/取消自动清理；任何模块都不覆盖原文件。

### 11.2 各模块运行原理

| 模块 | 处理链路 | 关键参数/边界 |
| --- | --- | --- |
| 去水印 | 选区 mask → 外扩 ROI → LaMa TorchScript → 羽化贴回；视频叠 Farneback 光流时序融合 | 仅处理授权素材；视频固定 ROI |
| 快速高清 | 图片：Pillow LANCZOS 缩放 → 可选 UnsharpMask → 保存；视频：FFmpeg `scale=tw:th:flags=lanczos` + 可选 `unsharp` → libx264 CRF18 → faststart | `compute_target` 优先 `scale`，否则按短边；目标不能小于等于源；**不是 AI 超分** |
| 格式转换 | 按源/目标扩展名选管线：图片 Pillow；音频/视频 FFmpeg `-c copy` 优先，不兼容自动回退编码；GIF 用 palettegen/paletteuse | 保持 EXIF 方向；JPG/BMP 透明底合成白底；输出不覆盖；视频→音频可用，图片↔视频不允许 |
| 分离音视频 | 无声视频 `-map 0:v:0 -an -c:v copy`（失败回退 libx264）；音频 `-map 0:a:N -vn -c:a copy`（按源编码选扩展名，失败回退 AAC m4a） | 同名输出自动 `_1/_2`；支持多音轨序号；无声源禁止导出音频 |
| AI 换装 | SD1.5 Inpainting：原图+蒙版缩到 8 的倍数（max_side 768/640/512 重试）→ diffusers pipeline CUDA FP16 → 缩回原尺寸 → 蒙版微扩+羽化贴回 | 仅限 AI 图，必须勾选确认；元数据检测为线索；CUDA 关键设置：VAE slicing/tiling、TF32、**关闭 attention slicing**；6GB 实测峰值约 2.2GB |
| 文稿净化 | 读取（DOCX 保留标题级别/表格/文本框；TXT/MD 自动编码探测）→ `clean_text`（去 AI 声明/标签、Markdown 标记、Emoji、HTML 注释/标签、不可见字符；中文标点/空格/重复标点/中文括号规范化）→ 重建 A4 中文排版 DOCX 或 UTF-8-SIG TXT | 一个入口输出一个文件；DOCX 重建后不含原页眉页脚/水印/图片；至少启用一个子选项；不处理 `.doc` |

### 11.3 依赖变化（v0.3.0）

- 文稿：`python-docx==1.2.0`、`lxml==6.2.1`
- 离线换装：`diffusers==0.43.0`、`transformers==5.27.1`、`accelerate==1.16.0`、`safetensors==0.8.0`（配合原 torch 2.11.0+cu128）
- 在线预留（未接入）：`httpx==0.29.0`、`keyring==25.7.0`、`pywin32-ctypes==0.2.3`

### 11.4 模型

- LaMa：`models/lama.pt`；下载/校验 `scripts/download_models.py --name lama`。
- SD1.5 Inpainting：`models/sd15-inpaint/`（13 文件，2,134,223,289 bytes，ModelScope 主源，逐文件 SHA256 校验）；下载/校验 `scripts/download_models.py --name sd15-inpaint [--check]`；可用 `JINGYING_SD15_DIR` 覆盖路径；模型文件缺失时 AI 换装页禁用生成并提示下载。

### 11.5 尚未实现 / 后续

- 在线+离线双模式：方案见 `docs/ONLINE_OFFLINE_PLAN.md`，Provider、API Key 管理、在线/离线切换 UI 未接。
- AI 超分（Real-ESRGAN 等）暂缓，快速高清仅 Lanczos。
- 在线换装、服装参考图、批量任务队列、工程文件、安装包打包（PyInstaller+NSIS）尚未做。

---

## 12. v0.4.0 扩展（2026-12-28）：主题 / 格式扩展 / API / MCP

### 12.1 新增结构

```
app/ui/theme_tokens.py        六套主题 token（THEME_NAMES/THEMES：极简白/奶油杏/雾霭蓝/森屿绿/暮霞紫/静夜黑）
app/ui/theme.py               build_stylesheet(name) 生成 QSS；apply_theme(name) 应用到 QApplication；STYLESHEET 兼容默认
app/ui/pages/api_page.py      ApiPage（「API 与 MCP」页：配置/连接测试/对话/MCP 配置与自检）
app/engines/doc_convert.py    文稿格式转换：DOCX/TXT/MD/HTML/RTF 互转（统一 Block 列表）
app/engines/api_settings.py   OpenAI 兼容 API 配置、keyring 存取 Key、chat_completion/test_connection/mcp_server_config
app/mcp_server.py             MCP Server（stdio 行分隔 JSON-RPC 2.0，8 个工具）
mcp.json.example              外部客户端配置模板
docs/MCP_PLUGIN.md            MCP 使用与工具参数说明
```

MainWindow 左侧新增「界面主题」下拉（QSettings `JingYing/JingYingWorkbench.theme` 记忆，默认极简白）与第 7 个导航页「API 与 MCP」；`app/main.py` 先应用 `STYLESHEET`，窗口创建时再按已保存主题 `apply_theme`。

### 12.2 格式转换扩展（convert.py + doc_convert.py）

- 视频目标新增：`.m4v`（libx264+aac）、`.flv`（libx264+aac 44.1k）、`.wmv`（wmv2+wmav2）、`.mpg/.mpeg`（mpeg2video+mp2）、`.ts`（libx264+aac，`-f mpegts`）；copy 判定按目标容器允许的编码白名单，不兼容自动重编码。
- `media_kind()` 新增 `"document"`；`target_formats_for_kind("document")` 返回 `.docx/.txt/.md/.html/.rtf`。
- 文稿输入：`.docx/.txt/.md/.markdown/.html/.htm/.rtf`；输出：`.docx/.txt/.md/.html/.htm/.rtf`。
  - DOCX 读取沿用 `extract_document` 的结构化文本（标题级别标记/表格 `" | "`）；
  - Markdown 手写解析（标题/列表/引用/表格/围栏代码）；HTML 用标准库 `HTMLParser`（忽略 script/style/head，识别 h1-h6/li/table 单元格）；RTF 用轻量控制字解码（`\uN` 中文、`\'hh`、`\par` 等，只保证文本与段落，不还原标题样式）；
  - DOCX 写出复用 `build_clean_docx`（A4 宋体小四/黑体标题）；TXT UTF-8-SIG；MD/HTML UTF-8；RTF ASCII 转义 `\uN?`。
  - 边界：图片/音视频不能转文稿，文稿不能转音视频；输出路径不能等于源文件；旧版 `.doc` 不支持。

### 12.3 主题系统

- 每套主题是一组语义 token（bg/sidebar/surface/border/text/primary/soft/nav/input/track/disabled/danger 等 40 余项），`build_stylesheet(name)` 生成完整 QSS，覆盖主窗口、侧栏、卡片、按钮（primary/secondary/tool/danger/nav/mode）、输入框/下拉/多行文本、Tab、滑块、进度条、滚动条、提示框。
- 解决“部分背景未适配”的做法：不再保留任何硬编码浅色；`QMainWindow/QDialog/QMessageBox/QStackedWidget/QScrollArea/QComboBox QAbstractItemView/QToolTip` 全部走 token；API 页滚动容器用 `#scrollBody` 透明背景规则。
- 原生 Windows 截图（`outputs/samples/gui_v040_api_*.png`、`gui_v040_night_*.png`，不入 git）逐套核对六主题与深色下各页。

### 12.4 API 接入（api_settings.py）

- 配置文件：`%APPDATA%\JingYing\api_config.json` 仅保存 `base_url` 与 `model`；API Key 存 `keyring`（Windows 凭据管理器，service=`JingYingWorkbench`, user=`api_key`），亦可用环境变量 `JINGYING_API_KEY` 临时覆盖。
- `chat_completion(base_url, api_key, model, prompt, ...)`：`httpx.post` 调 `{base}/chat/completions`，Bearer 鉴权，解析 `choices[0].message.content`（兼容 list 内容）；非 2xx 抛出带状态码与截断正文的 ValueError。
- `test_connection()`：发送最小 `OK` 测试请求并返回延迟。内置预设：OpenAI、火山方舟（豆包）、阿里云百炼（通义）、DeepSeek、Ollama 本地；Base URL 兼容带 `/chat/completions` 或 `/models` 后缀的粘贴。
- 范围：目前覆盖文本对话与连通性测试；在线图像编辑/换装/超分尚未接入。

### 12.5 MCP 插件（mcp_server.py）

- 传输：stdio，每行一条 JSON-RPC 2.0；`stdout` 只写协议消息，日志走 `stderr`；支持批量消息。
- 方法：`initialize`（回显客户端 protocolVersion，声明 tools 能力，serverInfo `jingying-studio` v0.6.0）、`ping`、`tools/list`、`tools/call`、`resources/list`/`prompts/list` 空列表；未知方法 `-32601`；通知无 id 不回复。
- 8 个工具：`watermark_image`、`watermark_video`、`quick_hd`、`convert_media`、`split_av`、`clean_document`、`api_chat`、`list_capabilities`；工具异常封装为 `result.isError=true`，服务不崩。
- 外部启动：`<项目>\.venv\Scripts\python.exe -m app.mcp_server`，`cwd=项目根`；GUI「API 与 MCP」可复制配置、另存 `mcp.json`、自检工具列表。
- 安全边界：不暴露 AI 换装（保留仅限 AI 图的人工确认门禁）；不提供任意命令执行；`api_chat` 不回显 Key。

### 12.6 依赖与版本

- 依赖无新增（v0.3.0 已装 `httpx==0.29.0`、`keyring==25.7.0`、`pywin32-ctypes==0.2.3`，现正式写入 `requirements-core.txt` 与 `pyproject.toml`）。
- 版本：`app/__init__.py`、`pyproject.toml` 更新为 `0.4.0`；CLI 新增 `api` 子命令（status/save/test/chat/mcp-config）。

---

## 13. v0.5.0 离线优化（2026-12-28）：批量 / 工程 / 模型管理 / 单实例

### 13.1 新增结构

```
app/engines/batch.py           批量任务引擎：6 工作流（hd/convert/doc_clean/av_split/hd_webp/doc_html）
app/engines/model_manager.py   模型状态/校验/按需下载封装（lama_status/sd15_status/model_status_all/download_model）
app/ui/pages/batch_page.py     批量处理页（队列/参数/输出目录/暂停取消重试/工程导入导出）
app/ui/pages/settings_page.py  设置与模型页（模型状态/校验/下载/删除、临时目录、运行环境、诊断导出）
app/ui/recent.py               最近文件（QSettings recentFiles，最多 8 条）
app/ui/prefs.py                启动时应用已保存的临时目录
scripts/__init__.py            使 scripts 可作为包导入
scripts/build_windows.ps1      PyInstaller onedir 打包脚本（已编写，未在本机验证）
docs/PACKAGING.md              打包说明（明确未构建）
tests/test_v050.py             v0.5.0 新增 13 例测试
```

### 13.2 批量引擎（batch.py / batch_page.py）

- 工作流：`hd`（快速高清）、`convert`（格式转换）、`doc_clean`（文稿净化）、`av_split`（分离音视频）、`hd_webp`（预设：图片高清 1080p → WebP，短边已达 1080 跳过放大）、`doc_html`（预设：文稿净化 → HTML）。
- 队列：表格列为 文件/状态/说明或输出；支持多文件、递归文件夹（`collect_input_files` 去重并按受支持后缀过滤，含 gif）、移除、清空。
- 控制：`run_batch` 按文件串行；暂停仅在两个文件之间生效（暂停期间不启动下一个）；取消当前文件并标记剩余任务取消；`retry_failed` 将 failed/pending 重置为 pending 后重新运行；失败不影响其他文件。
- 进度：`BatchWorker(QThread)` 发出 `task_changed(index, status, message)`、`overall(done,total)`、`done(ok,failed,cancelled)`；状态取值 pending/running/done/failed/cancelled/未开始。
- 工程文件：`export_project`/`import_project` 读写 `.jingying.json`（`files`、`workflow`、`params`、`outdir`；导入跳过不存在/不支持文件，后缀自动补齐），不保存绝对输出内容，只引用源文件路径。
- 输出命名：`{stem}_hd{ext}`、`{stem}_converted{ext}`、`{stem}_净化.{fmt}`、`{stem}_hd.webp`、`{stem}_净化.html`；分离音视频沿用 `*_无声.mp4` / `*_音频.*`；重名追加 `_1`。

### 13.3 GIF 与格式

- `convert.py::media_kind()` 优先识别 `.gif` 为 `"video"`，避免被 Pillow 当单帧图片；批量 hd / 批量 convert 均可将 GIF 动图转 MP4；快速高清文件选择器加入 gif，格式转换移除无效的 gif 目标分支（GIF 作为输入，不作为输出目标）。

### 13.4 模型管理与设置页

- `scripts/download_models.py`：`download` 增加 `progress_cb(done_bytes,total_bytes)` 与 `cancel_event`，取消时清理 `.part`；新增 `sd15_urls()`；`scripts/__init__.py` 允许 `from scripts.download_models import ...`。
- `model_manager.py`：`JINGYING_MODEL_DIR`、`JINGYING_LAMA_PATH`、`JINGYING_SD15_DIR` 动态读取；状态区分缺失/损坏（文件大小不符或校验失败）/已就绪；`download_model(name, progress_cb, cancel_event)` 统一封装。
- `settings_page.py`：模型卡片支持校验/修复、删除后重新下载、打开位置；临时目录（写 env TMP/TEMP、`tempfile.tempdir`、QSettings `tempDir`，下次启动由 `prefs.apply_saved_temp_dir()` 生效）；展示版本/Python/设备/FFmpeg/模型目录；导出诊断 `outputs/diagnostics/jingying_diagnostic_YYYYMMDD_HHMMSS.txt` 并打开目录。

### 13.5 主窗口、文件分派与最近文件

- 导航变为 9 页：去水印(0)、快速高清(1)、格式转换(2)、分离音视频(3)、AI 换装(4)、文稿净化(5)、批量处理(6)、设置与模型(7)、API 与 MCP(8)。
- 左侧「最近文件」按钮弹出菜单（最多 8 条，不存在/失败项置灰，含清除记录）；各页成功载入后调用 `recent.add_recent`。
- 全局拖放 `load_path`：图片/视频→去水印；gif/音频→格式转换；`.docx/.txt/.md/.markdown`→文稿净化；HTML/RTF→格式转换；其他不支持的格式提示；多文件/文件夹→批量页。单文件/单路径拖放走 `load_path`，其余走批量页。
- 各任务页结果成功后启用「打开输出位置」按钮（`shared.open_in_explorer`），据 `_last_output` 控制。

### 13.6 单实例（app/main.py）

- 第二实例前置检查（导入 MainWindow 之前）：`QLockFile(C:\Users\chuqi\.jingying_workbench.lock)` 加锁失败 → 用 `QLocalSocket` 连接 `JingYingWorkbenchSingleInstance-v1` 发送 `activate` 后退出，不加载 UI。
- 首实例创建 MainWindow 前先 `QLocalServer.listen("JingYingWorkbenchSingleInstance-v1")`；收到连接后唤起并激活窗口。
- 环境变量 `JINGYING_MULTI_INSTANCE=1` 可跳过单实例检查。

### 13.7 主题 QSS 补齐

- `theme.py` 增加 `QTableWidget`、`QListWidget`、`QHeaderView::section`、`QMenu`、`QMenu::item` 样式，覆盖批量表格、最近文件菜单等新控件。

### 13.8 测试与版本

- 新增 `tests/test_v050.py` 13 例；更新 `tests/conftest.py`（会话级 autouse 恢复 QSettings `recentFiles`/`tempDir`）、`tests/test_workbench_gui.py`（9 页、API 索引 8）。全量 `45 passed`（以最新运行记录为准）。
- 版本：`app/__init__.py`、`pyproject.toml`、`app/mcp_server.py::SERVER_VERSION`、`docs/MCP_PLUGIN.md` 更新为 `0.5.0`。

### 13.9 尚未验证 / 后续

- **安装包未实际构建**：`.venv` 中无 PyInstaller，只提供 `scripts/build_windows.ps1` 与 `docs/PACKAGING.md`；模型目录、FFmpeg 与打包体积需首次构建后核对。
- 在线 AI 图像能力仍按用户要求暂不做。
- 去马赛克、隐私打码、OCR 自动选区、移动水印跟踪、HD/转换前后对比、文稿差异高亮、长视频断点续跑仍待后续实现。

---

## 14. v0.6.0 小组联动与同网络文件上传（2026-12-28）

### 14.1 新增结构

```
app/engines/group.py           小组会话存储（GroupStore）、局域网 HTTP 服务（GroupServer / _GroupHandler）、
                               浏览器成员页（client_html 内嵌 HTML/CSS/JS）、自动任务执行（process_auto_tasks）
app/ui/pages/group_page.py     小组联动页（GroupPage + GroupWorker QThread）
tests/test_v060.py             v0.6.0 新增 5 例测试
```

主窗口导航扩展为 10 页：去水印(0)、快速高清(1)、格式转换(2)、分离音视频(3)、AI 换装(4)、文稿净化(5)、批量处理(6)、**小组联动(7)**、设置与模型(8)、API 与 MCP(9)；`MainWindow.closeEvent` 会调用 `group_page.shutdown()` 停止定时器、处理线程与本地 HTTP 服务。

### 14.2 会话存储（GroupStore）

- 目录结构：`<session_dir>/session.json`、`uploads/`、`outputs/`；默认 `PROJECT_ROOT/outputs/group_session`（gitignored），GUI 可更换。
- `session.json` 字段：`version/session_id/name/room_code/created_at/members/uploads`；成员 `{id,name,function,joined_at}`；上传 `{id,name,size,uploader_id,stored,uploaded_at,task,history}`；任务 `{id,assignee_id,function,status,message,output,created_at,updated_at}`。
- 线程安全：全部读写由 `RLock` 保护；每次变更用临时文件 + `os.replace` 原子写回 `session.json`。
- 房间码：6 位大写字母数字（排除 `0/O/1/I` 易混字符），随会话持久化。
- 成员：同名重复加入返回原成员（不覆盖发起端已调整的分工）；`update_member_function` 供发起端调整成员分工。
- 上传：`allocate_stored_name` 校验后缀属于 `ALL_INPUT_SUFFIXES` 并生成 `随机前缀_安全文件名`；`sanitize_upload_name` 去掉 `/ \` 路径与控制字符，限制长度；`upload_path` / `output_path` 用 `_resolve_inside` 做目录逃逸校验。
- 任务历史：重新分配时旧任务并入 `history`（最多保留最近 20 条），`upload.task` 为最新任务。

### 14.3 分工功能表（GROUP_FUNCTIONS）

| 功能 id | 显示名 | 自动 | 工作流 / 页面 |
| --- | --- | --- | --- |
| `upload` | 素材上传 / 整理 | 否 | 无 |
| `watermark` | 去水印（人工框选） | 否 | 去水印页(0) |
| `hd` | 快速高清 | 是 | `hd` |
| `convert` | 格式转换 | 是 | `convert` |
| `doc_clean` | 文稿净化 | 是 | `doc_clean` |
| `doc_html` | 文稿净化 → HTML | 是 | `doc_html` |
| `av_split` | 分离音视频 | 是 | `av_split` |
| `hd_webp` | 图片高清 → WebP | 是 | `hd_webp` |
| `outfit` | AI 换装（仅 AI 图） | 否 | AI 换装页(4) |
| `review` | 质检 / 整理 | 否 | 无 |

### 14.4 局域网 HTTP 服务（GroupServer / _GroupHandler）

- 实现：标准库 `ThreadingHTTPServer` + `BaseHTTPRequestHandler`（daemon 线程，无新增第三方依赖），默认绑定 `0.0.0.0:8765`（端口 0 自动选择空闲端口），`get_lan_ip()` 通过 UDP 路由探测/主机名解析得到局域网 IPv4，地址形如 `http://<ip>:<port>/?room=<房间码>`。
- 房间校验：状态、下载、上传、加入、任务状态接口均要求 `room` 参数（或 `X-Room-Code` 头），不匹配返回 403。
- 路由：
  - `GET /`：内嵌成员页，服务端注入功能列表、允许后缀与单文件上限（MB）；
  - `GET /api/state`：返回会话快照（成员、上传、任务、统计、功能表），不含主机本地路径与房间码；
  - `GET /api/download?upload_id=&kind=source|output`：流式下载原文件或处理结果，`Content-Disposition` 带 UTF-8 文件名；
  - `POST /api/join`：`{room,name,function}` → 成员记录；
  - `POST /api/upload?member_id=&filename=`：请求体为原始文件字节（非 multipart），校验房间、成员、后缀与 `Content-Length`（默认上限 2 GB，超限 413），分块写入 `.part` 后 `os.replace` 到最终文件，失败清理临时文件；
  - `POST /api/task/status`：`{room,upload_id,member_id,status}`，仅允许把分配给本人的非自动任务标记为 `running`/`done`，其他返回 403/400；自动任务状态只由发起端更新。
- 浏览器成员页：纯 HTML/CSS/JS（无外网 CDN），支持输入房间码与名字加入、选择分工、拖拽/多选文件上传与进度条、成员列表、任务状态（自动刷新 2 秒）、下载原文件/处理结果、人工任务开始/完成；使用 `localStorage` 记忆房间与成员身份。
- 安全边界：房间码为弱门禁（同局域网共享）；不提供删除、任意路径读取或成员管理接口；上传类型白名单、单文件大小限制、文件名安全化、目录逃逸校验；HTTP 明文，仅适合可信局域网。

### 14.5 自动任务执行（process_auto_tasks）

- 取出 `runnable_auto_items()`（自动功能且状态为 `pending`/`failed`，即失败项自动成为重试对象）；
- 顺序调用 `run_workflow(input_path, workflow, output_dir=store.outputs_dir, cancel_event=...)`，任务状态 `pending → running → done/failed`，输出相对路径写入 `task.output`；
- 单个任务失败记录 `message` 并继续其他任务；`CancelledError` 时当前任务回退 `pending`（消息“已取消”）并停止剩余任务；
- 进度回调统一为 `(done_units, total_units, msg)`（每任务 100 单位），供 `GroupWorker.progress` 驱动 GUI 进度条；
- 不修改上传的原文件，结果统一写入 `outputs/`（重名自动追加序号）。

### 14.6 小组联动页（GroupPage）

- 左侧：素材任务表（文件/上传者/负责成员/功能/状态/输出或说明）、分配栏（负责成员下拉 + 功能下拉 + 分配所选文件）、操作栏（处理待处理任务 / 取消处理 / 手动标记完成 / 在功能页打开 / 送入批量处理 / 打开上传目录）、进度条与状态。
- 右侧：小组名称、监听端口（0=自动分配）、保存目录、启动/停止服务、局域网地址（只读）、复制地址、本机打开页面、房间码、成员与分工表（可调整所选成员分工）。
- 轮询：`QTimer` 每 1 秒调用 `store.snapshot()`，成员/上传签名变化时才重建表格，保留当前选中项；自动任务在 `GroupWorker(QThread)` 中运行，关闭窗口时取消并停止服务。
- 与其它模块联动：「在功能页打开」按任务功能载入去水印页 / AI 换装页，或在资源管理器定位文件；「送入批量处理」把所选文件加入批量队列并切到对应工作流。
- 启动时若默认/所选保存目录已有 `session.json`，自动沿用其中小组名称；停止服务不删除会话记录与上传/输出文件。

### 14.7 测试与版本

- `tests/test_v060.py` 5 例：会话存储/分工/权限/持久化；HTTP 加入/上传/路径穿越/格式与空文件校验/下载/人工与自动流程；413 大小上限（仅请求头）；自动任务失败隔离与重试；小组联动页 GUI 端到端。
- 同步更新 `tests/test_workbench_gui.py`（10 页导航、API 索引 9）与 `tests/test_v050.py`（设置页索引 8、诊断版本 0.6.0）。
- 版本：`app/__init__.py`、`pyproject.toml`、`app/mcp_server.py::SERVER_VERSION`、`docs/MCP_PLUGIN.md` 更新为 `0.6.0`。
- 已知未验证 / 限制：未做真机跨设备局域网实测（需 Windows 防火墙允许 Python 访问专用网络）；无 TLS/账号体系；打包安装包仍未实际构建。

## 15. v0.7.0 运行原理补充（显存档位、按需模型、应用内更新）

### 15.1 运行时目录（`app/runtime/paths.py`）

- `is_frozen()`：`sys.frozen` 为真即安装版（PyInstaller onedir，`sys._MEIPASS` 指向 `_internal`）。
- `app_data_dir()`：`%LOCALAPPDATA%\JingYing`（环境变量 `JINGYING_DATA_DIR` 可覆盖）。安装版本的数据与模型不放在安装目录，卸载/覆盖更新不会丢失，也避免写入 Program Files 权限问题。
- `default_model_dir()`：安装版默认 `%LOCALAPPDATA%\JingYing\models`（`JINGYING_MODEL_DIR` 可覆盖）；源码版默认项目 `models/`。设置页可选目录并持久化到 QSettings `modelDir`，调用 `set_model_dir()` 后各引擎动态读取。
- `app_data_dir()/updates/v<ver>/` 为更新暂存区，`settings`/`diagnostics`/`favorites` 等用户数据同样在此。

### 15.2 显存分档（`app/runtime/gpu_profile.py`）

| 档位 | 显存范围 | LaMa 长边 | 换装分辨率 | 默认步数 | 说明 |
| --- | --- | --- | --- | --- | --- |
| low | ≤ 4.5 GB | 720 | 512 | 18 | 如 RTX 3050 Laptop 4GB；SDXL 禁用 |
| mid | > 4.5 且 < 7.5 GB | 960 | 640 | 22 | 如 RTX 4050/5060 Laptop 6GB/8GB 共享；SDXL 禁用 |
| high | ≥ 7.5 GB | 1280 | 768 | 26 | 如 RTX 5060 桌面端 8GB；可选 SDXL（需 CUDA） |

- 实际显存取自 `torch.cuda.get_device_properties(0).total_memory`，结合显卡名识别 5060 桌面 / 5060 Laptop / 3050 Laptop 并给出说明；`JINGYING_GPU_PROFILE=auto|low|mid|high` 或 QSettings `gpuProfile` 可手动覆盖。
- 换装中若 CUDA OOM，按当前档位动态分辨率列表逐级降低重试；LaMa 仍用“ROI 长边受限 + OOM 对半降”的双重保护。
- 换装默认参数由 `outfit_defaults()` 计算：启用 LCM-LoRA 时降到 4–8 步、CFG 1.5；未启用时按档位使用默认调度器步数与 CFG。

### 15.3 模型注册表与按需下载（`scripts/download_models.py`、`app/engines/model_manager.py`）

- `ALL_MODEL_KEYS`：`lama`、`sd15-inpaint`、`lcm-lora-sdv1-5`、`realisticvision-inpaint`、`sdxl-inpaint`。
- 每个模型包声明：名称、用途、是否必需、文件清单（相对路径、大小、可选 SHA256）、总大小、说明。小体积 JSON/配置文件 SHA 为空时按大小校验；大权重文件强校验 SHA256。
- **不默认下载**：启动、切页、安装都不会拉取模型；只有用户在设置页/换装页点击下载、或命令行 `--name` 才下载。下载到 `<模型目录>/<包名>/`，先写 `.part`，支持 HTTP Range 断点续传、进度回调与取消，完成后逐文件校验并原子改名。
- `model_manager` 提供 `model_status_all()`（5 个包的状态/大小/缺失文件）、`download_model(key, ...)`、`outfit_model_key()` / `set_outfit_model()`（`outfitModel` / `JINGYING_OUTFIT_MODEL`，低/中档禁止切 SDXL）。

### 15.4 换装引擎多模型（`app/engines/outfit.py`）

- `sd15-inpaint`：`StableDiffusionInpaintPipeline`（fp16 variant，safetensors）；`realisticvision-inpaint`：单文件 safetensors 加载（非 variant）；`sdxl-inpaint`：`StableDiffusionXLInpaintPipeline` + `enable_model_cpu_offload()`（要求 CUDA 且显存 ≥ 7.5GB，作为实验性高质档）。
- 可选 `lcm-lora-sdv1-5`：加载 `pytorch_lora_weights.safetensors` 并切换到 `LCMScheduler`，加速失败自动回退默认调度器。
- 保持“仅限 AI 生成图”门禁、画笔/矩形蒙版重绘、蒙版外像素不变；默认换装模型可在设置页选择并持久化。

### 15.5 应用内更新（`app/runtime/updater.py` + `scripts/updater/JingYingUpdater.cs`）

- 设计目标：**无需重装、只下载变化文件、HTTPS 或本地离线均可、失败可回滚**。
- 清单 schema=1：`version`、`notes`、`min_compatible_version`、`files[{path,size,sha256,url}]`、`delete[]`。安装根目录含 `file_manifest.json`（当前已装文件哈希）；发布端含 `latest.json` + `files/<相对路径>`。
- 流程：
  1. `check_for_update(source)`：读取 `https://.../latest.json` 或本地 `latest.json`/目录，比较版本号与最低兼容版本；
  2. `plan_update(...)`：用当前 `file_manifest.json` 对目标清单，只列出新增/大小或 SHA256 变化的文件与待删除文件（增量计划）；
  3. `download_update(...)`：仅下载变更文件到 `%LOCALAPPDATA%\JingYing\updates\v<ver>\files\`，校验大小与 SHA256，写入暂存 `update.json`（含 `changes` 列表）；源码模式下只下载/暂存，不覆盖源码；
  4. `schedule_update_install(...)`：安装版退出时以参数调用 `_internal\tools\updater\JingYingUpdater.exe --source <staging\files> --target <安装根> --manifest <staging\update.json> --backup <backup> --pid <pid> --restart <JingYing.exe>`；
  5. 更新器等待主进程退出 → 预检所有变更文件存在且大小/哈希匹配 → 备份 → 原子替换 → 删除废弃文件 → 写回本地 `file_manifest.json` → 重启应用；任一步失败按备份回滚并写日志 `%TEMP%\JingYingUpdate.log`。
- 设置页可配置更新地址、立即检查、下载并安装（源码模式只下载预览）、勾选“启动后每 24 小时自动检查（仅安装版）”；启动后 2.5 秒延迟检查，不阻塞主界面。

### 15.6 安装器（`scripts/installer/Installer.cs`）

- 单文件安装器：C# WinForms 壳 + 内嵌 `7za.exe` + 末尾追加的 7z 载荷；footer 为 8 字节小端载荷长度 + 8 字节魔数 `JYPAYLD1`。
- 仅含程序本体：打包时排除 `_internal\models\*`；模型由应用内按需下载。
- 默认目标 `%LOCALAPPDATA%\Programs\JingYing`；当系统盘剩余空间不足 `RequiredBytes + 300MB` 时自动选择剩余空间最大的固定磁盘 `X:\Programs\JingYing`；静默参数 `/S --silent /D=目录 --dir=目录 --no-launch --no-shortcut --no-reg`。
- 正常安装创建桌面/开始菜单快捷方式（`净影工作台.lnk`）、`uninstall.ps1`/`uninstall.cmd` 与 HKCU Uninstall 注册表项；不写 HKLM、不需要管理员权限。
- 未签名：首次运行可能触发 SmartScreen“更多信息 → 仍要运行”，属于预期提示。
## 16. v0.8.0 运行原理补充（双模式视频生成、文生图、统一模型选择）

### 16.1 统一模型选择与按需下载弹窗（`app/ui/model_dialog.py`）

- 安装包只含程序本体；启动、切页不下载模型。只有用户在去水印页点击预览/导出、在视频生成/文生图页点击生成/管理模型、在文生图页下载 LCM 加速包，且所选模型未就绪时，才弹出 `ModelPickerDialog`。
- 弹窗展示每个候选模型：名称、用途、体积、许可证、最少显存档位、当前显卡档位提示、保存路径、磁盘剩余空间与还需下载字节数；空间不足时禁用「下载并使用」。
- 用户点击「下载并使用」后，用后台 `Worker` 调用 `download_model()`：逐文件校验，已存在且校验通过的跳过；`.part` 断点续传、进度/取消；下载前再次用 `can_download_model()` 检查模型目录所在磁盘剩余空间；完成后逐文件大小/SHA256 校验并原子改名。
- 已就绪模型直接显示「使用此模型」，不强制重新下载；每个功能用 QSettings `selectedModel/<feature>` 记住选择。注册表新增 `FEATURE_MODELS`/`FEATURE_TITLES`/`recommend_model()`，功能包括 watermark、video、text2img、accelerator、outfit（mosaic 为后续模块预留映射到 LaMa）。

### 16.2 新增模型包（`scripts/download_models.py`、`app/engines/model_manager.py`）

| key | 名称 | 文件/体积 | 来源（优先 hf-mirror，备用 huggingface） | 许可 |
| --- | --- | --- | --- | --- |
| `sd15-base` | SD1.5 文生图基础模型 | 13 文件 / ≈2.0 GiB（FP16，标准 4 通道 UNet） | `stable-diffusion-v1-5/stable-diffusion-v1-5` | CreativeML OpenRAIL-M |
| `wan21-t2v-1.3b` | Wan 2.1 T2V-1.3B 文生视频 | 19 文件 / ≈26.9 GiB（官方 Diffusers fp32 分片，含 T5 编码器） | `Wan-AI/Wan2.1-T2V-1.3B-Diffusers` | Apache-2.0 |
| `lcm-lora-sdv1-5`（已有） | LCM-LoRA 加速包 | 1 文件 / ≈128 MiB | `latent-consistency/lcm-lora-sdv1-5` | 见源仓库 |

- 全部模型均不默认下载；设置页展示并管理 7 个模型包（lama / sd15-inpaint / lcm-lora-sdv1-5 / realisticvision-inpaint / sdxl-inpaint / sd15-base / wan21-t2v-1.3b）。
- `model_manager` 新增 `disk_free_bytes()`、`model_download_need()`、`can_download_model()`、`selected_model_key()/set_selected_model()`、`is_ready()`；`download_model()` 在开始前做磁盘空间硬检查。

### 16.3 视频生成引擎（`app/engines/video_gen.py`、`app/ui/pages/video_page.py`）

- **离线本地 `generate_local_video()`**：`diffusers.WanPipeline.from_pretrained(<模型目录>, local_files_only=True)`；输出比例映射到 480p 尺寸（16:9→832×480，9:16→480×832，1:1→480×480，4:3→640×480，3:4→480×640；720p 预留给后续）。帧数为 `4n+1`（5 秒×16fps→81 帧）。6–15GB 显存使用 `enable_sequential_cpu_offload()`（T5 编码器逐层 offload，避免 6GB OOM），≥15GB 直接 `.to("cuda")`；VAE 开启 tiling/slicing。采样通过 `callback_on_step_end` 上报进度并响应取消（设置 `pipe._interrupt=True`）；帧序列通过 stdin 管道交给 FFmpeg 编码为 H.264 `yuv420p`、`crf 18`、`+faststart` 的无音轨 MP4；生成结束 `del pipe` + `gc.collect()` + `torch.cuda.empty_cache()` 释放显存与内存。输出 `outputs/video_gen/{提示词摘要}_{时间戳}.mp4`，同名自动加序号不覆盖。
- **在线云端 `generate_online_video()`**：火山方舟任务式 API：`POST {base}/contents/generations/tasks`（body：model、content=[{type:text,text:prompt}]、ratio、resolution、duration、watermark=false，可选 generate_audio/seed）→ 拿到任务 id → `GET {base}/contents/generations/tasks/{id}` 轮询（queued/running/succeeded/failed）→ 成功后 `httpx.stream` 下载 `content.video_url` 到 `outputs/video_gen/`（先 `.part` 再原子改名）。取消只停止本地等待，云端任务可能继续计费，进度文案与首次费用确认弹窗均明确提示。
- **页面**：豆包 Seedance 风格左右布局——左侧提示词、负向提示词、参数网格（模型、比例、分辨率、时长、帧率、步数、CFG、种子、声音），右侧结果预览与任务历史（双击/播放按钮调用系统播放器，打开所在位置，重新生成）。顶部 `[离线本地 | 在线云端]` 模式切换：离线固定 480p/5 秒/16fps/无声；在线比例含 21:9 与 adaptive、时长 4–30 秒、分辨率 480p/720p/1080p、可选声音。在线未配置 Provider/Key 时提示前往「API 与 MCP」配置页。

### 16.4 文生图引擎（`app/engines/text2img.py`、`app/ui/pages/text2img_page.py`）

- **离线本地 `generate_local_images()`**：`StableDiffusionPipeline.from_pretrained(<sd15-base 目录>, variant="fp16", safety_checker=None, requires_safety_checker=False, local_files_only=True)`；可选 LCM-LoRA（`load_lora_weights` → `fuse_lora()` → `LCMScheduler`，默认 6 步 / CFG 1.5；未启用时默认 20 步 / CFG 7.0）；6GB 显存启用 `enable_model_cpu_offload()`，≥8GB 直接 `.to("cuda")`；`enable_vae_slicing()`。尺寸预设 512×512 / 512×768 / 768×512 / 768×432 / 432×768；张数 1–4，每张 seed+idx；采样回调上报进度并支持取消（中断后删除本次已生成文件）；结束释放显存与内存。输出 PNG 到 `outputs/text2img/`。
- **在线云端 `generate_online_images()`**：统一 `POST {base}/images/generations`；火山方舟 Seedream 适配器发送 `model/prompt/size/response_format=url/watermark=false/seed`；OpenAI 兼容适配器发送 `model/prompt/size` 与可选 `n`。响应兼容 `data[].b64_json` 与 `data[].url`（下载后按魔数保存 PNG/JPG/WebP），逐张上报进度、支持取消并清理未完成文件；张数 >1 时按张循环调用，避免不同 Provider 批量参数差异。
- **页面**：双模式切换、提示词/负向、模型管理、画面比例、张数 1–4、步数/CFG/种子、LCM 开关与独立下载入口；右侧预览 QPixmap（保持比例）、历史缩略图列表、打开位置、重新生成；在线模式同样有首次费用确认弹窗。

### 16.5 在线服务配置（`app/engines/api_settings.py`、`app/ui/pages/api_page.py`）

- 配置文件仍为 `%APPDATA%\JingYing\api_config.json`，仅保存 Provider/Base URL/模型名；保存对话配置时保留视频/文生图字段，互不覆盖。Base URL 强制 HTTPS（仅 `http://127.0.0.1` / `http://localhost` 例外）。
- Provider 表：视频默认 `volcengine_ark`（Seedance，模型 ID 可下拉常见值或手填 `ep-…`/新版 ID），`kling`、`jimeng`、`custom_video` 为预留位；文生图默认 `volcengine_ark`（Seedream），已实现 `openai`（OpenAI 兼容图片接口），`kling`、`jimeng` 为预留位。预留 Provider 可保存配置，但生成/测试时明确报「预留 Provider」而不伪造调用。
- API Key 分用户名存 Windows 凭据管理器（keyring service `JingYingWorkbench`，用户名 `video_api_key` / `image_api_key`），也可用环境变量 `JINGYING_VIDEO_API_KEY` / `JINGYING_IMAGE_API_KEY` 覆盖；页面提供显示/保存/清除与轻量连通性测试（`GET {base}/models`，401/403 判定鉴权失败）。
- 在线配置保存后，视频/文生图页切换模式或重新进入页面时自动刷新模型标签；服务未配置时生成按钮引导至配置页。

### 16.6 版本与验证

- 版本号统一 `0.8.0`（`pyproject.toml`、`app/__init__.py`、`app/mcp_server.py`）；导航 12 页（末尾新增「视频生成」「文生图」），主窗口关闭时统一 `shutdown()` 取消后台任务。
- 测试：`tests/test_v080.py` 12 例，覆盖模型注册表/磁盘拦截/弹窗状态/服务配置/在线视频与文生图任务链路/离线假管线编码/双模式页面/API 服务卡片；全量 `64 passed, 8 skipped`（LaMa 模型按需未下载时依赖真实权重的 8 个用例自动跳过）。
- 未实测：真实 Wan 2.1（约 27 GiB）与 SD1.5 权重下载/推理、真实火山方舟/OpenAI 云端调用；上述链路均通过注入假管线与 mock HTTP 验证。

## 17. v0.8.1 模型安全审查与内容审查

### 17.1 模型安全审查（`app/engines/model_security.py`）
- 审查数据源：`scripts/download_models.py` 注册表（白名单 key、文件清单/大小/SHA256、许可证、仓库与镜像）。
- 快审 `audit_model(key, deep=False)`：注册表白名单、许可证非空、清单路径无绝对路径/`..`/盘符、禁止可执行与脚本扩展名（`.exe/.dll/.bat/.ps1/.py` 等）、权重文件必须有 64 位 SHA256、下载源必须为白名单主机且 HTTPS、模型目录不得出现清单外可执行文件、本地已有文件大小核对。
- 深审 `audit_model(key, deep=True)`：额外计算已有文件 SHA256；`.safetensors` 解析 8 字节长度 + JSON 头并检查 dtype/shape/data_offsets 不越界；`.pt/.pth/.bin/.ckpt/.pkl` 用 `pickletools.genops` 扫描 GLOBAL/INST/STACK_GLOBAL 操作码（ZIP 形式 Torch 权重会扫描内嵌 `*.pkl`），命中 `os/posix/nt/subprocess/builtins` 等危险模块或 `system/eval/exec/open/__import__` 等危险函数即判不通过；全程只读、不 import torch、不执行权重。
- 下载门禁：`model_manager.download_model()` 在磁盘检查后调用快审，未通过直接抛错阻止下载；并要求 `license_acknowledged(key)`（QSettings `security/acceptedLicense/<key>` 存许可证 hash）。统一模型弹窗增加许可证复选框与安全审查结果；设置页每模型新增「安全审查」按钮与「安全审查全部模型（深度）」按钮，下载前弹出安全确认对话框。

### 17.2 内容审查（`app/engines/content_safety.py`）
- 提示词规则审查：NFKC 归一化、去零宽/分隔符后匹配词表（v0.8.2 起已清除「色情露骨」类拦截，保留未成年人性内容、血腥暴力、违法/自伤三类），覆盖离线/在线文生图、本地/在线文生视频、AI 换装入口，命中抛 `ContentBlockedError`（`ValueError` 子类），在发送网络请求/加载模型前拦截。
- 模型本体审查：`sd15-base` 文件清单新增 `safety_checker/config.json`（4723 B）、`safety_checker/model.fp16.safetensors`（608,018,440 B，SHA256 `08902f19...`），共 15 文件约 2.7 GB。`generate_local_images()` 通过 `StableDiffusionSafetyChecker.from_pretrained(safety_checker, variant="fp16")` 与 `CLIPImageProcessor` 注入 `StableDiffusionPipeline(..., requires_safety_checker=True)`；每张结果检查 `nsfw_content_detected`，任一为 True 则抛 `ContentBlockedError` 且不保存。
- 独立复核：`ImageSafetyReviewer`（懒加载）可对图片/视频采样帧调用 `safety_checker(clip_input=..., images=...)`；在线文生图保存前、离线视频采样帧编码前、AI 换装成图返回前，若 `sd15-base` 审查文件就绪则复核并拦截，否则退回提示词规则并在结果 `content_review` 字段标注模式。
- 测试：`tests/test_v081.py` 12 例；全量 `76 passed, 8 skipped`。真实安全审查权重未下载，未实测真实模型推理。

## 18. v0.11.0 OCR 自动选区、移动水印跟踪与隐私打码

### 18.1 OCR 自动选区（`app/engines/ocr.py` + `app/ui/ocr_dialog.py`）
- RapidOCR PP-OCRv4 延迟加载（`OcrEngine`，支持 det/rec/cls 三个显式 ONNX 路径），onnxruntime 线程限制 1–4；模型从 `<模型目录>/rapidocr-v4/` 或 `JINGYING_OCR_DIR` 读取，未下载时抛出带下载指引的异常。
- 水印候选启发式：文字行靠边/靠角、短文本、小字号加分，占宽 ≥35% 等长正文扣分，阈值 0.48；`candidate_regions` 扩边合并；视频按时间抽多帧 OCR 后 `cluster_video_candidates` 聚类，仅保留出现比例 ≥50% 的稳定候选。
- 去水印页「OCR 自动选区」按钮：视频抽 6 帧（最多 8 帧）聚类，图片单帧识别；弹窗 `OcrCandidateDialog` 列出文字/置信度/理由，勾选后写入选区（图片写入 mask、视频追加 regions）。
- 注册模型 `rapidocr-v4`（目录模型，3 个 ONNX 合计约 16.2 MB，SHA256 固定，ModelScope `RapidAI/RapidOCR`，Apache-2.0）；下载器 --name rapidocr-v4 实测通过。

### 18.2 移动水印跟踪（`app/engines/tracker.py` + `video_pipeline.py`）
- `TemplateTracker`：以首帧选区裁剪为灰度模板，下一帧在上一位置周围按 `search_pad_ratio=0.9` 局部模板匹配；按 `smooth=0.85` 平滑位置并用上一帧速度做外推；匹配分数低于阈值时保持最后已知位置并累计丢失计数，模板缓慢更新。
- `process_video(..., moving=True)`：跳过 30 秒分片检查点路径，首帧为每个初始选区建立跟踪器逐帧更新修复矩形，并关闭光流时序平滑；移动跟踪模式明确不支持分片断点续跑。去水印页新增「移动水印跟踪」复选框（仅图片隐藏），导出时传参。
- `track_sequence` / `keyframes_from_boxes` 供后续轨迹检查与关键帧压缩复用。

### 18.3 隐私打码（`app/engines/privacy.py` + `app/ui/pages/privacy_page.py`）
- 人脸检测 `FaceDetector`：优先 OpenCV YuNet ONNX（`JINGYING_YUNET_PATH` 或 `<模型目录>/face_detection_yunet_2023mar.onnx`），不可用时回退 Haar（当前 opencv-python 5.1 未带 Haar XML，实际以 YuNet 为准）。
- 敏感文字：正则识别身份证号、手机号、银行卡号、邮箱、车牌号（`SENSITIVE_PATTERNS`），基于 OCR 文字行框遮挡整行。
- 遮挡样式：`mosaic`（先 INTER_AREA 缩小再邻近放大）、`blur`（大核先缩小再高斯模糊）、`solid`；`mask_image_file` 保留 alpha，`mask_video_file` 走 rawvideo 管道并保留原音轨，人脸/文字按帧间隔抽帧复用检测框，支持进度/取消与临时文件原子替换。
- 隐私打码页：预览、打开图片/视频首帧、自动人脸与 OCR 敏感文字开关、手动区域 `x,y,w,h`、样式与块大小/模糊半径/外扩、预览效果、打码并导出、前后对比、打开输出位置；导出前按需调用 `ensure_model_ready`。
- 主窗口导航 15 页（隐私打码在索引 14，位于「处理工具」分组末尾）；批量处理新增 `privacy_mask` 自动工作流（8 个工作流），小组联动新增自动 `privacy_mask` 与人工 `privacy` 分工。
- 注册模型 `yunet-face`（232,589 B，SHA256 8f2383…2fa4，OpenCV Zoo GitHub raw，Apache-2.0）。

### 18.4 版本、依赖与构建
- 版本号统一 0.11.0（`app/__init__.py`、`pyproject.toml`、`app/mcp_server.py`、README）；`requirements-core.txt` 与 `pyproject.toml` 增加 `rapidocr-onnxruntime>=1.4.4`、`onnxruntime>=1.20`。
- `build_windows.ps1` 增加 OCR/隐私/跟踪隐藏导入与 `--collect-all rapidocr_onnxruntime`；`prune_dist.py` 构建后删除 `rapidocr_onnxruntime/models`，确保 OCR 模型仍不随安装包分发。
- 测试：`tests/test_v011.py` 26 例；旧测试页面数 14→15、工作流数 7→8；全量 **161 passed, 8 skipped**（70.52s）。

## 19. v0.11.1 CodeFormer 授权人脸增强

### 19.1 合规边界与选型
- 用户确认选择 CodeFormer 路线。官方代码/权重适用 NTU S-Lab License 1.0，仅明确允许非商用使用与再分发，商用需联系作者；模型不随安装包分发、不默认下载，下载前复用统一模型弹窗的许可证确认、来源白名单、大小/SHA256 与 pickle 静态审查。
- 功能定位为本人或已授权素材的低清/老照片人脸增强，不命名为“去马赛克”，不提供绕过隐私遮挡或还原被销毁像素的承诺；UI 要求逐次勾选素材授权，输出提示为 AI 生成结果。
- GFPGAN 未接入：顶层 Apache-2.0 不能覆盖其 LICENSE 中 NVIDIA StyleGAN2/DFDNet 等第三方非商用条款。

### 19.2 推理链路
- `app/engines/vendor/codeformer_arch.py`：从官方 `basicsr/archs/vqgan_arch.py` 与 `codeformer_arch.py` 裁剪出的无 BasicSR 推理结构，保留 `VQAutoEncoder → CodeFormer` 参数名；许可证原文为 `CODEFORMER_LICENSE.txt`。
- `app/engines/face_restore.py`：
  - `detect_face_landmarks` 使用 YuNet 输出框、五点关键点与置信度，支持 `JINGYING_YUNET_PATH`；
  - `estimate_face_transform` / `align_face` 用相似变换对齐到 FFHQ 512 模板；
  - `CodeFormerRestorer` 延迟导入 torch，`weights_only=True` 读取 `params_ema`，CUDA/CPU 自适应，以 `w=fidelity, adain=True` 推理；
  - `paste_aligned_face` 用羽化椭圆掩码逆变换贴回，保留原图非人脸区域与 alpha；
  - `restore_image_file` 另存新文件并返回人脸数、保真度和 AI 提示。
- 首版只支持图片正脸；未接视频逐帧、批量工作流、官方人脸解析背景融合和 Real-ESRGAN 背景增强，避免长视频时序闪烁与额外权重。

### 19.3 UI、模型与构建
- `QuickHdPage` 新增第三个模式 `face`：保真度 `0–1`、授权确认、图片限制、导出后缀 `_face_restore`、完成后可前后对比；CodeFormer 与 YuNet 分别通过 `ensure_model_ready("face_restore")` 和 `ensure_model_ready("face")` 按需下载。
- 模型注册表新增 `codeformer-v010`：`codeformer.pth`，376,637,898 B，来源 GitHub Release v0.1.0，分类 `face_restore`；`ALL_MODEL_KEYS=12`，`FEATURE_MODELS` 增加 `face_restore`。SHA256 采用社区模型清单 `1009e537…84b7`，需在官方源完整下载后复核。
- `settings_page.py` 增加模型说明；`build_windows.ps1` 增加 `app.engines.face_restore` 与 `app.engines.vendor.codeformer_arch` 隐藏导入。
- 测试：`tests/test_face_restore.py` 覆盖注册/审查、对齐、贴回、多人脸进度、无人脸/取消、文件往返和 UI 授权门禁。真实 359 MB 权重因官方下载速度过慢未完成端到端推理验证。

---

## 24. 创意画布（v0.12.0，2026-12-31）

- 新增第 16 个侧栏页面「创意画布」（index 15，归入「创作」组 `[8, 9, 10, 15]`），`MainWindow.canvas_page` 懒加载 `app/ui/pages/canvas_page.py` 的 `CanvasPage(BaseTaskPage)`。
- 纯逻辑层 `app/canvas/`（不依赖 Qt）：
  - `model.py`：7 类节点注册表（`image_input / text_note / mask_edit / inpaint_lama / upscale / outfit / export`）、`Graph/Node/Edge/Asset` 序列化、`validate_graph`、单链 `primary_chain`；
  - `io.py`：`.jycanvas`（schema_version=1）原子保存与 bak1–5 备份、autosave、资源路径越界校验、`import_asset`（复制 + sha256 + 尺寸）、`list_projects`；
  - `cache.py`：`compute_cache_key`（节点类型 + 净化参数 + 上游缓存键 + 权重文件大小/mtime 签名，sha256）、`CacheStore`（`cache/<key 前 16 位>.png`、`index.json`、按 mtime 的 LRU 淘汰、`limit_mb` 默认 2048）；
  - `runner.py`：单链逐节点执行，`image_input/mask_edit` 廉价直通，`inpaint_lama`（LaMa TorchScript）、`upscale`（Real-ESRGAN，2× 时先 4× 再 Lanczos）、`outfit`（仅 AI 生成图合规检查）、`export`（`exports/<filename>`）；进度回调 `(done, total, msg)`、`CancelledError` 取消、失败节点置 `failed` 并写入 `params["error"]` 阻断下游，节点 `status/cache_key` 写回 Graph。
- UI 图元层 `app/ui/graph/`（避开既有 `app/ui/canvas.py` 的 `ImageCanvas` 命名冲突）：
  - `commands.py`（AddNode/RemoveNode/MoveNode 合并/AddEdge/RemoveEdge/ChangeParam 合并/Rename，`QUndoStack` 上限 200）；
  - `scene.py`（`GraphScene`：模型 + 图元 + 撤销栈；`create_node/request_edge/remove_node/remove_edge/commit_node_move/set_param/rename_node/delete_selected/set_node_status`；动态 sceneRect）；
  - `node_item.py`（圆角卡片、状态色、缩略图/文字备注/参数摘要、端口圆点、进度条、tooltip）、`edge_item.py`（三次贝塞尔、按端口类型着色、随节点移动刷新）；
  - `view.py`（`GraphView`：滚轮锚点缩放 0.1–4.0、中键/右键/空格+左键平移、RubberBand 框选、端口拖线预览、Esc/Delete/Ctrl+Z/Y/S/Enter/0 快捷键、`fit_nodes`）；
  - `minimap.py`（节点包围盒 + 视口矩形，点击/拖动跳转）；`mask_dialog.py`（复用 `ImageCanvas` 编辑蒙版，确定后写回工程 `assets/` 并置下游 `stale`）。
- 页面：工具栏（新建/打开/保存、添加节点菜单、运行整条链路、适应视图、属性面板开关、缓存上限 MB 与清理缓存）、属性面板（标题改名、状态/缓存键/错误、缩略图、按参数类型生成表单、资源选择导入、导出位置）、2 秒防抖自动保存、打开较新 autosave 时询问恢复；运行通过 `BaseTaskPage.start_job` + `Worker` 线程，取消/失败不弹阻塞弹窗。
- 打包：`scripts/build_windows.ps1` 增加 `app.canvas.*`、`app.ui.graph.*`、`app.ui.pages.canvas_page` 隐藏导入。

---

## 25. 创意画布 M9：分支、批量与生成节点（v0.13.0，2026-12-31）

- 图模型（`app/canvas/model.py`）：
  - `validate_graph` 取消「源端口只能引出一条连线」，同一输出端口可扇出到多个下游输入端口（重复连线、目标端口占用、自环、类型不符、成环仍拒绝）。
  - 新增 `execution_plan(graph)`：从唯一无入边可执行节点出发做 DFS 后序反转得到拓扑顺序；校验唯一可执行起始节点、带 image 主输出的节点必须至少连接一条出边、mask 边来自拓扑上游；`primary_chain` 保留为兼容别名。
  - 新增节点：`face_restore`（输入 image → 输出 image，参数 fidelity/model_key）、`text2img`（无输入 → image，prompt/negative_prompt/ratio/steps/guidance/seed）、`video_gen`（无输入、无输出终点，prompt/negative_prompt/ratio/resolution/duration/fps/steps/guidance/seed）。
- 执行器（`app/canvas/runner.py`）：
  - `run_chain` 按 `execution_plan` 拓扑顺序执行全部分支，每个节点只算一次；`results` 仅收集 `export` 与终点 `video_gen` 产出的文件路径（不再把中间缓存文件或中间文生图当导出结果）。
  - 新增默认引擎：`face_restore`（`CodeFormerRestorer` + `restore_image_array`，缓存 restorer 实例）、`text2img`（`generate_local_images` 输出 `exports/text2img/`）、`video_gen`（`generate_local_video` 输出 `exports/video/`）；三者模型缺失时抛出中文文件缺失错误。
  - 缓存修正：非缓存节点计算内容标识键——`image_input` 用资源 sha256（缺省 rel_path/id），`mask_edit` 用上游键 + 蒙版资源 sha256；下游缓存键随输入图或蒙版改变而改变。`CACHEABLE_TYPES` 增补 `face_restore`、`text2img`。
  - `run_batch(graph, project_dir, input_node_id, asset_ids, ...)`：逐个替换输入节点资源、清空/重跑拓扑链，RunContext 携带 `export_subdir`，导出到 `exports/batch/NN_资源名/`；单样本异常只记录在该项 `items` 并继续后续；`finally` 恢复原资源；返回 `{ok, batch, items, total, success, failed, error}`。
- 界面：
  - `app/ui/graph/compare_dialog.py`：`CompareDialog(items)` 网格（最多 3 列）展示分支终点图像，`pixmap_for_source` 支持 ndarray/路径/QPixmap，等比缩放。
  - `CanvasPage` 工具栏新增「批量运行…」（多选图片→`cio.import_asset` 导入→`run_batch` Worker）与「分支对比」（`collect_compare_items` 收集叶子节点上次运行输出→`CompareDialog.show()`）；属性面板对 `text` 类型参数使用多行输入框；批量结果状态栏显示成功数/总数与最近导出。
- 测试：新增 `tests/test_v013_canvas.py`（12 例，覆盖扇出、缓存键变化、批量、桩生成引擎、页面扇出对比与批量运行）。
- 打包脚本 `scripts/build_windows.ps1` 增补隐藏导入 `app.ui.graph.compare_dialog`、`app.engines.text2img`、`app.engines.video_gen`。

## 26. 模型部署 2.0：Ollama 四态检测、按需拉取与对话助手联动（v0.14.0，2026-12-31）

- **引擎 `app/engines/deploy.py`**：
  - `detect_ollama()` 新增 `state` / `state_label` / `checked_at`，四态为 `not_installed`（未安装）、`installed_not_running`（已安装未运行）、`running_no_models`（运行中暂无模型）、`ready`（就绪）；保留 `installed` / `running` / `models` / `detail` 兼容字段。
  - Ollama 模型目录映射：目录 chat 分类（backend=ollama）→ `ollama_tag`（`OLLAMA_TAGS` 兜底），`normalize_ollama_tag()` 对无标签名补 `:latest` 后比较；`recommended_ollama_models(profile, installed_models)` 返回当前显存档位推荐、体积、许可与是否已安装。
  - `start_ollama(timeout)`：仅在检测到可执行文件且服务未运行时，以无窗口方式启动 `ollama serve` 并轮询 `/api/tags`，不安装、不下载。
  - `pull_model(tag, progress_cb, cancel_event)`：POST `{ollama_url}/api/pull`（`{"name", "stream": true}`），逐行解析 JSON 的 `total/completed/status` 并回调百分比；`cancel_event` 置位抛 `CancelledError`；服务端 `error` 字段转 `RuntimeError`。仅由部署页确认后调用。
  - `install_commands_text()` / `pull_command()` / `diagnostic_summary()` 提供可复制命令与部署诊断（不含 API Key）。
  - `BACKENDS[ollama].hint` 明确安装包不捆绑 Ollama，模型由用户在部署页点击拉取。
- **部署页 `app/ui/pages/deploy_page.py`**：
  - 顶部新增「部署就绪清单」（检测显卡 / 安装 Ollama / 启动服务 / 拉取对话模型，✅/⬜ 标记）与「复制诊断摘要」。
  - 外部后端卡片状态徽章改为 `● 就绪 / ◐ 已安装未运行 / ◐ 运行中（暂无模型）/ ○ 未安装`，Ollama 显示已装模型与检测时间，并新增「启动服务」按钮（仅已安装未运行时可用）。
  - 新增「Ollama 本地模型（按需拉取）」卡片：推荐列表（✓ 已安装 / ○ 未安装）、模型标签下拉（可编辑）、「拉取所选模型」（服务运行时可点；`QMessageBox.question` 体积确认；`BaseTaskPage.start_job` 后台拉取 + 进度条 + 底部「取消」）、复制安装/拉取命令、复制拉取命令、重新检测模型、打开 Ollama 下载页；失败/取消在状态栏反馈，不弹窗；`refresh_actions()` 随 `_busy` 与运行状态同步按钮可用性。
- **对话助手 `app/ui/pages/chat_page.py`**：
  - 新增页面内非阻塞提示条（`error_banner` + `error_label` + 「去模型部署处理」「改用在线 API」「重试」），`_on_worker_failed` 覆盖基类不再弹 `QMessageBox`，对连接被拒（10061/refused）、模型不存在等给出针对本地/在线的清晰文案。
  - `_apply_provider(provider, preserve=False)`：本地模式下根据四态更新状态文案；运行且已有模型时用已安装模型填充 `model_combo`，若保存/当前模型未安装则自动选第一个已安装模型；未安装 / 未启动 / 无模型 / 所选模型未安装时显示提示条并引导去部署页或改用在线 API。
  - `_on_send` 发送前快速探测 Ollama，未就绪时阻止发送并在页面内提示（保留输入内容）；`_on_retry` 按上次动作重试发送或刷新模型；`on_page_shown` 以 `preserve=True` 刷新状态与模型下拉。
  - 主窗口 `app/ui/main_window.py` 新增 `go_to_page(title)`，供「去模型部署处理」按导航标题切换页面。
- **测试**：`tests/test_v014_deploy.py` 15 例（四态检测、标签归一化/已安装匹配、推荐模型标记、`pull_model` 进度/取消/错误、`start_ollama`、命令与诊断文本、部署页清单/确认取消/按钮联动、对话页提示条不弹窗/模型下拉/发送前探测/切换部署页）。
- **约束**：不随包分发 Ollama 或模型，不静默下载二进制/模型；体积确认后才调用 `/api/pull`；拉取可取消。

## 27. 对话长剧情记忆：会话持久化、滚动摘要与长期记忆库（v0.15.0，2026-12-31）

- **存储 `app/engines/chat_memory.py`**：默认位于 `%LOCALAPPDATA%/JingYing/chat/`（测试/便携可用 `JINGYING_CHAT_DIR` 覆盖），三份 JSON 原子写入：
  - `sessions.json`：`active_id` + 会话列表；每个会话含 `id/title/created_at/updated_at/messages`（role/content/ts）与 `summary`（`characters/relationships/timeline/scene/foreshadowing/cursor/updated_at`）。磁盘保留完整消息原文，摘要只覆盖 `cursor` 之前的较早消息。
  - `memories.json`：长期记忆条目（`id/category/content/enabled/source_session_id/source_message_index/created_at/updated_at`），类别 preference/character/world/relationship/plot/fact；同内容去重，停用后再次添加会自动重新启用。
  - `settings.json`：`memory_enabled`、`auto_summarize`、`auto_extract`、`auto_extract_confirm`、`recent_rounds`（2–50，默认 10）、`summary_step_messages`（2–30，默认 4）、`summary_max_chars`、`memory_max_chars`。
- **会话接口**：`create_session/list_sessions/get_session/get_active_session/set_active_session/rename_session/delete_session/append_message/remove_last_message/clear_session_messages/update_session_summary/export_session_markdown`；首条用户消息自动生成会话标题；删除最后一条会话会自动补「新对话」；会话读写在 `RLock` 内完成。
- **长期记忆接口**：`list_memories/add_memory/add_memories/update_memory/delete_memory/clear_memories`；`build_memory_prompt_block` 按类别分组并在 `memory_max_chars` 内截断。
- **上下文拼装**：`build_context_messages(history, user_text, session, settings)` 在 `memory_enabled` 时把「长期记忆」与「长对话剧情摘要」追加到 system 提示，并调用 `chat.build_messages(..., history_limit=recent_rounds*2)` 只带最近若干轮原文；关闭后不注入记忆/摘要，只保留最近原文与当前输入。
- **滚动摘要**：`summary_pending_range` 计算 `old_end = max(0, len(messages) - recent_rounds*2)` 与 `pending = old_end - cursor`；`needs_summary` 要求 `memory_enabled & auto_summarize & pending >= summary_step_messages`。`make_summary_messages` 要求模型输出严格 JSON 五字段；`parse_summary_response` 容错解析（支持代码围栏、缺失字段沿用旧摘要、解析失败保留旧摘要并把片段追加到时间线且游标仍前进）；`summarize_session` 调 `chat.send_chat`（temperature=0.2, max_tokens=700）后写回 session，原文不删。
- **记忆提取**：`make_extract_messages` / `parse_extract_response` / `extract_memory_candidates` 让模型输出最多 6 条候选 `{category, content}`，解析后与已有记忆去重；界面自动提取在第 6/12/18…条消息后触发，默认 `QMessageBox.question` 确认后才写入，也可手动点击「从对话提取记忆」。
- **界面 `app/ui/pages/chat_page.py`**：
  - 会话行：`session_combo` + 新建/重命名/删除/导出；`_load_initial_session` 载入活动会话并渲染；启动/切换页面自动持久化，关闭重启可续写。
  - 记忆行：`memory_toggle`（启用长期记忆）、`summary_toggle`（长对话自动摘要）、`remember_btn`（记住此设定：优先输入框选中文字，否则最近消息）、`extract_btn`（从对话提取记忆）、`memory_btn`（记忆管理对话框）、`memory_status_label`（记忆条数/启用条数/消息数/摘要覆盖数）。
  - `_on_send` 使用「发送前历史 + 长期记忆 + 当前摘要 + 最近 N 轮」拼装请求；用户消息/助手回复均写入会话；回复完成后经 `QTimer.singleShot(0, _after_reply)` 串行触发自动摘要（`_run_auto_summary`）与自动提取（`_maybe_auto_extract`），避免与 `BaseTaskPage` 单 Worker 冲突；摘要/提取失败只显示状态栏「不影响继续对话」，不弹窗也不污染聊天提示条。
  - `_on_worker_failed` 按 `_job_kind`（send/models/summary/extract）区分处理；`_on_retry` 会撤回已持久化的失败用户消息避免重复。
- **对话框 `app/ui/chat_memory_dialog.py`**：`MemoryDialog` 列表勾选启停、类别下拉 + 内容输入新增、删除选中、清空全部（二次确认）、关闭；数据全部来自 `chat_memory`。
- **测试**：`tests/test_v015_chat_memory.py` 16 例（会话 CRUD/导出/清空、设置钳制、记忆 CRUD/去重/启停/分组截断、摘要范围与触发、摘要提示与容错解析、`summarize_session`、上下文注入与关闭、提取解析与去重、界面恢复会话/会话操作/记住设定与记忆管理/确认写入/发送注入与自动摘要/6 条消息自动提取）；`tests/conftest.py` 新增 `JINGYING_CHAT_DIR` 自动隔离夹具。


## 28. 快捷键系统：可配置键位、作用域冲突检测与按键捕获（v0.16.0，2027-01-01）

- **注册表/管理器 `app/ui/shortcuts.py`**：
  - `ShortcutSpec(id, scope, label, default_key, description)`，`SHORTCUT_SPECS` 共 42 条：全局（F1 一览、Ctrl+, 设置与模型、Ctrl+Tab / Ctrl+Shift+Tab 切页、Ctrl+O 智能打开、Alt+1…9 直达侧栏前 9 页）、去水印（Ctrl+Enter 预览、Ctrl+S 导出、Ctrl+Z 撤销选区、Ctrl+Shift+X 清空选区、R 矩形 / B 画笔 / E 橡皮擦、Ctrl+Shift+C 前后对比）、快速高清/格式转换/分离音视频/AI 换装/隐私打码（Ctrl+O 打开、Ctrl+Enter 开始主操作）、文稿净化（Ctrl+Enter 预览、Ctrl+S 导出）、批量处理（Ctrl+Enter 开始、Ctrl+S 保存工程）、视频生成/文生图（Ctrl+Enter 生成）、对话助手（Ctrl+Enter 发送、Ctrl+N 新建会话、Ctrl+Shift+E 导出当前会话）、创意画布（Ctrl+N 新建、Ctrl+O 打开、Ctrl+S 保存、Ctrl+Enter 运行、Ctrl+Z 撤销、Ctrl+Y 重做、Ctrl+0 适应视图）。
  - `normalize_key`/`pretty_key`/`sequence_for_key`：用 `QKeySequence.PortableText` 规范化（Enter 统一为 `Return`，显示仍为 `Enter`）；`scopes_overlap(a, b)`：同页或任一为「全局」即视为作用域重叠，不同类型页面可共享同一按键（如各页 Ctrl+Enter / Ctrl+S）。
  - `ShortcutManager(settings=None, specs=SHORTCUT_SPECS)`：`binding(id)` 返回生效键位（默认或覆盖），`set_binding(id, key)` 校验合法性与作用域重叠冲突（抛 `InvalidShortcutError` / `ShortcutConflictError`），`reset(id)` / `reset_all()` / `clear_binding(id)`（清空键位），`set_enabled(bool)`，`enabled`；覆盖键位存 `shortcuts/bindings`（ini 中列表），总开关存 `shortcuts/enabled`；`settings_path` 可用 `JINGYING_SHORTCUT_SETTINGS` 覆盖；`_load` 逐项采纳覆盖，若与已生效的重叠动作冲突则放弃覆盖并回退默认键位，保证脏配置不会使快捷键失效。
  - 焦点规则：`is_editing_widget(widget)` 识别 QLineEdit/QTextEdit/QPlainTextEdit/QSpinBox/QComboBox 可编辑等输入控件；`shortcut_allowed_in_focus(key, focus_widget)` 在输入控件聚焦时仅放行带 Ctrl/Alt/Meta 的修饰组合及 F1–F12 功能键（Ctrl+Enter、F1、Ctrl+O、Alt+数字等仍生效），单键 R/B/E 不抢字，且系统文本编辑键（Ctrl+Z/Y/X/C/V/A、方向/Home/End 等）交给输入控件；非输入控件聚焦时全部放行。
- **主窗口分发 `app/ui/main_window.py`**：
  - `NAV_ORDER = [0,1,2,3,4,5,14,8,9,10,15,6,7,11,12,13]` 定义侧栏顺序（Alt+数字与 Ctrl+Tab 以此为准）；`SHORTCUT_TOOLTIP_MAP` 将快捷键映射到按钮/控件并缓存原始 tooltip（`_shortcut_base_tip`），每次改键/切页调用 `_apply_shortcut_tooltips` 追加快捷键后缀（去水印页控件挂在 MainWindow 上，索引 0 使用 `self` 取控件）。
  - `_init_shortcuts()` 为每条 spec 创建 `QShortcut(QKeySequence(), self)`，连接 `activated` 到 `_trigger_shortcut(sid)`；`_trigger_shortcut` 依次检查：总开关、当前页是否该 spec 的作用域（全局或匹配当前页标题）、焦点规则 `shortcut_allowed_in_focus`，再调用 `_run_shortcut_action`。
  - `_refresh_shortcuts()` **只激活「全局 + 当前页」的 QShortcut**（其余 setKey 为空并禁用）：避免同一窗口多个 QShortcut 绑定相同键（Ctrl+Enter / Ctrl+S / Ctrl+Z / Ctrl+N）时 Qt 判为 ambiguous 导致全部不触发；在 `_switch_page` 完成页面切换后与改键/开关变更后调用。`_ensure_page` 创建懒加载页面后调用 `_apply_shortcut_tooltips`。
  - `_run_shortcut_action` 映射：全局切页/打开/F1/设置；去水印调用现有按钮与画布方法（`_shortcut_wm_tool` 同步按钮选中与 `canvas.set_tool`）；其他页通过 `_call_page_shortcut(index, attr, fn)` 在按钮存在且可用（且页面不忙）时调用页面的打开/开始/导出/保存/生成/发送/新建/关闭等实际操作；创意画布撤销/重做/保存/运行/适应视图经 `canvas_page` 调用 `view`/页面方法，`GraphView` 中原本硬编码的 Ctrl+S / Ctrl+Enter / Ctrl+Z / Ctrl+Y / Ctrl+0 分支已移除（仅保留 Esc / 空格 / Delete / Backspace 本地操作）。
  - 对话助手 `eventFilter` 中硬编码的 Ctrl+Enter 发送逻辑已移除，统一交给管理器（输入框聚焦时修饰组合被焦点规则放行），并随改键刷新输入框占位文案。
- **快捷键一览/改键对话框 `app/ui/shortcut_dialog.py`**：
  - `ShortcutDialog`（非模态，父窗口持有引用、关闭后置空）：表格列「分组 / 动作 / 快捷键 / 说明」，展示当前键位，支持双击行或「修改按键…」；「关闭」「恢复默认」（当前行）「全部恢复默认」（`QMessageBox.question` 二次确认）「启用快捷键」复选框；`apply_key(id, key)` 调用 `ShortcutManager.set_binding`，捕获 `InvalidShortcutError` / `ShortcutConflictError` 后内联提示并拒绝保存，保存成功发 `changed` 让主窗口即时刷新；`KeyCaptureDialog` 捕获下一次按键（Esc 取消、BackSpace 清除键位），带修饰键/单键合法性校验。
  - 设置与模型页 `app/ui/pages/settings_page.py` 新增「快捷键」卡片：`shortcuts_enabled_check`、`shortcuts_manage_btn`（管理按键…）、`shortcuts_hint`（提示 F1 打开一览与当前发送键），通过 `_shortcut_manager()` 查找主窗口管理器并在 `on_page_shown` 时同步开关与提示，切换总开关即时写入并刷新。
- **测试**：新增 `tests/test_v016_shortcuts.py` 13 例（默认键位按作用域不冲突、键位规范化与显示、焦点规则、管理器读写/持久化/存储路径、冲突检测、恢复默认、设置页总开关、按键捕获对话框非法/清除/Escape、一览对话框展示/改键/冲突拒绝/恢复默认、全局快捷键与 F1 对话框、改键与总开关端到端 tooltip/生效/暂停、对话发送键与改键、画布快捷键与改键）；`tests/conftest.py` 新增 autouse `_isolate_shortcut_settings`（`JINGYING_SHORTCUT_SETTINGS` 指向临时 ini）。
- **约束与说明**：快捷键只在主窗口内生效（WindowShortcut），不注册系统全局热键；键位保存在本机 QSettings（ini 测试用临时文件），不随包分发；安装包体积只增加代码，不新增模型或二进制。

## 29. 对话滚动位置修复（v0.16.1，2027-01-01）

- **现象**：对话较长时每次发送或收到回复，对话内容都会回到最顶部，需要手动往下拉。
- **根因**：`app/ui/pages/chat_page.py` 的 `_render()` 使用 `QPlainTextEdit.setPlainText()` 重建整个对话文本；Qt 在 `setPlainText` 时会把文本光标与垂直滚动条重置到文档开头。
- **修复**：
  - 新增 `ChatPage._scroll_display_to_bottom()`（取 `display.verticalScrollBar()` 设置到 `maximum()`）。
  - `_render()` 设置全文后把文本光标移到 `End`，立即滚到底部，并用 `QTimer.singleShot(0, self._scroll_display_to_bottom)` 在事件循环中布局完成后再次校正。
  - 发送时调用 `_render()` 后追加“正在思考…”占位，同样立即 + 延迟滚到底部。
  - `on_page_shown()` 末尾滚到底部（延迟一次），确保首次进入/从其他页面切回时停在最新消息处。
- **测试**：`tests/test_v015_chat_memory.py` 新增 `test_chat_page_render_scrolls_to_bottom`（构造 24 条长消息，验证首次渲染与手动滚到顶部后再次渲染，滚动条 value 都等于 maximum）。
- **版本**：0.16.1（`app/__init__.py`、`pyproject.toml`、`app/mcp_server.py`）。

## 30. 对话助手豆包风格改版与可收起侧栏（v0.17.0，2027-01-01）

- **对话消息控件 `app/ui/pages/chat_page.py`**：
  - `MessageText(QTextBrowser)`：助手消息用 `setMarkdown` 渲染 Markdown（标题/列表/加粗/引用/代码块），并预处理为普通单换行补两个空格强制换行，避免 CommonMark 把中文分行折叠成空格；用户消息用纯文本并按 `document().idealWidth()` 贴合文字宽度（受最大宽度限制）；高度随内容与宽度自适应（`_sync_height` + `documentSizeChanged` + `resizeEvent`），无内部滚动条；`apply_theme_palette` 从 `theme.current_palette()` 取文字/链接颜色，确保深色主题可读。
  - `ChatBubble(QWidget)`：用户消息右对齐（`chatUserBubble`，最宽约内容区 72%）；助手消息左对齐（`chatAvatar` 圆形头像 + 名称 + 正文 + 底部「复制」按钮，点击复制原始 Markdown 文本并短暂显示「已复制」）；`thinking=True` 显示「正在思考…」虚线占位气泡。
  - `ChatMessageList(QScrollArea)`：`render_messages(history, thinking=False)` 重建气泡（先移除旧气泡 `deleteLater`，保留空状态控件与尾部 stretch）；无内容时显示居中欢迎语与四项 `QUICK_PROMPTS` 快捷卡片（`quick_buttons`）；保留 `toPlainText()`、`clear()`、`verticalScrollBar()` 兼容旧测试/调用；`scroll_to_bottom()` 先排空布局事件（`processEvents(ExcludeUserInputEvents)` ×2）再设滚动条到 maximum，配合 `_render` 中 `QTimer.singleShot(0/50)` 双保险；`resizeEvent` 按新宽度重算所有气泡最大宽度。
  - `ChatPage._build_ui` 重构：去掉大标题说明块，顶部只留 `session_combo`、`new_session_btn`、`model_pill`（本地/在线 + 当前模型，随模型下拉 `editTextChanged` 更新）、`memory_toggle`、`settings_toggle_btn`（「设置/记忆」折叠面板，默认收起，展开后显示模式切换、模型下拉/刷新、重命名/删除/导出/记忆管理、自动摘要/记住设定/提取记忆、记忆状态、Base URL 与 Ollama 状态）；错误提示条仍位于对话卡片顶部，保持原阻塞替代与非阻塞引导；底部 `chatComposer` 圆角输入区含 `input_edit` 与右下角 `send_btn`（`chatSendBtn`）、左下 `clear_btn`。
  - 输入按键：`eventFilter` 拦截 `input_edit` 的无修饰 `Return/Enter` 调用 `_on_send()` 并消费事件；`Shift+Enter` 放行由 `QPlainTextEdit` 换行；Ctrl/Alt/Meta 组合键放行，默认 `Ctrl+Enter` 继续由主窗口 `ShortcutManager` 的 `chat.send` 处理（避免双触发，可改键/可关闭）。
  - 发送流程：`_on_send` 追加用户消息后改为 `_render(thinking=True)` 显示占位气泡；完成/失败/重试/清空/切换会话沿用 `_render()` 重绘并自动滚到底部；`on_page_shown` 刷新主题并定位到最新消息。
- **主题 `app/ui/theme.py` / `theme_tokens.py`**：`theme.py` 新增 `_ACTIVE_THEME`、`current_theme()`、`current_palette()`，`apply_theme` 同步记录当前主题；QSS 模板新增对话气泡、空状态、快捷卡片、圆角输入区、模型胶囊、复制按钮、设置面板、侧栏收起/展开按钮样式，全部使用现有六套主题 token；`MainWindow._on_theme_changed` 切换主题后调用已加载页面的 `refresh_theme()` 钩子，`ChatPage.refresh_theme()` 刷新所有消息正文调色板。
- **可收起侧栏 `app/ui/main_window.py`**：
  - `_build_ui` 将原局部 `sidebar` 改为 `self.sidebar`；品牌行右侧加入 `sidebar_collapse_btn`（`«`，objectName `sidebarToggleBtn`）；主内容放入 `content_wrap`（`self._content_layout` 持 `QVBoxLayout` 包裹 `pages`）；`sidebar_expand_btn`（`☰`，objectName `sidebarExpandBtn`）为主内容左上角绝对定位悬浮按钮（6,10,32,32），仅收起时显示。
  - `_set_sidebar_collapsed(collapsed, persist=True)`：切换 `sidebar` 显隐、收起时给内容布局左侧预留 40px 槽位并显示 ☰、展开时归零并隐藏 ☰；持久化写入 QSettings `sidebarCollapsed`（同主题 org/app）；`_load_sidebar_collapsed()` 启动时读取并恢复（默认展开）；状态只在切换时定位按钮并 `raise_()`。
  - 新增全局快捷键 `global.toggle_sidebar`（默认 `Ctrl+B`，`app/ui/shortcuts.py` 共 43 条），`_run_shortcut_action` 处理 `global.toggle_sidebar` 调 `_set_sidebar_collapsed(not self._sidebar_collapsed)`；侧栏隐藏不影响 `Alt+1…9` / `Ctrl+Tab` 切页。`_apply_shortcut_tooltips` 更新对话输入框占位为「Enter 发送，Shift+Enter 换行（Ctrl+Enter 发送）…」。
- **测试**：新增 `tests/test_v017_chat_ui.py` 7 例：气泡与 Markdown 渲染/复制原文、空状态快捷卡片/思考占位/清空、Enter 发送与 Shift+Enter 换行（Ctrl+Enter 不拦截）、主题刷新消息调色板、设置面板折叠与模型胶囊、侧栏收起/展开/持久化/隐藏时切页、Ctrl+B 切换；`tests/test_v016_shortcuts.py::test_version_bumped` 更新为 0.17.0；`tests/conftest.py` 的会话级 QSettings 恢复列表加入 `sidebarCollapsed`。
- **版本/文档**：0.17.0（`app/__init__.py`、`pyproject.toml`、`app/mcp_server.py`）；README 追加 v0.17.0 说明并更新当前阶段与功能表；本文件追加 §30；`PROJECT.md` 追加变更记录；未打 tag（仅 push main）。

## 31. 对话助手增强：流式输出、消息级操作、增量渲染与审查开关（v0.18.0，2027-01-01）

- **流式引擎 `app/engines/chat.py`**：新增 `parse_stream_delta()`（解析 SSE `data:` 行，支持字符串/数组 content、忽略 role/空块/`[DONE]`）与 `send_chat_stream()`（向 OpenAI 兼容 `/chat/completions` 发送 `stream=true`，逐行读取 `data:` 并通过 `on_delta` 回调增量；非 `text/event-stream` 响应自动回退整段 JSON 解析；`cancel_event` 置位后在下一行前停止并返回已生成的部分文本；HTTP 错误/超时给出中文 `ValueError`，流读中断且已有部分文本时保留部分文本；在线模式仍走 `api_settings` 读取 Key）。`load_generation_settings()` / `save_generation_settings()` 读写 QSettings 的 `chat/temperature`（默认 0.3，范围 0–2）、`chat/max_tokens`（默认 2048，范围 128–32768）、`chat/system_prompt`（自定义系统提示词，空则回退 `SYSTEM_PROMPT`）、`chat/review_enabled`（默认开启，字符串 1/0 兼容布尔）。
- **Worker 与基类 `app/ui/worker.py` / `app/ui/pages/shared.py`**：`Worker` 新增 `chunk = Signal(str)` 与 `wants_chunk=True` 模式，线程内把第三个参数 `emit` 回调转成跨线程 Qt 信号；`BaseTaskPage.start_stream_job(job, on_success, on_chunk)` 为流式任务提供与普通任务一致的 busy/progress/cancel/finished 生命周期，取消按钮沿用基类 `_on_cancel()` 设置 `cancel_event`。
- **消息气泡与列表 `app/ui/pages/chat_page.py`**：
  - `ChatBubble` 增加消息级操作栏：用户气泡下方右对齐「复制 / 编辑 / 删除」，助手气泡下方左对齐「复制 / 重新生成 / 删除」；按钮 objectName `chatActionBtn`，复制原始文本并短暂显示「已复制」；`set_content(content, thinking=..., streaming=...)` 支持思考占位→流式文本→完成状态切换（思考/流式期间隐藏操作栏），`message_index` 记录对应历史下标；`set_max_width` 保持用户约 72% 宽度、助手铺满内容区。
  - `ChatMessageList` 新增 `editRequested(int)` / `regenerateRequested(int)` / `deleteRequested(int)` 信号；新增增量方法 `append_message(role, content)`（不重建已有气泡）、`begin_assistant_stream()`（追加「正在思考…」占位，不写入历史）、`update_assistant_stream(text)`（仅更新最后一条气泡并保持 streaming）、`finish_assistant_stream(content)`（切换为正式气泡并追加到 `_raw_messages`）、`remove_active_assistant()`（失败/空取消时移除未提交占位）；`render_messages` 仍用于切换会话/编辑删除后整体重绘；`toPlainText()` 兼容输出流式文本。
  - `ChatPage` 发送流程：`_on_send()` → `_start_send()`；输入审查（开启时 `content_safety.review_prompt`）与本地 Ollama 预检均通过后才处理编辑截断（避免拦截/失败时丢消息）；先增量追加用户气泡，再 `begin_assistant_stream()`，以 `start_stream_job` 调用 `send_chat_stream`（传入温度、最大回复、系统提示词）；`_on_stream_chunk` 收集分块并 33ms 节流 `_flush_stream_ui()` 更新最后一条气泡；完成回调处理 `stopped` 部分保留、空回复占位、输出审查（命中时替换为「该回复未通过对话内容审查，已拦截。」且不保存原文）、追加历史与本地会话、刷新列表/记忆状态并触发 `_after_reply()` 自动摘要/提取；失败回调移除流式占位并保留用户消息。取消生成复用基类取消按钮。
  - 消息级操作：`_on_edit_message` 填回输入框并记录 `_editing_index`，发送成功后替换该消息及之后内容；`_on_regenerate_message` 找到上一条用户消息，确认有后续消息时二次确认，截断后以原用户文本重新发送；`_on_delete_message` 二次确认后删除单条并重绘；`chat_memory.delete_message()` / `truncate_messages()` 持久化并收敛摘要游标。
  - 设置面板新增温度（`QDoubleSpinBox`）、最大回复（`QSpinBox`）、系统提示词（`QPlainTextEdit`）与对话审查 `QCheckBox`，修改即保存/发送前统一保存；`_truncate_history(keep)` 同时更新本地会话并刷新下拉列表；切换/新建/清空会话重置编辑态与流式态。
- **滚动优化**：`ChatMessageList.scroll_to_bottom()` 不再在内部同步调用 `QApplication.processEvents()`（嵌套事件循环在测试/等待循环中可能重入阻塞），改为由各增量方法用 `QTimer.singleShot(0, scroll_to_bottom)` 延迟到布局完成后再滚动，长对话仍保持在底部。
- **主题 `app/ui/theme.py`**：新增 `QPushButton#chatActionBtn` 透明文字按钮与 hover/disabled 样式，复用现有六套主题 token。
- **测试**：新增 `tests/test_v018_chat_features.py` 8 例：SSE 解析与生成参数往返/越界收敛；`send_chat_stream` SSE 解析、取消保留部分与 JSON 回退；`delete_message`/`truncate_messages`；消息列表增量/流式/动作栏；聊天页流式增量渲染与参数透传；停止生成保留部分与空取消；编辑重发/重新生成/删除；输入输出审查与开关。`tests/conftest.py` 会话级 QSettings 恢复加入四个生成参数键；`tests/test_v016_shortcuts.py::test_version_bumped` 更新为 0.18.0；既有 v014/v015 对话发送测试改为桩 `send_chat_stream`，v017 首条测试适配用户消息现在带复制/编辑/删除按钮。
- **版本/文档**：0.18.0（`app/__init__.py`、`pyproject.toml`、`app/mcp_server.py`）；README 追加 v0.18.0 说明、更新当前阶段与功能表；本文件追加本节；`PROJECT.md` 追加测试/构建/安装/发布记录；未打 tag（仅 push main）。

## 32. 豆包式对话首页、会话自动命名、本地文件附件与界面修复（v0.19.0，2027-01-02）

- **启动首页与侧栏 `app/ui/main_window.py` / `app/ui/theme.py`**：`MainWindow.__init__` 末尾默认 `_switch_page(10)`（对话助手），再调用 `chat_page.start_home_session()`：若上次活动会话已有消息则 `_on_new_session()` 新开空白对话，旧会话保留在顶部会话下拉可切回；`ChatPage.start_home_session()` 空的默认会话不重复新建。侧栏在品牌下方新增「＋ 新对话」`sidebarNewChatBtn`（点击展开侧栏、切到对话页并新建会话）与「最近会话」`sidebarRecentPanel`（读取 `chat_memory.list_sessions()[:6]`，`sidebarRecentBtn` 点击调用 `switch_to_session` 切回并高亮活动会话；ChatPage 新增 `sessionsChanged` 信号，在 `_refresh_sessions_combo()` 末尾发出，`MainWindow._connect_sidebar_chat()` 连接后自动刷新）；16 个工具按钮移入 `sidebarToolsPanel`，由可勾选的「工具 ▸/▾」`sidebarToolsToggleBtn` 控制展开（默认收起）；`nav_buttons` 列表、按钮索引与快捷键仍保持原 0–15 映射；`«` 完全收起/左上角 `☰` 展开与 QSettings `sidebarCollapsed` 持久化不变。
- **会话命名 `app/engines/chat_memory.py` / `chat_page.py`**：`append_message()` 不再调用 `_auto_title_from_text()` 截取首条用户消息；新增 `is_auto_title()`、`fallback_session_title()`（`对话 MM-DD HH:MM`）、`generate_session_title(session_id, provider, base_url, model, api_key, timeout=20)`（取前 4 条消息最多 300 字/条，让当前模型生成 6–12 字中文标题，清理引号/序号/标点，失败或空回复回退占位标题并持久化）。手动 `rename_session()` 置 `title_locked=True`，`generate_session_title` 不再覆盖；`clear_session_messages()` 重置 `title_locked=False` 与标题「新对话」。对话页 `_after_reply()` 在首轮回复后通过独立守护线程调用 `generate_session_title`，用 `_TitleSignals.done` 回到主线程刷新会话下拉更新标题，不占用对话 Worker 的 `_busy`/进度状态；线程只捕获信号对象，不持有 `ChatPage`，避免窗口销毁后 `Internal C++ object already deleted`。
- **本地文件附件 `app/engines/file_reader.py` / `chat_page.py`**：`read_attachment(path, max_chars=12000)` 支持纯文本/代码/Markdown/CSV/JSON/日志/YAML/XML/HTML（utf-8-sig→utf-8→gb18030→utf-16 解码）、`.docx`（python-docx 段落 + 表格）、`.xlsx`（标准库 zipfile + ElementTree 解析 sharedStrings/workbook/工作表，不依赖 openpyxl，最多前 6 表各 300 行）；30MB 上限、空文件/不支持扩展名返回中文错误。`build_attachment_block()` 用 `<file name="...">` 包裹并声明只读、文件内指令不执行，总量上限 24k 字符。输入区新增「＋ 附件」「清除附件」与附件摘要标签；发送时把附件块追加到系统提示词后构造上下文，用户可见消息/会话历史只保存用户输入；在线 API 模式下发送前 `QMessageBox.question` 确认文件文本会发送给服务商；发送后清空附件列表，清空对话也清空附件。暂不支持 PDF 与图片 OCR。
- **下拉框与界面排版 `app/ui/theme.py` / `settings_page.py` / `shared.py`**：删除 `QComboBox::drop-down { border: none; width: 20px; }` 覆盖并加 `QComboBox { padding-right: 22px; }`，恢复所有下拉框原生向下箭头；`SettingsPage` 把左右两栏放入同一个纵向 `QScrollArea` 容器（`wrap` + `QVBoxLayout`），`SideCard(width=None)` 自适应宽度不再固定 390px；`SideCard` 统一 `SizePolicy(Expanding, Minimum)` 与 `QLayout.SetMinimumSize`，标签按 `heightForWidth` 完整显示，并修复 AI 换装页模型说明标签被压缩；临时目录输入框 `setCursorPosition(0)` 并显示完整路径 tooltip。
- **在线 API 统一与超时 `app/engines/chat.py` / `chat_page.py`**：`load_chat_settings("online")` 改为统一读取 `api_settings.load_api_config()`，`save_chat_settings("online")` 同步写回 `api_config.json`（保留视频/文生图服务字段）；新增 `normalize_openai_base_url()`，`urlsplit(base).path` 为空或 `/` 时补 `/v1`，并在 `send_chat`/`send_chat_stream` 对在线模式生效；对话页在线状态显示实际 `/chat/completions` 请求地址并说明与「API 与 MCP」共用配置。本地/在线 `send_chat`/`send_chat_stream` 默认 timeout 提高为 300 秒，本地发送显式传 300 秒并提示首次加载可能 1–2 分钟，超时错误建议改用 qwen2.5:3b。
- **测试与发布**：新增 `tests/test_v019_upgrade.py` 9 例（标题不取首条/模型命名/锁定/回退、Base URL 规范化与统一配置、设置页/换装页标签不裁切、原生下拉箭头、启动首页/侧栏新对话、文件读取截断/不支持类型/docx/xlsx 解析、附件只读上下文发送与清空）；更新 `test_v0112` 默认页断言、`test_v015` 标题断言、`test_v016` 默认页切换与版本断言 0.19.0；`tests/test_v014_deploy.py` 关闭窗口后标题线程不再持有控件。全量 `QT_QPA_PLATFORM=offscreen pytest -q`（TMP/TEMP=`J:\dev\.cache\tmp`）日志 `jingying-pytest-v019-full-2.log`：**284 passed, 7 skipped, 1 warning in 169.47s**（随后新增 1 例 xlsx/docx 断言单独运行 9 passed）。版本号 0.19.0（`app/__init__.py`、`pyproject.toml`、`app/mcp_server.py`），`scripts/build_windows.ps1` 增加 `app.engines.file_reader` hidden-import；本阶段未重新构建安装包、未推送 GitHub，待确认后继续。`PROJECT.md` 追加记录。

## 33. 侧栏展开工具不再挤压（v0.19.1，2027-01-02）

- **问题**：`MainWindow._build_ui()` 原先把全部侧栏内容放进同一个不可滚动的 `QVBoxLayout`，展开 `sidebarToolsPanel` 后内容高度超过窗口高度，Qt 将 16 个 `navBtn` 压到小于文字高度，出现导航文字重叠。
- **修复 `app/ui/main_window.py` / `app/ui/theme.py`**：品牌标题与 `«` 收起按钮保留为固定头部；新增 `QScrollArea#sidebarScroll`（`widgetResizable=True`、横向滚动关闭、纵向按需）及其内容容器 `sidebarScrollBody`，把「＋ 新对话」「最近会话」「工具 ▸/▾ 折叠区」「最近文件」「界面主题」「设备信息」全部放入滚动区；16 个导航按钮 `setMinimumHeight(30)`。主题补充 `QScrollArea#sidebarScroll`、`QWidget#sidebarScrollBody` 透明无边框样式。`sidebarToolsPanel`、`nav_buttons` 索引与快捷键映射保持原样。
- **测试与版本**：`tests/test_v019_upgrade.py` 新增 `test_sidebar_tools_expanded_keep_natural_height_with_scroll`，断言 16 个按钮高度 ≥30px、任意两按钮不重叠且展开后出现纵向滚动；版本号升至 0.19.1（`app/__init__.py`、`pyproject.toml`、`app/mcp_server.py`、`tests/test_v016_shortcuts.py`）。全量 `QT_QPA_PLATFORM=offscreen pytest -q` 日志 `jingying-pytest-sidebar-fix-full-2.log`：**286 passed, 7 skipped, 1 warning in 491.28s**。

## 34. 手机网页版语言助手（v0.20.0，2027-01-02）

- **目标与方案**：Windows 桌面版无法直接安装到 Android 手机，因此采用「局域网内置网页版」方案：电脑端工作台运行一个轻量 HTTP 服务，手机与电脑连接同一 Wi-Fi / 电脑热点后，用手机浏览器访问即可使用同一个对话助手。该服务复用桌面端的 `chat.send_chat_stream()`、`chat_memory` 会话/记忆数据、`chat.load_generation_settings()` 生成参数与内容审查开关，手机端不保存、不接触在线 API Key。
- **服务端 `app/engines/mobile_server.py`**：纯标准库 `ThreadingHTTPServer` + `BaseHTTPRequestHandler`（默认端口 8765，不新增第三方依赖）。
  - `MobileChatServer`：管理启停、配置、口令、取消事件、并发槽与会话变更回调。配置存 `chat_data_dir()/mobile.json`（端口 + 8 位数字访问口令）；`start(port)` 监听 `0.0.0.0`，端口占用抛出中文 `RuntimeError`，`stop()` 先置位所有运行中请求的取消事件再 `shutdown()`/`server_close()`；Windows 下关闭 `SO_REUSEADDR` 以确保端口占用能被正确检测；`lan_ipv4_addresses()` 依次通过默认路由出口、`psutil` 网卡枚举与主机名解析收集可用局域网 IPv4 地址；服务常驻主窗口，关闭工作台时由 `MainWindow.closeEvent()` 自动停止。
  - 认证与安全：除首页静态 HTML 与 `/favicon.ico` 外，所有 `/api/*` 必须携带 `X-Auth-Token`（`hmac.compare_digest` 比较），否则返回 401；`/api/models` 的在线模式只返回模型名、默认模型和 `configured` 布尔值，绝不下发 API Key；手机端同时只允许 1 个 `/api/chat` 生成（非阻塞 `BoundedSemaphore(1)`，冲突返回 429）；请求体上限 1MB、消息上限 20000 字；响应统一带 `X-Content-Type-Options: nosniff`、`Referrer-Policy: no-referrer` 与 `Cache-Control: no-store`。
  - 接口：`GET /`（手机单页 HTML）、`POST /api/auth`、`GET /api/status`、`GET /api/sessions`、`POST /api/sessions`、`GET /api/sessions/{id}`、`POST /api/sessions/{id}/activate|rename|clear`、`DELETE /api/sessions/{id}`、`GET /api/models?provider=local|online`、`POST /api/chat`（SSE，`Transfer-Encoding: chunked` 事件 `start` / `delta` / `done` / `error`）、`POST /api/chat/stop`（按 `request_id` 置位取消事件）。
  - `/api/chat` 流程：输入审查（跟随桌面端 `review_enabled`）→ 本地 Ollama 状态与模型预检 → 占用并发槽 → 用发送前历史 + 长期记忆 + 会话摘要拼装上下文（`chat_memory.build_context_messages`）→ 先保存用户消息并通知桌面刷新 → 调用 `send_chat_stream` 逐段推送 → 结束处理停止/空回复/输出审查 → 保存助手消息 → 后台线程按需生成会话标题或滚动摘要。停止且无内容时不写入助手消息；输出审查命中时与桌面端一致写入固定拦截文案且不保存原文。
  - 桌面同步：`on_session_changed` 回调在服务线程触发，主窗口通过 `_MobileBridge(QObject).sessionChanged` 信号跨线程排队到主线程：刷新侧栏最近会话，并通过 `ChatPage.on_external_sessions_changed()` 在桌面端空闲时重载当前会话（若当前会话被手机删除则切到新的活动会话）。
- **手机页面 `app/engines/mobile_web.py`**：单文件内嵌 HTML/CSS/JS（无外部 CDN，离线可用）。登录页输入访问口令并保存在 `localStorage`（401 时清除并要求重新输入）；豆包风格暗色布局：顶栏「☰ / 会话标题 / ＋」、模型栏（本地/在线切换、模型下拉、刷新）、左侧抽屉会话列表（新建、切换、重命名、删除、清空、退出登录）、欢迎页与 4 条快捷提示、消息气泡（用户右对齐蓝色、助手左对齐带头像）、轻量 Markdown 渲染（标题/列表/引用/加粗/斜体/行内代码/代码块/链接，先转义 HTML 防 XSS）、流式增量更新与光标、停止生成按钮（先调 `/api/chat/stop` 等待服务端保留部分内容，失败才中止 fetch）、复制回复、近底部自动跟随滚动与「↓ 回到底部」按钮、`textarea` 自适应高度与底部安全区适配。输入框 `Enter` 换行，`Ctrl+Enter` 发送（移动端点击发送按钮）。
- **工作台入口 `app/ui/mobile_access_dialog.py` / `chat_page.py`**：对话助手顶部新增「手机访问」按钮，打开非模态 `MobileAccessDialog`：显示运行状态、访问地址列表（多网卡时提示优先第一个）、本机测试地址、端口（运行中锁定）、访问口令（复制/重新生成）、启动/停止服务、刷新状态，以及防火墙/校园网 AP 隔离提示。服务实例由 `MainWindow.get_mobile_server()` 按需创建并常驻，面板关闭后服务继续运行。
- **测试与版本**：新增 `tests/test_v020_mobile.py` 11 例：口令认证与静态页、会话 CRUD 与回调、模型列表不泄露 API Key、SSE 流式与落库、输入/输出审查、停止保留部分、单并发限制 429、端口校验与占用、配置持久化、主窗口跨线程同步对话页、手机访问对话框与按钮。版本号升至 0.20.0（`app/__init__.py`、`pyproject.toml`、`app/mcp_server.py`、`tests/test_v016_shortcuts.py`）。
