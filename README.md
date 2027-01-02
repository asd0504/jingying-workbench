# 净影 · 桌面工作台

本地优先的 Windows 桌面软件（Python 3.12 + PySide6 + PyTorch CUDA + FFmpeg），用于处理自己拥有版权或已获授权的图片 / 视频 / 文稿素材。

> 当前阶段：**v0.20.0 · 十六模块在线+离线工作台（v0.20.0 新增手机网页版语言助手：工作台内置局域网 HTTP 服务与豆包风格移动端页面，手机浏览器扫码/输入地址和访问口令即可复用本地 Ollama / 在线 API、会话记录、长期记忆与内容审查设置，支持流式输出、停止生成、模型选择、会话管理、Markdown 与桌面端实时同步；v0.19.1 修复展开侧栏「工具」后导航按钮被压缩重叠：侧栏内容改为可纵向滚动、导航按钮最小高度 30px；v0.19.0 豆包式对话首页、侧栏「＋ 新对话」与「工具」折叠区、会话模型自动命名、本地文件附件读取（文本/代码/.docx/.xlsx）、设置页滚动排版修复、模型下拉箭头修复、本地 Ollama 300 秒超时、在线 API 配置统一与 /v1 自动补全；v0.18.0 对话助手增强：流式输出 / 停止生成 / 消息级操作（复制、编辑重发、重新生成、删除）/ 增量渲染 / 温度·最大回复长度·系统提示词 / 可选对话内容审查；v0.17.0 对话助手参考豆包改版：消息气泡 / Markdown / 复制按钮 / 空状态快捷卡片 / 圆角输入区 / Enter 发送 + Shift+Enter 换行；工具台侧栏可收起，默认展开、收起后左上角 ☰ 展开并持久化；v0.16.0 全局与各页快捷键：可自定义按键 / 冲突检测 / F1 一览 / 总开关，v0.17.0 新增 Ctrl+B 切换侧栏）**（v0.15.0 对话长剧情记忆：会话持久化 / 剧情滚动摘要 / 长期记忆库 / 记忆管理；v0.12.0 新增创意画布；v0.11.3 按官方 LICENSE 修正模型目录许可标注并新增许可分层字段；v0.11.2 修复 AI 换装等页面首次切换时同步加载 GPU 依赖造成的界面卡顿，并增加冻结版诊断日志；v0.11.1 新增 CodeFormer 授权人脸增强实验入口；延续 v0.10.0 的前后对比、长视频断点续跑、文稿差异高亮、AI 超分 Real-ESRGAN）（去水印 / 快速高清 / 格式转换 / 分离音视频 / AI 换装 / 文稿净化 / 批量处理 / 小组联动 / 视频生成 / 文生图 / **对话助手** / **模型部署** / 设置与模型 / API 与 MCP / **隐私打码**），含六套主题、最近文件、全局拖放分派、单实例唤起、NVIDIA **4–24GB 六档显存自适应**（4/6/8/12/16/24GB，覆盖 RTX 3050 Laptop / 4050 Laptop / 5060 桌面端与笔记本 / 3060 12G / 4080 16G / 4090 24G）、统一模型选择与按需下载（不随安装包分发、不自动下载、下载前安全审查与许可证确认）、模型安全审查（来源白名单 / SHA256 / safetensors 头与 pickle 静态扫描）、模型本体内容审查（SD1.5 safety_checker + 提示词规则）、双模式视频生成与文生图（文生图可选外部 stable-diffusion.cpp 后端）、本地 Ollama + 在线 API 双模式对话助手、外部后端部署助手、GitHub Device Flow 登录与 Releases 更新源、通用应用内更新（HTTPS/本地/GitHub 清单 + 文件级增量 + 回滚）、分组侧栏重排版与页面懒加载、旧更新/缓存清理与构建产物裁剪。架构见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)，工作记忆见 [PROJECT.md](PROJECT.md)，在线+离线方案见 [docs/ONLINE_OFFLINE_PLAN.md](docs/ONLINE_OFFLINE_PLAN.md)，MCP 接入见 [docs/MCP_PLUGIN.md](docs/MCP_PLUGIN.md)，打包与更新见 [docs/PACKAGING.md](docs/PACKAGING.md)。

**v0.12.0 新增 · 创意画布（第 16 个侧栏页面，位于「创作」组）**：QGraphicsView/QGraphicsScene 原生节点画布（pp/ui/graph/ + pp/canvas/）。支持无限平移缩放、框选、端口拖线预览与非法连接回弹提示（重复/自环/类型不符/成环）；首批 7 类节点 image_input / text_note / mask_edit / inpaint_lama / upscale / outfit / export；单链执行器逐节点调用 LaMa 去水印、Real-ESRGAN 超分、AI 换装（沿用仅 AI 生成图限制）并导出 PNG/JPG；内容寻址缓存（sha256 前 16 位，LRU 上限默认 2048 MB 可调、可清理）；QUndoStack 撤销/重做（移动与参数连续修改合并、栈上限 200）；双击蒙版编辑节点复用现有 ImageCanvas；属性面板按节点类型生成参数表单与缩略图；工程保存为 .jycanvas（outputs/canvas/<工程名>/，含 assets/cache/exports），2 秒防抖自动保存与 5 份备份；入口「创意画布」。
**v0.13.0 新增 · 创意画布 M9**：同一输出端口可扇出到多条分支并行跑不同参数，拓扑执行器按依赖顺序逐节点运行；工具栏新增「分支对比」（并排展示各分支终点输出图）与「批量运行…」（多选图片依次替换「输入图」节点后重跑整图，结果按 `exports/batch/NN_名称/` 分目录保存，单样本失败不阻断后续）；新增三类生成节点：`face_restore` 人脸增强（CodeFormer，需已下载权重）、`text2img` 文生图（本地 SD1.5）、`video_gen` 文生视频（本地 Wan 2.1，直出 `exports/video/`）；缓存键纳入输入图哈希与蒙版哈希，切换输入图或重涂蒙版后下游自动重算；`execution_plan` 取代单链校验（`primary_chain` 保留为兼容别名）。
**v0.14.0 新增 · 模型部署 2.0（保守版）**：Ollama 状态细分为「未安装 / 已安装未运行 / 运行中（暂无模型） / 就绪」四类，每张外部后端卡片显示状态徽章、路径、已装模型与检测时间；新增「部署就绪清单」（检测显卡 → 安装 Ollama → 启动服务 → 拉取对话模型）与「复制诊断摘要」；「Ollama 本地模型」卡片按当前显存档位列出推荐模型及已装标记，可点击「启动服务」调用本机 `ollama serve`（已安装未运行时），选择模型后经体积确认再调用 Ollama `/api/pull` 流式拉取，提供进度条与「取消」，也可复制安装/拉取命令或打开官方下载页。对话助手改为非阻塞错误提示条（「去模型部署处理」「改用在线 API」「重试」），本地模式下自动用已安装模型填充模型下拉框，并在未安装 / 未启动 / 无模型 / 所选模型未安装时于发送前给出清晰指引，不再弹出阻塞报错框。安装包仍不捆绑 Ollama 或任何模型，不会静默下载，包体积基本不变（仅增加约数十 KB 代码）。
**v0.15.0 新增 · 对话长剧情记忆**：对话助手支持多会话本地持久化（新建、切换、重命名、删除、导出 Markdown，重启后自动恢复上次会话与完整原文）；长对话超过保留轮数（默认 10 轮，可调）后自动把较早内容滚动压缩为结构化剧情摘要（人物 / 关系 / 时间线 / 当前场景 / 伏笔），原文仍完整保存在本机；新增长期记忆库（偏好 / 人物 / 世界观 / 关系 / 剧情 / 事实），支持启用开关、手动「记住此设定」、从对话自动/手动提取候选记忆并默认先确认再写入、记忆管理对话框（勾选启停、新增、删除、清空）；每次请求按预算拼装「长期记忆 + 当前会话剧情摘要 + 最近若干轮原文 + 当前输入」，关闭「启用长期记忆」后不注入记忆与摘要；对话内存放于应用数据目录 `chat/`（可用 `JINGYING_CHAT_DIR` 覆盖），仅本机保存、不上传。
**v0.16.0 新增 · 快捷键与自定义按键**：新增 42 条默认快捷键（全局：F1 快捷键一览、Ctrl+, 设置与模型、Ctrl+Tab / Ctrl+Shift+Tab 切页、Ctrl+O 智能打开、Alt+1…9 跳转侧栏第 1–9 页；去水印：Ctrl+Enter 预览、Ctrl+S 导出、Ctrl+Z 撤销选区、Ctrl+Shift+X 清空选区、R/B/E 切换矩形/画笔/橡皮擦、Ctrl+Shift+C 前后对比；各工具页 Ctrl+O 打开与 Ctrl+Enter 开始/生成/发送/运行，文稿净化与批量处理另有 Ctrl+S；对话助手 Ctrl+N 新建、Ctrl+Shift+E 导出；创意画布新增 Ctrl+N 打开 Ctrl+S 保存 Ctrl+Enter 运行 Ctrl+Z 撤销 Ctrl+Y 重做 Ctrl+0 适应视图，原硬编码快捷键统一由管理器分发）。按「作用域重叠才冲突」（同页或与全局互斥，不同页面可复用 Ctrl+Enter / Ctrl+S 等）检测重复键位；F1 打开快捷键一览，可双击行或点「修改按键…」在按键捕获对话框中自定义，冲突时拒绝保存并提示占用动作；支持单项恢复默认、全部恢复默认（二次确认）、单项清除与设置页「启用快捷键」总开关（持久化到 QSettings，测试可用 `JINGYING_SHORTCUT_SETTINGS` 隔离）。按钮 tooltip 自动追加快捷键并随改键刷新；输入框聚焦时单键 R/B/E 不抢字，系统文本编辑键（Ctrl+Z/Y/X/C/V/A、方向键、Home/End 等）让位给输入框，但 Ctrl+Enter、F1、Ctrl+O、Alt+数字等带修饰键或功能键仍生效；对话助手输入框占位文案动态显示当前发送键。设置与模型页新增「快捷键」卡片（总开关、管理按键…、当前发送键提示）。仅在主窗口内生效（WindowShortcut），所有键位与开关只保存在本机设置中。
**v0.16.1 修复 · 对话滚动位置**：对话助手每次发送/收到回复会用 `setPlainText` 重绘全部消息，而 `setPlainText` 会把光标和滚动条重置到开头，导致长对话每次都要手动往下拉。现在渲染后统一把光标移到末尾并将滚动条滚到底部，并在布局完成后通过 `QTimer.singleShot(0, ...)` 再次校正；发送时插入“正在思考…”占位、切换到对话页时也会定位到最新消息。新增回归测试 `test_chat_page_render_scrolls_to_bottom`。
**v0.17.0 改版 · 豆包风格对话界面 + 可收起侧栏**：对话助手改为消息气泡式聊天——顶部精简为「会话切换 / 新建对话 / 当前模型胶囊 / 长期记忆开关 / 设置·记忆折叠入口」，本地/在线、模型下拉、Base URL、会话操作与记忆管理收进右上角可折叠面板；用户消息右对齐强调色圆角气泡，助手消息左对齐带头像与名称，支持 Markdown 渲染（标题 / 列表 / 加粗 / 引用 / 代码块，保留普通单换行）并在每条助手消息下提供「复制」按钮（复制 Markdown 原文）；无消息时显示居中欢迎语与 `QUICK_PROMPTS` 四项快捷指令卡片；底部为圆角多行输入区，**Enter 发送、Shift+Enter 换行**，原可改键的 Ctrl+Enter 发送快捷键继续保留；等待回复显示「正在思考…」占位气泡，回复完成自动滚到最新消息；六套主题均适配气泡/输入区/按钮并在切换主题时刷新已渲染消息配色。工具台左侧侧栏顶部新增 `«` 收起按钮：收起后侧栏完全隐藏、主内容撑满，左上角悬浮 `☰` 按钮可重新展开；收起状态写入本机 QSettings 重启保持；新增全局快捷键 `Ctrl+B` 切换侧栏（默认共 43 条快捷键，仍可自定义），侧栏隐藏时 `Alt+1…9` / `Ctrl+Tab` 切页照常生效。
**v0.20.0 新增 · 手机网页版语言助手（局域网访问）**：对话助手顶部新增「手机访问」按钮，工作台内置标准库 `ThreadingHTTPServer` 局域网服务（默认端口 8765，不新增第三方依赖），手机与电脑连接同一 Wi-Fi / 电脑热点后，用手机浏览器打开面板显示的 `http://电脑局域网IP:8765` 并输入 8 位访问口令即可使用：页面为豆包风格暗色移动端单页（无外部 CDN），支持模型切换（本地 Ollama / 在线 API）、会话列表与新建/重命名/删除/清空、消息气泡、Markdown 渲染、SSE 流式输出、停止生成（保留已生成部分）、复制回复与移动端输入法适配；与桌面端共用 `chat_memory` 会话、长期记忆、生成参数和内容审查开关，手机端改动实时同步到桌面侧栏/对话页，首轮回复后同样由模型后台生成会话标题并自动滚动摘要；在线 API Key 仅保存在电脑端、绝不下发手机；手机端同时只允许 1 个对话请求生成，避免 6GB 显存被并发撑爆；服务由主窗口常驻管理，关闭工作台自动停止，访问口令可复制/重新生成，端口占用、防火墙与校园网 AP 隔离在面板中有提示。

**v0.19.1 修补 · 侧栏工具展开不再挤压**：侧栏保留顶部品牌区固定，将「＋ 新对话 / 最近会话 / 工具折叠区 / 最近文件 / 界面主题 / 设备信息」放入纵向滚动区 `sidebarScroll`，展开全部 16 个工具时按钮保持 30px 最小高度并可滚动查看，不再被压缩重叠；同步补充回归测试。

**v0.19.0 升级 · 豆包式对话首页、本地文件附件与会话体验修复**：启动默认进入「对话助手」首页（欢迎语 + 快捷卡片 + 圆角输入框；若上次会话已有消息则新开空白对话，旧会话保留下拉可切回）；侧栏顶部新增「＋ 新对话」与「最近会话」列表（最多 6 条，点击切回对应会话），16 个原有工具收进可展开/收起的「工具 ▸/▾」折叠区，保留 Ctrl+B 完全收起侧栏与左上角 ☰ 展开；会话不再截取首条用户消息命名，首轮回复后由当前模型后台生成 6–12 字标题，失败回退「对话 MM-DD HH:MM」，手动重命名后锁定不覆盖；输入区新增「＋ 附件」，支持 txt/md/csv/json/日志/常见代码、`.docx`（python-docx）与 `.xlsx`（纯标准库 XML 解析）作为只读上下文随下一条消息发送，单文件 ≤12k 字、总计 ≤24k 字符并提示截断，在线模式发送前确认会发给服务商；模型下拉框恢复原生向下箭头；设置页改为整页纵向滚动、自适应宽度（窄窗口不裁切/不重叠），AI 换装页模型说明标签不再被压缩；本地 Ollama 对话超时由 120 秒提高到 300 秒并在生成中提示首次加载可能较慢；在线对话与「API 与 MCP」统一读写同一份 `api_config.json`，Base URL 只有主机根地址时自动补 `/v1`（修复 `https://api.lk888.ai/chat/completions` 404），状态栏显示实际请求地址。

**v0.18.0 增强 · 对话助手流式输出、消息级操作与生成参数**：对话改为 SSE 流式输出（OpenAI 兼容 `/chat/completions` `stream=true`，逐块回调增量；非流式 JSON 服务自动回退整段解析），生成中可点击状态栏「取消」停止并保留已生成的部分回复（尚无内容则移除占位气泡）；消息级操作栏——用户消息支持复制/编辑/删除，助手消息支持复制/重新生成/删除；「编辑」把消息填回输入框，发送后替换该消息及之后内容，「重新生成」会丢弃当前回复及之后消息（有后续消息时二次确认），「删除」单条消息后重绘并更新会话与摘要游标；发送/流式更新改为增量追加气泡（现有历史气泡不重建），分块以约 33ms 节流刷新最后一条助手气泡，完成后再写入历史与本地会话；右上角「设置/记忆」面板新增生成参数：温度（0–2，默认 0.3）、最大回复 token（128–32768，默认 2048，避免长回复被截断）与自定义系统提示词（留空回退默认提示词），以及「启用对话内容审查（输入/输出关键词过滤）」开关（默认开启，个人离线可关闭；开启后发送前复用 `content_safety.review_prompt` 检查输入、保存前检查助手回复，输出命中时以安全占位替换且不把原始内容写入会话）；参数与开关持久化到 QSettings（`chat/temperature`、`chat/max_tokens`、`chat/system_prompt`、`chat/review_enabled`）。

## 已实现功能（左侧导航）

| 模块 | 能做什么 | 核心引擎 |
| --- | --- | --- |
| **去水印** | 图片矩形/画笔/橡皮擦 + 视频固定选区；LaMa 局部补全，光流时序平滑；保留原音轨；进度/取消；**OCR 自动选区（v0.11.0）** 视频多帧抽样聚类、按「靠边/短文本/小字号」打分并弹窗勾选；**移动水印跟踪（v0.11.0）** 以首帧选区为模板逐帧跟随修复（为保证轨迹连续不做分片断点续跑） | `app/engines/lama.py`、`ocr.py`、`tracker.py`、`video_pipeline.py` |
| **快速高清 / 人脸增强** | 三种模式：**快速高清**按短边或倍率 Lanczos 重采样；**AI 超分（v0.10.0）** 使用 Real-ESRGAN x4plus/x4v3，图片与视频均可；**授权人脸增强（v0.11.1 实验）** 使用 CodeFormer + YuNet 五点对齐处理已授权图片，可调保真度并做羽化贴回，输出标注为 AI 增强结果；CodeFormer 为非商用模型，不支持视频和批量，也不是马赛克还原 | `quick_hd.py`、`superres.py`、`face_restore.py`、`vendor/codeformer_arch.py` |
| **格式转换** | 图片 PNG/JPG/WebP/AVIF/TIFF/BMP；音频 MP3/M4A/WAV/FLAC/OGG/Opus/WMA；视频 **MP4/MOV/MKV/M4V/WebM/AVI/FLV/WMV/MPG/TS/GIF** 与提取音频；**文稿 DOCX/TXT/MD/HTML/RTF 互转**（旧版 `.doc` 除外）；音视频可快速无损换容器，不兼容自动重编码 | `app/engines/convert.py`、`doc_convert.py` |
| **分离音视频** | 导出无声 MP4（优先 `-c:v copy`），导出音频（保持原编码或转 MP3/M4A/WAV/FLAC/Opus），多音轨选择；不覆盖已有文件 | `app/engines/av_split.py` |
| **AI 换装** | **仅限 AI 生成图**（须勾选确认；自动检测 SD/ComfyUI/Midjourney/即梦等元数据线索）；画笔/矩形蒙版 + 服装描述，本地换装重绘衣物，蒙版外保持原图；默认 SD1.5 Inpainting，可在设置页切换 RealisticVision 写实包或 SDXL 高质包（实验性，≥8GB），可选 LCM-LoRA 加速；按显卡档位自动选择 512/640/768px 与步数，OOM 自动降分辨率 | `app/engines/outfit.py`、`app/runtime/gpu_profile.py` |
| **文稿净化** | 一个模块合并输出：①格式修正（中文标点/空格/不可见字符/标准 DOCX 排版）②去 AI 格式与水印（Markdown 标记、Emoji、AI 声明/标签、页眉页脚水印/图片）；支持 `.docx/.txt/.md` 输入，输出 `.docx/.txt` | `app/engines/doc_clean.py` |
| **批量处理** | 多文件 / 递归文件夹队列；工作流：快速高清、格式转换、文稿净化、分离音视频、**AI 超分（v0.10.0）**、**隐私打码（v0.11.0）**，以及固定串联预设「图片高清 1080p → WebP」「文稿净化 → HTML」；支持暂停（当前文件完成后）/取消/失败项重试、逐条状态与错误原因、统一输出目录与一键打开；`.jingying.json` 工程保存文件清单/工作流/参数/输出目录 | `app/engines/batch.py`、`batch_page.py` |
| **小组联动** | 发起局域网小组：显示局域网地址 + 6 位房间码；同一 Wi‑Fi 的手机/电脑用浏览器加入、选分工、拖拽上传素材（支持批量处理全部格式，默认单文件上限 2 GB）；发起端查看成员并调整其分工，把上传文件分配给成员并指定功能（去水印/快速高清/格式转换/文稿净化/文稿→HTML/分离音视频/高清→WebP/AI 换装/质检整理/**AI 超分/隐私打码（自动或人工确认）**）；自动任务一键处理并把结果回传给成员下载，人工任务可在对应功能页打开或手动标记完成；会话持久化到 `outputs/group_session/` | `app/engines/group.py`、`group_page.py` |
| **隐私打码（v0.11.0）** | 图片/视频自动人脸（OpenCV YuNet，约 227 KB）与 OCR 敏感文字（手机号/身份证号/银行卡号/邮箱/车牌号）检测，可叠加手动区域 `x,y,w,h`；马赛克 / 高斯模糊 / 纯色遮挡三种样式；图片保留 alpha、视频保留原音轨；支持前后对比与打开输出位置；模型不随包分发，点功能时按需下载 | `app/engines/privacy.py`、`ocr.py`、`pages/privacy_page.py` |
| **设置与模型** | 查看运行环境（版本/GPU 档位/FFmpeg/模型目录）；显卡档位自动/手动覆盖（**4GB/6GB/8GB/12GB/16GB/24GB+ 六档**，兼容旧 low/mid/high）；AI 换装模型切换；**12 个模型包**（含 Real-ESRGAN x4plus / x4v3、YuNet 人脸关键点、RapidOCR 中文 OCR、CodeFormer 非商用人脸增强）按需下载/SHA256 校验（LaMa、SD1.5 Inpaint/SD1.5 Base、LCM-LoRA、RealisticVision、SDXL、Wan 2.1，**全部不自动下载**）；模型目录可迁移；临时目录设置；诊断导出（含显存档位/外部后端/存储占用）；**GitHub 接入**（Device Flow 登录、Releases 检查、设为更新源）；**存储与缓存清理**；**应用内更新**（HTTPS / 本地 / `github:owner/repo` `latest.json`，增量下载、退出后替换、失败回滚，可选每 24h 自动检查） | `app/engines/model_manager.py`、`app/runtime/gpu_profile.py`、`app/runtime/updater.py`、`app/engines/github_integration.py`、`app/runtime/housekeeping.py`、`settings_page.py` |
| **API 与 MCP** | 配置 OpenAI 兼容 Base URL / 模型 / API Key（Key 存 Windows 凭据管理器），测试连接与对话；配置**视频生成服务**（默认火山方舟 Seedance，可灵/即梦/自定义预留）与**文生图服务**（默认火山方舟 Seedream，OpenAI 兼容；可灵/即梦预留）各自的 Provider / Base URL / 模型 ID / Key；把工作台离线能力作为 **MCP 插件**（`python -m app.mcp_server`，8 个工具）提供给外部 AI 客户端 | `app/engines/api_settings.py`、`app/mcp_server.py` |
| **视频生成（v0.8.0）** | 豆包 Seedance 风格排版：左侧提示词/负向提示词/参数，右侧预览与任务历史；**离线本地** Wan 2.1 T2V-1.3B（480p · 5 秒 · 16fps · 无声，6GB 显存逐层 offload）；**在线云端**火山方舟 Seedance 任务式 API（创建→轮询→下载到本地）；首次在线生成费用确认；进度阶段/取消/重试/播放/打开位置；模型按需下载；生成后释放显存 | `app/engines/video_gen.py`、`video_page.py` |
| **文生图（v0.8.0 / v0.9.0）** | 双模式：**离线本地** SD1.5 基础模型（标准 4 通道 UNet，FP16 约 2.1 GB）+ 可选 LCM-LoRA 4–8 步加速，亦可勾选**外部 stable-diffusion.cpp 后端**（自选 GGUF/ckpt 模型，适配更低显存/CPU）；**在线云端**火山方舟 Seedream / OpenAI 兼容 `/images/generations`；比例/张数 1–4/步数/CFG/种子；结果画廊预览与历史；首次在线生成费用确认；输出 `outputs/text2img/` | `app/engines/text2img.py`、`sd_cpp.py`、`text2img_page.py` |
| **统一模型选择与下载（v0.8.0）** | 点击去水印 / 视频生成 / 文生图 / LCM 加速包且模型未就绪时弹出统一窗口：名称、用途、体积、许可、显存档位、磁盘剩余与预计下载量，空间不足禁止下载；用户点「下载并使用」才下载并校验（`.part` 续传、可取消）；已有可用模型直接选用；每模块记住选择，设置页统一管理 12 个模型包 | `app/ui/model_dialog.py`、`app/engines/model_manager.py` |
| **对话助手（v0.9.0 / v0.17.0 / v0.20.0）** | 本地 Ollama（无需 Key，默认 `http://127.0.0.1:11434/v1`）与在线 OpenAI 兼容 API 双模式；模型列表刷新、空状态快捷指令卡片（推荐模型/解释功能/整理工作流/写提示词）、多会话管理与长对话记忆；**v0.17.0 豆包风格气泡界面**：顶部精简栏 + 右上角「设置/记忆」折叠面板、消息气泡、助手 Markdown 渲染、复制原文按钮、底部圆角输入区（Enter 发送 / Shift+Enter 换行 / Ctrl+Enter 可改键保留）、正在思考占位气泡与自动滚动到最新消息；**v0.18.0 增强**：SSE 流式输出与停止生成（保留部分回复）、消息级操作（复制/编辑重发/重新生成/删除）、增量气泡渲染（不重建历史）、生成参数（温度/最大回复长度/系统提示词）、可选对话内容审查（输入+输出关键词过滤，默认开启可关闭）；在线模式复用「API 与 MCP」页 Key，密钥不落盘；**v0.20.0 手机网页版**：局域网内置手机网页助手（访问口令、模型选择、会话管理、流式输出/停止、Markdown、与桌面端实时同步，在线 Key 不下发手机） | `app/engines/chat.py`、`mobile_server.py`、`mobile_web.py`、`chat_page.py` |
| **模型部署（v0.9.0）** | NVIDIA 4–24GB 六档显存矩阵与按档位推荐模型；检测 Ollama / stable-diffusion.cpp / ComfyUI 并配置路径；展示内置/外部/目录模型与部署步骤；**全部模型和外部运行时都不会自动下载** | `app/engines/model_catalog.py`、`deploy.py`、`sd_cpp.py`、`deploy_page.py` |
| **重排版与性能（v0.9.0）** | 侧栏按「处理工具 / 创作 / 效率 / 系统」分组，v0.9.0 起 14 页、v0.11.0 起 15 页（末尾新增隐私打码）；除去水印外页面首次进入时才实例化（懒加载），主窗口启动不导入 torch/diffusers/transformers；设备摘要优先走 nvidia-smi；设置页新增 GitHub 登录/Release 检查/设为更新源、存储占用统计与旧更新/缓存清理；构建脚本排除无用模块并裁剪 `__pycache__`、`.pdb/.lib`、重复 `.py`、torch 头文件/CMake/测试目录、`PySide6/translations`、`scipy`（本版实测释放 199.3 MB，发行目录 4.60 GB，安装包 1.86 GB） | `main_window.py`、`device.py`、`github_integration.py`、`housekeeping.py`、`scripts/prune_dist.py` |

**v0.10.0 新增**：去水印、快速高清、格式转换页的「前后对比…」（分屏 / 并排 / 按住看原图 / 缩放拖动）；去水印与 AI 超分长视频 30 秒分片断点续跑（`.jingying-chunks` 检查点，取消/中断保留已完成分片）；文稿净化「差异高亮」标签页与 HTML 差异报告导出；快速高清页「快速高清 / AI 超分」双模式（Real-ESRGAN x4plus / x4v3 按需下载），AI 超分接入批量处理与小组联动（工作流 `ai_superres`）。

**v0.11.0 新增**：去水印页「OCR 自动选区」（RapidOCR PP-OCRv4，按需下载约 16.2 MB，多帧聚类 + 边角/短文本/小字号启发式打分 + 候选勾选对话框）与「移动水印跟踪」开关（首帧选区模板逐帧跟随、速度外推与丢失保护，移动模式下不做分片断点续跑）；新增「隐私打码」页（YuNet 自动人脸 + OCR 敏感文字 + 手动区域，马赛克/高斯模糊/纯色遮挡，图片与视频保留原音轨，支持前后对比）；批量处理新增 `privacy_mask` 自动工作流、小组联动新增自动/人工隐私打码分工；模型注册表新增 `yunet-face` 与 `rapidocr-v4`，仍按需下载不随包分发。CodeFormer/GFPGAN 去码/人脸修复在 v0.11.0 发布时未纳入；v0.11.1 已按用户确认选择 CodeFormer 非商用路线补入图片版授权人脸增强。

**v0.11.1 增量**：快速高清页新增「授权人脸增强（CodeFormer，实验）」模式；使用 YuNet 五点关键点做 FFHQ 512 对齐、CodeFormer 推理和羽化贴回，支持保真度参数、素材授权勾选、前后对比与输出提示；新增 `codeformer-v010` 模型注册（约 359 MB，NTU S-Lab License 1.0 非商用，不随安装包分发）和 `app/engines/vendor/codeformer_arch.py` 无 BasicSR 推理结构。真实权重下载、单图 E2E、8 组复杂样本走查、冻结构建、静默安装和 GitHub Release 均已完成；当前不支持视频、批量、GFPGAN 和官方人脸解析背景融合，也不能还原被马赛克/涂抹销毁的信息。

**v0.11.2 修复**：显卡档位探测改为优先使用 `nvidia-smi` 并缓存，AI 换装等页面构造不再为读取显存而同步 `import torch`；首次切页显示等待光标并增加导航重入保护，避免连续点击造成排队跳转。冻结版日志、faulthandler 和未捕获异常写入 `%LOCALAPPDATA%\JingYing\logs`。新增 3 个回归测试，全量 **172 passed, 8 skipped**。

**v0.11.3 修正（源码，未构建）**：按官方 LICENSE 复核模型目录——`qwen-image-2.1` 改为 Qwen Research License（仅非商用，商用需另签，旧版 20B Qwen-Image 才是 Apache-2.0）；`ltx-video-2b` 标注 LTXV Open Weights License（权重）/ Apache-2.0（代码）；`mi-gan` 注明 MIT 仅覆盖原始代码、权重非商用；`mat` 标为许可待核；`hunyuanvideo-1.5` 补充地域（不含欧盟/英国/韩国）与再分发限制；`flux2-klein-4b` 注明仅 4B / 4B Base 为 Apache-2.0。目录新增 `family`、`variant`、`distribution`、`license_tier` 字段与 `validate_catalog()` 校验；模型部署页对「有条件许可 / 非商用 / 许可待核」标 ⚠ 并汇总许可提示。新增 `tests/test_v0113_model_catalog_license.py` 5 例。

**界面与效率（v0.5.0）**：六套主题（极简白/奶油杏/雾霭蓝/森屿绿/暮霞紫/静夜黑）并补齐表格/菜单样式；左侧「最近文件」菜单（最多 8 条，QSettings 记忆）；单个图片/视频/音频/文稿/GIF 拖入自动分派到对应页面，多个文件或文件夹拖入直接进入批量队列；各任务页完成后可「打开输出位置」；重复双击快捷方式只保留一个实例并唤起已有窗口。GIF 动图统一按视频处理（格式转换/快速高清/批量不再当静态图）。

**小组联动（v0.6.0）**：联动服务使用 Python 标准库 HTTP 服务，不依赖外网或云服务；默认目录 `outputs/group_session/`（`session.json`、`uploads/`、`outputs/`），可在页面更换保存目录；成员页面无需安装软件，手机浏览器也可上传并查看分工任务/下载结果。首次启动如弹出 Windows 防火墙提示，请允许 Python 访问专用网络，其他设备才能访问。

**界面主题（左下角切换，自动记忆）**：极简白（清爽蓝白，默认）、奶油杏（暖纸感 + 焦糖棕）、雾霭蓝（低饱和雾灰蓝）、森屿绿（鼠尾草 + 松石绿）、暮霞紫（丁香紫柔雾感）、静夜黑（深空蓝黑暗色模式）。

非破坏式编辑：原文件只读，导出默认另存；同名文件自动追加 `_1`、`_2`，不会覆盖。

## 启动

```powershell
# 方式一：双击项目根目录的 启动净影.bat
# 方式二：命令行
cd J:\dev\watermark-mosaic-studio
.venv\Scripts\python.exe -m app.main
```

模型文件（**不随安装包分发、启动不自动下载**；由你在弹窗或设置页按需下载并校验）：

- `models/lama.pt`：去水印 LaMa（≈196.6 MiB）
- `models/sd15-inpaint/`：离线 AI 换装 SD1.5 Inpainting（13 个文件，≈2.0 GiB）
- `models/sd15-base/`：离线文生图 SD1.5 基础模型（15 个文件，含 safety_checker，≈2.7 GiB）
- `models/lcm-lora-sdv1-5/`：LCM-LoRA 加速包（可选，≈128 MiB）
- `models/real-esrgan-x4plus.pth`：Real-ESRGAN x4plus AI 超分（≈64 MiB，BSD-3-Clause）
- `models/realesr-general-x4v3.pth`：Real-ESRGAN x4v3 轻量 AI 超分（≈4.7 MiB，BSD-3-Clause）
- `models/wan21-t2v-1.3b/`：离线 Wan 2.1 T2V-1.3B Diffusers fp32 分片（19 个文件，≈26.9 GiB，含 T5 编码器）
- `models/face_detection_yunet_2023mar.onnx`：OpenCV YuNet 人脸检测与五点关键点（约 227 KB，Apache-2.0，用于隐私打码和人脸对齐）
- `models/rapidocr-v4/`：RapidOCR PP-OCRv4 中英文 OCR（3 个 ONNX，约 16.2 MiB，Apache-2.0，用于 OCR 自动选区与敏感文字识别）
- `models/codeformer.pth`：CodeFormer v0.1.0 生成式人脸增强（约 359 MiB，NTU S-Lab License 1.0，**仅限非商用/已授权素材**）

```powershell
.venv\Scripts\python.exe scripts\download_models.py --list
.venv\Scripts\python.exe scripts\download_models.py --name lama
.venv\Scripts\python.exe scripts\download_models.py --name sd15-inpaint
.venv\Scripts\python.exe scripts\download_models.py --name lcm-lora-sdv1-5            # 可选：4–8 步加速
.venv\Scripts\python.exe scripts\download_models.py --name realisticvision-inpaint    # 可选：写实向换装
.venv\Scripts\python.exe scripts\download_models.py --name sdxl-inpaint              # 可选：≥8GB 显存实验性
.venv\Scripts\python.exe scripts\download_models.py --name sd15-base                 # 离线文生图
.venv\Scripts\python.exe scripts\download_models.py --name wan21-t2v-1.3b            # 离线文生视频（约 26.9 GiB）
.venv\Scripts\python.exe scripts\download_models.py --name yunet-face                 # 隐私打码 / 人脸关键点（约 227 KB）
.venv\Scripts\python.exe scripts\download_models.py --name rapidocr-v4                 # OCR 自动选区 / 敏感文字（约 16.2 MB）
.venv\Scripts\python.exe scripts\download_models.py --name codeformer-v010             # 授权人脸增强（约 359 MB，非商用）
# 仅校验
.venv\Scripts\python.exe scripts\download_models.py --name sd15-inpaint --check
```

显卡档位覆盖（默认按实际显存自动分档，也可在设置页选择）：`JINGYING_GPU_PROFILE=auto|v4|v6|v8|v12|v16|v24`（兼容旧 `low|mid|high`）。冻结版模型默认存于 `%LOCALAPPDATA%\JingYing\models`（可在设置页修改，建议放到空间充足的磁盘）。

## 命令行示例

```powershell
# 去水印
.venv\Scripts\python.exe -m app.cli image input.jpg output.png --rect 700,430,240,80
.venv\Scripts\python.exe -m app.cli video input.mp4 output.mp4 --rect 326,196,140,56 --crf 18
.venv\Scripts\python.exe -m app.cli info input.mp4

# 格式转换（目标格式由输出扩展名决定；视频新增 flv/wmv/mpg/ts/m4v，文稿支持 docx/txt/md/html/rtf）
.venv\Scripts\python.exe -m app.cli convert input.jpg output.webp
.venv\Scripts\python.exe -m app.cli convert input.mp4 output.mkv --no-fast   # 强制重编码
.venv\Scripts\python.exe -m app.cli convert input.mp4 output.flv
.venv\Scripts\python.exe -m app.cli convert draft.md report.html
.venv\Scripts\python.exe -m app.cli convert draft.docx report.rtf

# 在线 API 与 MCP
.venv\Scripts\python.exe -m app.cli api save --base-url https://example.com/v1 --model demo --key sk-xxx
.venv\Scripts\python.exe -m app.cli api test
.venv\Scripts\python.exe -m app.cli api chat "用一句话介绍净影"
.venv\Scripts\python.exe -m app.cli api mcp-config

# 快速高清：短边 1080（720×1280 → 1080×1920）或自定义倍率
.venv\Scripts\python.exe -m app.cli hd input.mp4 output.mp4 --short-side 1080
.venv\Scripts\python.exe -m app.cli hd input.png output.png --scale 2.0

# 分离音视频
.venv\Scripts\python.exe -m app.cli split input.mp4 --audio-format copy --out-dir outputs

# 文稿净化：格式修正 + 去 AI 格式和水印（合并）
.venv\Scripts\python.exe -m app.cli doc draft.docx clean.docx
.venv\Scripts\python.exe -m app.cli doc draft.md clean.txt
```

## 测试

```powershell
$env:TMP='J:\dev\.cache\tmp'; $env:TEMP='J:\dev\.cache\tmp'
$env:QT_QPA_PLATFORM='offscreen'
.venv\Scripts\python.exe -m pytest -q
```

当前测试覆盖（全量 72 例：**64 passed, 8 skipped**；跳过项为未下载 LaMa 真实权重时依赖真实权重的 8 个用例）：
- 旧基线 8 例：图片/视频去水印引擎与 GUI 全流程；
- 工作台引擎 10 例：格式转换、快速高清、分离音视频、文稿净化（TXT/DOCX/水印剥离/排版）、AI 换装门禁与真实 SD1.5 生成（模型缺失自动跳过）；
- 工作台 GUI 6 例：十页导航、格式转换（图片与文稿）、快速高清自定义倍率、分离音视频、文稿净化预览/导出、AI 换装门禁、六主题切换与 API 页面；
- v0.4.0 8 例：视频新格式转换、文稿全格式互转、六套主题样式、主题应用、API 配置/模拟 HTTP、MCP 协议与工具、MCP stdio 子进程自检；
- v0.5.0 13 例：GIF 动图转 MP4、批量高清与预设串联（含短边已达标跳过放大）、混合工作流与单文件失败隔离、暂停/取消/重试、目录递归收集、模型状态/下载进度/取消（模拟下载）、最近文件、设置页诊断与临时目录、批量页端到端/工程保存恢复/失败重试、全局拖放分派/最近菜单/主题表格样式；
- v0.6.0 新增 5 例：小组会话存储/加入/分工/权限/持久化、局域网 HTTP 加入/上传/路径穿越防护/格式与空文件校验/原文件与结果下载/人工与自动任务流、上传大小上限 413、自动任务失败隔离与重试、小组联动页 GUI 端到端（启动服务→浏览器加入上传→调整分工→分配→自动处理→送入批量）。
- v0.7.0 新增 10 例：三档显卡识别（含 5060 桌面/5060 Laptop/3050 Laptop 4/6GB）与 `JINGYING_GPU_PROFILE` 覆盖、模型注册表与可选包按需下载（模拟）、换装模型选择与模型目录解析、LCM 与档位默认参数、更新检查/增量计划/下载/应用、应用失败回滚、清单路径安全与最低兼容版本校验、清单生成脚本输出、设置页 v0.7 区块（模型状态、档位提示、更新按钮）。
- v0.8.0 新增 12 例：新模型注册表与体积（sd15-base / wan21-t2v-1.3b）、磁盘空间不足拦截与模型选择记忆、统一模型选择弹窗三种状态（可下载/空间不足/已就绪）、在线服务配置往返与预留 Provider 规则、在线视频生成任务提交/轮询/下载/失败/取消、在线文生图 b64 与 URL 响应及适配器 payload、离线文生图与离线文生视频（注入假管线验证进度/取消/编码/输出）、视频页与文生图页模式切换与任务结果、API 页服务配置卡片与预留 Provider 保存。

## 当前限制与后续路线

- **去水印是 AI 补全，不是还原**：大面积遮挡、复杂纹理/人脸/文字可能留下痕迹。
- 视频去水印支持**固定位置 ROI** 与 **v0.11.0 移动水印模板跟踪**（首帧选区逐帧跟随，目标被完全遮挡或大幅变形时可能丢失；移动跟踪模式为保证轨迹连续不做分片断点续跑）；ProPainter 精细引擎与逐帧轨迹预览尚未实现。
- **快速高清**的普通模式是 Lanczos 插值放大（不会生成新细节）；**AI 超分**模式已接 Real-ESRGAN x4plus / x4v3（v0.10.0）。**CodeFormer 人脸增强（v0.11.1）是生成式修复，只适用于本人/已授权的低清人脸，不能还原被马赛克或涂抹销毁的原始信息，也不用于绕过隐私保护；当前仅支持图片正脸、未接视频/批量，羽化贴回边界与复杂姿态仍可能不自然。**
- **AI 换装**仅限 AI 生成图；若图片没有 AI 元数据，需用户自行勾选确认。SD1.5 对复杂姿势/多人物效果有限；在线换装 Provider 仅完成方案，尚未接入。
- **文稿净化**仅支持 `.docx/.txt/.md`，不处理旧版 `.doc`；DOCX 输出为重建文档（A4/宋体小四/1.5 倍行距/首行缩进 2 字符），不带原图片、页眉页脚与水印。
- **文稿**：`.docx/.txt/.md/.html/.htm/.rtf` 互转（输出 DOCX/TXT/MD/HTML/RTF）；形状/图片/批注/旧版 `.doc` 不保留；RTF→其他格式只提取纯文本（标题会降级为正文）；不处理旧版 `.doc`。
- 在线 API：已实现 OpenAI 兼容对话接口与 **在线视频（火山方舟 Seedance）/在线文生图（Seedream、OpenAI 兼容）**；可灵 / 即梦 / 自定义视频 Provider 为配置预留位，尚未接通生成接口；在线换装、云端超分仍未接入。
- **视频生成 / 文生图（v0.8.0）**：离线首版仅 Wan 2.1 T2V-1.3B **文生视频**（图生视频、更高分辨率与更长时长放后续版本）；Wan 官方 Diffusers 分片约 26.9 GiB，6GB 显存靠逐层 offload，实际生成很慢且首次加载久；离线 SD1.5 文生图提示词建议英文，512px 画质有限，LCM-LoRA 需另下载约 128 MiB；在线生成需要自备 Provider API Key 并按服务商规则计费；真实云端生成与真实大模型下载尚未在本机实测（仅模拟测试通过）。

## v0.8.1 模型安全审查与内容审查

- **模型安全审查（`app/engines/model_security.py`）**：仅允许受信任注册表白名单模型；下载源仅限 `hf-mirror.com` / `huggingface.co` / `modelscope.cn` 的 HTTPS；权重文件必须有有效 SHA256；清单路径禁止绝对路径与 `..`；下载前必须确认许可证（弹窗复选框与设置页确认框，QSettings 记录）；下载与使用前检查模型目录中不得出现 `.exe/.dll/.bat/.ps1/.py` 等可执行/脚本文件；深度审查执行全文件 SHA256、safetensors 头/数据区间校验、pickle/TorchScript 危险操作码静态扫描（只读扫描，不加载不执行权重）。设置页新增「安全审查全部模型（深度）」及每个模型的「安全审查」按钮。
- **模型本体内容审查（`app/engines/content_safety.py`）**：所有本地/在线文生图、文生视频、AI 换装入口在发送请求前执行提示词规则审查（v0.8.2 起已清除「色情露骨」类规则拦截，保留未成年人性内容、血腥暴力、违法/自伤三类）；离线文生图管线加载 SD1.5 自带 `safety_checker`（约 580 MB，随 `sd15-base` 包下载，文件位于 `safety_checker/` 与 `feature_extractor/`），对每张生成图做模型本体 NSFW 复核，命中即拦截且不保存；在线文生图、离线视频帧、AI 换装结果在 SD1.5 safety_checker 就绪时也做模型复核，未就绪时仅做提示词规则并在返回结果 `content_review` 字段标明审查模式。
- `sd15-base` 包更新为 15 个文件（约 2.7 GB）；旧版已下载的 13 文件 sd15-base 会被视为文件不完整，需要点击下载补齐 `safety_checker` 两个文件。
- 新增 `tests/test_v081.py`（12 例）：元数据审查、来源白名单、路径/可执行文件拦截、pickle 危险操作码、safetensors 头校验、下载前拦截、提示词审查、模型图像复核与抽样、离线文生图拦截/放行、许可证记录。全量测试 **76 passed, 8 skipped**。真实 safety_checker 权重未在本机下载，实际推理尚未实测（仅 fake checker 与 mock 测试）。
- MCP 插件：本地 stdio 服务器，默认需要本机 Python 环境（`.venv`），不随 GUI 打包成单文件 exe。
- **小组联动**：仅面向同一可信局域网（HTTP，无 TLS/账号体系，靠 6 位房间码限制加入）；默认保存目录在项目 `outputs/group_session/`；自动任务复用批量引擎的 8 个工作流（含 AI 超分与隐私打码），去水印与 AI 换装不在浏览器内运行，需在发起端功能页人工处理；成员手动更新状态仅限分配给本人的非自动任务。
- **v0.11.0 已实现**：OCR 自动选区、移动水印模板跟踪、隐私打码（人脸/敏感文字/手动区域）、前后对比、文稿差异高亮、长视频断点续跑（去水印与 AI 超分）、AI 超分 Real-ESRGAN；**v0.11.0 安装包已重建** `dist\净影工作台-0.11.0-安装包.exe`（1.87 GB，含 v0.10.0/v0.11.0 全部新增功能，不含任何模型），源码全量测试 **161 passed, 8 skipped**，冻结版与静默安装启动冒烟通过。CodeFormer 图片版授权人脸增强已在 v0.11.1 开发分支接入（非商用、按需下载、授权确认）；GFPGAN 与视频/批量人脸增强仍未接入。打包与更新说明见 `docs/PACKAGING.md`。
- 本机 GPU 为 RTX 4050 Laptop 6GB（中档）；RTX 5060 桌面端（8GB，高档，可选 SDXL）、5060 Laptop、3050 Laptop（低/中档）按实际显存自动分档并支持手动覆盖。依赖、缓存、模型和临时文件放在 `J:` 盘（C 盘空间紧张）；安装版模型默认在 `%LOCALAPPDATA%\JingYing\models`，建议在设置页改到 `J:` 盘。
- 模型包**不默认下载**，也不随安装包分发；安装包只包含程序本体、FFmpeg/ffprobe 与更新器。
- v0.7.0 未实测项：真实 HTTPS 托管更新的端到端升级、真实数 GB 模型包下载；GUI 手动安装/卸载界面点击（静默安装与启动已验证）。

## 目录

```
docs/ARCHITECTURE.md         底层框架、运行原理、工作模式、依赖清单
docs/WORKBENCH_PLAN.md       六模块工作台扩展方案
docs/ONLINE_OFFLINE_PLAN.md  在线+离线双模式方案（API 配置/对话已实现，在线图像编辑待接）
docs/MCP_PLUGIN.md           MCP 插件使用说明与工具参数
docs/PACKAGING.md            Windows 打包、安装器与应用内更新（v0.7.0）
mcp.json.example             外部客户端 MCP 配置模板
models/README.md             模型清单、校验值与下载说明
scripts/download_models.py   模型下载/校验脚本
requirements-core.txt        核心 Python 依赖
requirements-ai.txt          CUDA 版 torch 与 diffusers 依赖
app/main.py                  GUI 入口
app/ui/                      PySide6 界面（主窗口、画布、主题、功能页）
app/cli.py                   命令行入口
app/mcp_server.py            MCP Server（stdio JSON-RPC 2.0）
app/engines/                 去水印、快速高清、转换、文稿转换/净化、小组联动、API 设置等引擎
tests/                       自动化测试（含 test_v060.py 小组联动）
```
