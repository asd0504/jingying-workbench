# 净影工作台 · 模型许可复核（清单 B1）

- 复核日期：2026-12-31
- 范围：`app/engines/model_catalog.py` 当前 24 个目录条目的 `license` 字段，优先核对 Qwen-Image 2.1、LTX-Video、FLUX.2 Klein 4B、Z-Image-Turbo、SeedVR2、HunyuanVideo 1.5、MI-GAN。
- 原则：以官方仓库 LICENSE / 模型卡原文为准；未核实的条目保持“待核”，不写“可商用”，不内置下载、不随安装包分发。

## 一、需要立即修正的条目（与官方原文不一致）

| 目录 id | 目录现标注 | 官方口径 | 影响 | 建议 |
|---|---|---|---|---|
| `qwen-image-2.1` | Apache-2.0 | **Qwen Research License Agreement**（Qwen-Image-2.1，2026-09-20 发布）。仅限非商用（研究/评估）；商用须向 `model-business@notice.qwencloud.com` 另签商业许可；再分发须附协议副本与 Notice（"Qwen is licensed under the Qwen RESEARCH LICENSE AGREEMENT…"）；若用其输出训练/改进其他模型须标注 "Built with Qwen"。旧版 Qwen-Image（20B，2025-08）才是 Apache-2.0，2.1 是另一套许可。 | 该条目放在模型部署页，可能误导为可商用 | 许可改 `Qwen Research License`；`license_tier=research_only`；备注注明“仅非商用，商用需另签”；未核实前不支持内置下载 |
| `ltx-video-2b` | Apache-2.0 | **代码** Apache-2.0，**权重** 为 LTXV Open Weights License（0.9.x 系列，商业主体需核对门槛与用途条件）；后续 LTX-2.x 改用 LTX-2.x Community 许可，按组织年营收约 1,000 万美元划分路径。 | 代码许可被误套到权重上 | 许可改 `LTXV Open Weights License（权重）/ Apache-2.0（代码）`；`license_tier=conditional_commercial`；备注写明“权重与代码许可不同” |
| `mi-gan` | MIT | 仓库 MIT **只覆盖原始代码**；权重由蒸馏 StyleGAN2/Co-Mod-GAN 而来，受 NVIDIA StyleGAN2 类非商用条款约束（仅研究/评估），仓库 FAQ 明确不授予商用或再分发权重许可。 | 标 MIT 容易误判为权重可商用 | 许可改 `MIT（仅代码）；权重非商用（StyleGAN2/Co-Mod-GAN 条款）`；`license_tier=non_commercial_weights` |
| `mat` | MIT | 第三方元数据未检出 LICENSE 文件（RepoShelf 元数据），本轮未在仓库页面确认到明确许可文本。 | 许可依据不足 | 标 `待核（仓库未检出明确 LICENSE）`，暂不宣传许可 |

## 二、名称正确但需补充限制说明的条目

| 目录 id | 目录现标注 | 复核结论与需补充的限制 |
|---|---|---|
| `hunyuanvideo-1.5` | Tencent Hunyuan Community License | 名称正确。补充：许可地域不含欧盟、英国、韩国；被许可方月活 >1 亿须另行向腾讯申请；不得用输出改进其他模型；分发须附协议副本与 Notice 文本，并披露实际提供方。`license_tier=territory_restricted` |
| `flux2-klein-4b` | Apache-2.0 | 正确，但**仅 4B / 4B Base 为 Apache-2.0**；FLUX.2 [klein] 9B / 9B KV / 9B Base 与 FLUX.2 [dev] 均为 FLUX Non-Commercial License。目录条目名带 4B 无问题，notes 需写明“仅 4B 变体”。后续若加 9B 必须另立条目或标非商用 |
| `qwen3.8-27b` | Apache-2.0 | 正确（QwenLM 组织仓库列表标注 Apache License 2.0） |

## 三、本轮核实一致（保留原标注）

| 目录 id | 许可 | 依据 |
|---|---|---|
| `z-image-turbo` | Apache-2.0 | Tongyi-MAI/Z-Image 仓库与 Hugging Face 模型卡（Z-Image / Z-Image-Turbo 均 Apache-2.0） |
| `seedvr2-3b` | Apache-2.0 | ByteDance-Seed/SeedVR README："SeedVR and SeedVR2 are licensed under the Apache 2.0" |
| `flux2-klein-4b` | Apache-2.0（4B） | black-forest-labs/flux2 模型表；BFL 博客确认 4B 及其 Base 为 Apache-2.0 |

## 四、本轮未重新联网核实（沿用旧记录 / 待核）

| 目录 id | 目录标注 | 状态 |
|---|---|---|
| `lama` | Apache-2.0 | 待核（已接入内置管线，需与下载器里的许可说明一致） |
| `zits` | Apache-2.0 | 待核 |
| `real-esrgan-x4plus` / `real-esrgan-general-x4v3` | BSD-3-Clause | 沿用（可选下轮确认） |
| `real-cugan` | MIT | 待核 |
| `swinir` | Apache-2.0 | 待核 |
| `sd15` | CreativeML OpenRAIL-M | 沿用（内置已接入，OpenRAIL 使用限制需在页面保留） |
| `sdxl` | CreativeML OpenRAIL++-M | 沿用 |
| `wan21-1.3b` / `wan22-5b` / `wan22-14b` | Apache-2.0 | 待核（注意 Wan2.1 各子模块/VAE 的许可需逐个确认） |
| `flux1-schnell` | Apache-2.0 | 沿用 |
| `qwen3-4b` / `qwen3.5-4b` / `qwen3.5-9b` | Apache-2.0 | 待核 |
| `gemma4-12b` | Gemma Terms of Use | 沿用（Gemma 使用条款含禁止用途清单，需在 UI 提示） |
| `gpt-oss-20b` | Apache-2.0 | 沿用 |

## 五、后续动作建议（待确认后改代码）

1. `model_catalog.py`：修正上表四条（qwen-image-2.1 / ltx-video-2b / mi-gan 的许可文案，mat 标待核），并为每个条目补 `family`、`variant`、`backend`、`distribution`、`license_tier` 字段（对应清单 b2）。
2. 模型部署页 / 模型下载确认弹窗：`license_tier` 为 `research_only`、`non_commercial_weights`、`territory_restricted` 的条目标红提示，不提供一键下载。
3. 新增测试：`license` 字段非空且从受控词表取值；同一 `family+variant` 不得重复；`non_commercial` 条目不进入内置下载列表。
4. 本轮未修正的条目仅作“待核”，不标注“可商用”。

## 六、主要来源

- QwenLM/Qwen-Image-2.1 LICENSE：https://raw.githubusercontent.com/QwenLM/Qwen-Image-2.1/main/LICENSE
- QwenLM/Qwen-Image-2.1 README（License Agreement）：https://github.com/QwenLM/Qwen-Image-2.1
- black-forest-labs/flux2 模型与许可表：https://github.com/black-forest-labs/flux2
- Tongyi-MAI/Z-Image：https://github.com/Tongyi-MAI/Z-Image
- ByteDance-Seed/SeedVR：https://github.com/ByteDance-Seed/SeedVR
- Tencent-Hunyuan/HunyuanVideo-1.5 LICENSE：https://raw.githubusercontent.com/Tencent-Hunyuan/HunyuanVideo-1.5/main/LICENSE
- Picsart-AI-Research/MI-GAN：https://github.com/Picsart-AI-Research/MI-GAN
