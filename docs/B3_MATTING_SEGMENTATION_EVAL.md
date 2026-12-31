# B3 评估：BiRefNet-lite 与 SAM2 / MobileSAM 接入设计

- 日期：2026-12-31
- 对应清单：B 组 `b3`（P1，抠图/分割，P0 新增）
- 状态：**评估与设计，尚未改代码、未下载权重**
- 结论先行：三项候选许可均为宽松开源（BiRefNet MIT / SAM2.1 Apache-2.0 / MobileSAM Apache-2.0），可走 **ONNX Runtime 独立推理**，不引入 diffusers/transformers/torch 新依赖、不随安装包分发权重；建议先做 **BiRefNet-lite 一键抠图（P1）**，再做 **MobileSAM 点选/框选辅助蒙版（P2）**，SAM2.1-tiny 视频跟踪放 P3。

---

## 一、候选模型事实核查（2026-12-31 联网）

| 模型 | 开发方 | 代码/权重许可 | 代表 checkpoint 与体积 | 备注 |
|---|---|---|---|---|
| **BiRefNet**（v1） | ZhengPeng7（Peng Zheng） | **MIT**（Hugging Face 模型卡 `License: mit`；rembg 也以 `birefnet-general` 等名义收录） | `BiRefNet-portrait` safetensors 约 **885 MB**（swin_v1_large 骨干）；`BiRefNet_lite`（社区称 v1-lite）ONNX 约 **224 MB**（社区分发）；rembg 另提供 `birefnet-general`（ONNX，约 1 GB 量级）、`birefnet-general-lite`、`birefnet-portrait`、`birefnet-dis`、`birefnet-hrsod`、`birefnet-dynamic` | 2026-12 官方发布 **BiRefNet-V2**，明确“code, models, and weights 全部 MIT”；v1 的 general(2048×2048) 在 DIS-VD 上 S-measure 0.927 |
| **SAM 2.1**（Meta Segment Anything Model 2.1） | Meta FAIR | **Apache-2.0**（代码与 checkpoint 均是） | `sam2.1_hiera_tiny` **38.9M 参数**，checkpoint 约 **156 MB**；`small` 46M/约 184 MB；`base+` 80.8M/约 324 MB；`large` 224.4M/约 898 MB | 支持点、框提示；社区已有 ONNX 导出（SharpAI/sam2-hiera-tiny-onnx 约 155 MB）和通用导出工具（sam_exporter），但**第三方导出需我们自行校验 SHA256 与输出一致性** |
| **MobileSAM** | Chaoning Zhang 等 | **Apache-2.0**（Kornia 文档标注；官方仓库支持 ONNX 导出） | ViT-T 编码器蒸馏自 SAM ViT-H，参数约 **9.8M**；社区 ONNX（Heliosoph/sam-onnx 约 43 MB，模型卡 Apache-2.0）；rembg 也提供 MobileSAM 的 encoder/decoder 拆分 ONNX | 编码器 + 解码器分离结构，CPU 可跑；适合低显存档 |

### 许可结论

- 三者均为宽松开源（MIT / Apache-2.0），可商用（需保留版权与许可声明），不属于 b1 里需要警示的 `non_commercial / conditional / unknown` 分层。
- 仍需遵守产品原则：**权重不随安装包分发、不默认下载**，下载前弹窗展示来源、SHA256、许可名称，走现有 `model_dialog` 授权确认流程；在 `model_catalog` 中 `license_tier = permissive`。
- 注意 BiRefNet 官方 Hugging Face 用法依赖 `trust_remote_code=True`（自定义模型代码），**本应用不采用远程代码，只加载 ONNX**（或自实现结构加载裸权重），避免执行外部代码的安全风险。
- 第三方 ONNX 导出（SharpAI、Heliosoph、HivisionIDPhotos 等）不是官方发布物：若采用，必须由我们先做**输出一致性抽查**（与官方 Torch 推理对比 IoU / 视觉检查）并固定 SHA256；否则优先采用官方仓库权重自行导出 ONNX 并入库校验值。

---

## 二、体积、显存与耗时的初步评估（待实测）

| 方案 | 权重体积 | 显存/内存 | 预计速度（单图） | 适配档位 |
|---|---|---|---|---|
| BiRefNet-lite ONNX（1024×1024 输入） | ~224 MB | GPU 约 2–4 GB；CPU 可跑但慢 | GPU 约 1–3 秒；CPU 约 5–15 秒（待实测） | v4 起（CPU/4GB）；v6 以上更稳 |
| BiRefNet-general ONNX（1024/2048） | ~900 MB–1 GB | 建议 ≥8 GB | 更慢 | v8 起 |
| MobileSAM（ViT-T encoder + decoder，ONNX） | ~40–45 MB（FP32）/ 量化更小 | CPU 即可，<1 GB | 编码器 0.1–0.5 秒（GPU），解码毫秒级 | v4 起全档 |
| SAM2.1-tiny ONNX（图像推理） | ~155 MB | GPU ~2 GB；CPU 可跑 | 编码器约 0.3–1 秒（GPU） | v4 起；视频跟踪需显存与帧缓存 |

现有应用已因 RapidOCR 引入 `onnxruntime` 与打包收集配置（`build_windows.ps1` 的 `--collect-all rapidocr_onnxruntime`、`prune_dist.py` 仅删其自带 models），**新增 ONNX 推理不增加新的大依赖**；`onnxruntime` 是否启用 CUDAExecutionProvider 取决于安装包内 onnxruntime 版本（当前为 CPU 版则先 CPU 推理，GPU 作为后续可选增强）。

---

## 三、接入设计

### 3.1 引擎层（新增 `app/engines/matting.py` + `app/engines/segment.py`）

```
app/engines/matting.py
  matting_backend() -> str            # "onnx" / "none"
  matting_ready(key) -> bool          # 复用 model_manager.model_status
  remove_background(rgb, *, key="birefnet-lite", progress=None, cancel=None) -> np.ndarray(RGBA uint8)
  # 处理流程：预处理(归一化/去均值) → session.run → sigmoid/threshold → 后处理(最小连通域/形态学可选/羽化 1–2px) → 与原图合成 alpha
```

```
app/engines/segment.py
  encode_image(rgb, *, key="mobile-sam", progress=None) -> Embedding(对象: 张量np.float32 + 原图尺寸)
  decode_mask(embedding, *, points=None, labels=None, box=None) -> list[(mask np.bool, iou float)]
  # 点提示：坐标按官方 resize 规则(longest side→1024)缩放；框提示转两个角点；输出取最高 iou，
  # 多候选返回给 UI 切换（或先只返回 top1，简化 MVP）
```

要点：
- 复用现有 `Worker(QThread)`（`app/ui/worker.py` 的 `progress / succeeded / failed` 信号）与 `CancelledError` 取消语义，禁止 UI 线程构建/推理 ONNX 会话。
- 模型路径全部经 `model_manager.models_dir()` / `model_path(key)`；权重文件命名与下载注册表一致。
- 不引入 `torch` 新依赖：推理用 `onnxruntime.InferenceSession`；仅本地开发时用官方 Torch 仓库产出校验样本，不进入运行时代码。

### 3.2 模型注册与下载（`scripts/download_models.py`）

新增注册项（示例，SHA256 待下载实测后填入）：

| key | 文件名 | 大小（约） | 来源 | 许可 | feature |
|---|---|---|---|---|---|
| `birefnet-lite` | `BiRefNet_lite.onnx`（或社区 `birefnet-v1-lite.onnx` 重命名） | ~224 MB | 官方仓库/HF 导出或社区（需一致性抽查） | MIT | `matting` |
| `mobile-sam-encoder` | `mobile_sam_encoder.onnx` | ~40 MB | 官方 MobileSAM 导出 ONNX | Apache-2.0 | `segment` |
| `mobile-sam-decoder` | `mobile_sam_decoder.onnx` | 数 MB | 同上 | Apache-2.0 | `segment` |

- `ALL_MODEL_KEYS` 从 12 扩到 15；`FEATURE_MODELS` 新增 `matting`、`segment`（`recommend_model(feature, tier)` 默认推荐 `birefnet-lite` / `mobile-sam-*`）。
- 下载器 `model_files()` 支持多文件模型（decoder 与 encoder 成组下载，参考现有 SD1.5 目录模型路径）。
- 许可字段写入注册表的 `note`，弹窗中显示“MIT / Apache-2.0，权重不随安装包分发”。

### 3.3 模型目录（`app/engines/model_catalog.py`）

- 建议新增第 6 个分类 `cutout`（抠图/分割），放在 `restore` 之后：
  - `birefnet-lite`：`category="cutout"`，`min_vram_gb=0`，`family="birefnet"`，`variant="lite"`，`backend="builtin-planned"`，`distribution="catalog_only"`（真正接入后再改为 `app_managed`），`license="MIT"`，`license_tier="permissive"`。
  - `mobile-sam`：`category="cutout"`，`min_vram_gb=0`，`family="mobile-sam"`，`variant="vit-t"`，`license="Apache-2.0"`，`license_tier="permissive"`。
  - 可选：`sam2.1-tiny`（Apache-2.0，12GB 档或 v8）放在 `cutout` 或 `video` 的备注中，不急着录入目录。
- 需同步修改 `recommendations()` 的默认分类字典与 `tests/test_v090.py` 中对分类键的断言（`("image","video","upscale","restore","chat")` 增加 `"cutout"`）。

### 3.4 界面入口（不新增侧栏顶级页面）

侧栏已有 15 项，先不扩顶级导航，采用两个轻量入口：
1. **去水印 / 隐私打码页的蒙版工具条**：加「一键主体（BiRefNet）」按钮，生成主体选区替换/加入手绘选区；加「AI 点选（MobileSAM）」按钮，进入点选模式（左键加前景点、右键背景点、可选拖框），确认后写入现有选区矩形/蒙版。
2. **独立小对话框 `app/ui/matting_dialog.py`（或复用 `ocr_dialog` 风格）**：选择模型 → 预览抠图结果（棋盘格透明底）→ 导出带 alpha 的 PNG；未下载时走 `model_dialog` 授权下载。
3. 后续 v0.12 画布里作为节点「抠图」「点选分割」直接调用同一引擎函数。

### 3.5 测试与验收

- 单测（Fake session / 预烘焙小张量，不依赖真实权重）：
  - `matting.py` 预处理/后处理形状、阈值、alpha 合成与 RGBA 输出；
  - `segment.py` 点/框坐标缩放公式、mask 解码输出形状与 top1 选择；
  - 注册表一致性：`ALL_MODEL_KEYS`、`FEATURE_MODELS`、`model_files()` 与 `model_catalog` 条目对齐；`validate_catalog()` 仍通过；
  - 未下载模型时给出明确错误文案与下载引导，不在 UI 线程导入 onnxruntime。
- 真实权重走查（下载到 `J:\dev\.cache\tmp\models_*`，不入库）：
  - 样本：发丝/碎发人像、半透明纱/玻璃、宠物毛发、商品白底图、复杂纹理背景、多人合影各 1 张；
  - 对比 BiRefNet-lite 与 BiRefNet-general（可选）边缘质量、耗时、峰值内存；
  - MobileSAM：同一张图上点选 3 组（单点前景、单点+背景、框选）验证蒙版贴合度与耗时。
- 冻结包冒烟：构建后在冻结版内首次推理一次（ONNX Runtime DLL 是否随包、模型目录是否被正确解析）。

### 3.6 分阶段路线

| 阶段 | 内容 | 预计工作量 | 产出 |
|---|---|---|---|
| P0 预研 | 官方权重导出/社区 ONNX 一致性抽查、SHA256 入库、跑通一张图推理与耗时记录 | 0.5–1 天 | 校验记录 + 体积/耗时数据 |
| P1 抠图 MVP | `matting.py` + 下载注册 + 蒙版工具条「一键主体」+ 对话框导出 PNG + 单测 | 1–2 天 | v0.12 首批能力 |
| P2 交互分割 | `segment.py`（MobileSAM encoder/decoder）+ 点选/框选交互写入蒙版 + 单测 | 1–2 天 | 手动选区提效 |
| P3 视频/SAM2.1（可选） | SAM2.1-tiny 视频目标跟踪联动隐私打码/去水印跟踪 | 2–3 天 | 视需求再定 |

---

## 四、风险与对策

| 风险 | 影响 | 对策 |
|---|---|---|
| 社区 ONNX 与官方 Torch 输出不一致 | 抠图质量差、边缘破碎 | 先做一致性抽查（IoU ≥0.95 才收录），否则自行导出；固定 SHA256 与来源 URL |
| BiRefNet 大分辨率（2048）显存/耗时 | 4GB 档卡顿或 OOM | 默认 1024 输入，高分辨率走 v8 以上档位或直接复用 v4 上限；提供“快速/精细”两档 |
| SAM2 导出 ONNX 结构复杂（含 memory bank） | 视频路径成本高 | MVP 不碰视频跟踪；只用 MobileSAM 图像编码器 + 解码器，SAM2.1-tiny 仅作 P3 评估 |
| onnxruntime 为 CPU 版时推理慢 | 用户体验差 | 首版允许 CPU 运行并提示耗时；后续评估 CUDA EP 或 GPU 版 onnxruntime 体积影响（安装包已 4.6GB） |
| 抠图结果误删主体（发丝/半透明） | 用户投诉 | 结果只作选区预填，保留手动画笔/矩形/橡皮擦二次修改；导出前显示对比图 |
| 许可与再分发 | 合规风险 | 仅加载 MIT/Apache-2.0 权重；不内嵌权重；下载弹窗展示来源、许可、SHA256；不宣传为“去背景可商用” |

---

## 五、待确认事项

1. 是否同意**新增 `cutout` 分类**并在模型部署页展示（会同步改 `recommendations()` 默认字典与 `test_v090.py` 断言）。
2. BiRefNet-lite 的 ONNX 来源：优先「官方权重自行导出并入库 SHA256」，还是接受社区 ONNX（需先做一致性抽查）？
3. 首个落点是否就按「去水印/隐私打码页蒙版工具条 + 独立抠图对话框」实现，而不是新建侧栏页面？
4. P3 的 SAM2.1-tiny 视频跟踪是否现在排期，还是先只做 P1/P2 图像能力。

确认后即可进入 P0：下载权重、算 SHA256、跑通单图推理并记录耗时，再进 P1 改代码。
