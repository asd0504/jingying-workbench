# 净影 MCP 插件（MCP Server）

净影工作台内置一个**本地 stdio MCP Server**：把去水印、快速高清、格式转换、分离音视频、文稿净化与已配置的 API 对话暴露给 Claude Desktop / Cursor / Cherry Studio 等外部 AI 客户端。

- 启动命令：`.venv\Scripts\python.exe -m app.mcp_server`（工作目录必须是项目根 `J:\dev\watermark-mosaic-studio`）
- 协议：MCP over stdio，每行一条 JSON-RPC 2.0 消息；stdout 只输出协议，不写日志
- 版本：v0.5.0，协议版本 `2024-11-05`
- 所有工具直接读写本机文件，默认自动追加 `_1`/`_2` 不覆盖已有文件；不联网（除 `api_chat` 会调用你自己配置的 API）

## 在 GUI 里获取配置

打开「净影」→ 左侧「API 与 MCP」→ 最下方「MCP 插件」：

- **复制配置**：复制下面格式的 `mcpServers` JSON（`command` 自动填当前 `.venv` 的 python.exe 绝对路径）
- **另存 mcp.json**：保存为文件
- **MCP 自检**：调用 `initialize` + `tools/list`，显示服务器名与工具数

## 配置示例（`mcp.json.example`）

```json
{
  "mcpServers": {
    "jingying-studio": {
      "command": "J:\\dev\\watermark-mosaic-studio\\.venv\\Scripts\\python.exe",
      "args": ["-m", "app.mcp_server"],
      "cwd": "J:\\dev\\watermark-mosaic-studio",
      "env": {"PYTHONIOENCODING": "utf-8"}
    }
  }
}
```

把 `mcpServers` 里的 `jingying-studio` 合并进客户端已有的 `mcpServers` 即可；若移动了项目目录，请重新从 GUI 复制配置。

## 已提供的 8 个工具

| 工具 | 作用 | 必填参数 | 常用可选参数 |
| --- | --- | --- | --- |
| `watermark_image` | LaMa 去图片水印/文字/物体 | `input_path` + (`rects` 或 `mask_path`) | `output_path`、`dilate`、`context`、`feather`、`quality` |
| `watermark_video` | LaMa 逐帧去视频水印（MP4，较慢） | `input_path`、`rects` | `output_path`、`crf`、`preset`、`dilate`、`context`、`feather` |
| `quick_hd` | Lanczos 快速高清（非 AI 超分） | `input_path` | `short_side`（默认 1080）、`scale`、`sharpen`、`crf`、`output_path` |
| `convert_media` | 图片/音频/视频/文稿格式转换 | `input_path`、`target_format` | `output_path`、`fast_copy`、`quality` |
| `split_av` | 分离无声视频与音频 | `input_path` | `output_dir`、`export_video`、`export_audio`、`audio_format`、`audio_track` |
| `clean_document` | 文稿净化（格式修正 + 去 AI 格式与水印） | `input_path` | `output_path`、`fix_format`、`remove_ai` |
| `api_chat` | 用已保存的 OpenAI 兼容 API 发一段对话 | `prompt` | `system`、`model`、`temperature`、`max_tokens` |
| `list_capabilities` | 返回模块、支持格式、主题与服务器信息 | 无 | 无 |

参数细节以 `tools/list` 返回的 `inputSchema` 为准（见 `app/mcp_server.py` 的 `TOOLS`）。

说明：
- `rects` 格式为 `[[x, y, w, h], ...]`，像素坐标。
- `target_format` 可写 `mp4` 或 `.mp4`；可用值：图片 `png/jpg/jpeg/webp/avif/bmp/tif/tiff`；音频 `mp3/m4a/wav/flac/ogg/opus/wma`；视频 `mp4/mov/mkv/m4v/webm/avi/flv/wmv/mpg/mpeg/ts/gif`；文稿 `docx/txt/md/html/htm/rtf`。
- `api_chat` 使用「API 与 MCP」页面或 `python -m app.cli api save` 保存的配置与系统凭据管理器中的 Key，也可通过环境变量 `JINGYING_API_KEY` 覆盖。
- 工具失败时返回 `isError: true` 的文本结果，服务不退出。

## 用命令行自检

```powershell
cd J:\dev\watermark-mosaic-studio
.venv\Scripts\python.exe -m app.cli api mcp-config
# 或在 GUI「API 与 MCP」点「MCP 自检」，或运行 pytest tests/test_v040.py -k mcp
```

## 安全与边界

- 只处理你有权处理的素材；AI 换装不通过 MCP 暴露（保留 GUI 的「仅限 AI 生成图」人工确认门禁）。
- MCP Server 不提供任意命令执行、不读写项目外配置之外的敏感信息；`api_chat` 的 Key 不会出现在返回结果中。
- 目前仅支持本机 stdio 传输，不监听网络端口；若客户端在容器/WSL 里，请改为调用 Windows 侧 python.exe 或后续增加 HTTP 传输模式。