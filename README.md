![逐笔手写字幕 · Handwrite Studio，永字五笔书写与 ASS 时间轴](docs/social-preview.gif)

# 逐笔手写字幕 · Handwrite Studio

[English](README.en.md) · [使用指南](docs/guide.md) · [回归与性能](docs/validation.md) · [资源许可](THIRD_PARTY_NOTICES.md)

**v0.1.0-beta** · 把中文、日文和英文 ASS 字幕变成逐笔书写的矢量动画。笔锋经过时带出一小段金光，写完后回到正文颜色。可以保留原有卡拉 OK 起笔时间，也可以让相邻的字同时书写。

![中日双语逐笔书写的实际 libass 渲染，上方为空を見て，下方为此刻看天空](docs/preview.gif)

上图来自[双语示例](examples/bilingual/input.ass)，为便于查看，裁取并拼合了上下两行。Studio 在本机运行，支持浏览器编辑和命令行批处理。导出的 `.ass` 可以继续在 Aegisub 里编辑，也可压入视频。

## Windows x64 便携版

**[下载便携版 ZIP（202 MiB）](https://github.com/a5566123s/handwrite-studio/releases/download/v0.1.0-beta/Handwrite-Studio-v0.1.0-beta-Windows-x64-Portable.zip)** · [SHA-256](https://github.com/a5566123s/handwrite-studio/releases/download/v0.1.0-beta/Handwrite-Studio-v0.1.0-beta-Windows-x64-Portable.zip.sha256)

1. 完整解压到可写目录，双击 **启动逐笔手写字幕.exe**。包内已含 Python、Node.js、字体和字形数据，无需另下三个资源包。
2. 首次启动从 GitHub 下载 FFmpeg 9.0.2（约 95 MiB），校验后自动打开浏览器。以后使用内置字形、预览和压制可离线操作，抓取缺字仍需联网。
3. 导入 `app/examples/bilingual/input.ass`，将 Han 设为中文、Nihon 设为日文、Sign 保持静态。预览可用 `示例/空白底片.mp4`。

下载失败时，把[上游 FFmpeg ZIP](https://github.com/GyanD/codexffmpeg/releases/download/9.0.2/ffmpeg-9.0.2-full_build-shared.zip) 原样放在启动器旁的 `UserData` 目录，点击 **重试**。升级前请退出启动器并备份整个 `UserData`，保留原视频和字幕。

建议使用 Windows 10/11 x64、.NET Framework 4.8 和本机浏览器。启动器未签名。关闭网页后服务仍在运行，请通过启动器退出。

## 从源码安装

测试平台为 Windows x64、Python 3.12、Node.js 24 和 FFmpeg 9。请先安装 [Python](https://www.python.org/downloads/windows/)、[Node.js](https://nodejs.org/) 和 [FFmpeg](https://ffmpeg.org/download.html)，确保 `node`、`ffmpeg` 和 `ffprobe` 可从终端调用。FFmpeg 需要 `ass` 滤镜、libx264 和 `-enc_time_base demux`。

从源码 ZIP 安装时，先把同版本的 `animcjk.zip`、`fonts.zip` 和 `library.zip` 放进 `assets/cache/`。KAGE 引擎由安装脚本从 npm 下载。克隆同名 GitHub 仓库后，脚本也可从对应版本的 Release 获取三个数据包。[离线安装与校验](docs/guide.md#安装方式)

在项目根目录打开 PowerShell。安装脚本创建本地虚拟环境，安装固定版本的 Python 依赖，并校验、解压资源。无需单独构建前端。

```powershell
.\scripts\setup.ps1
.\start.ps1
```

打开 [127.0.0.1:8787](http://127.0.0.1:8787/)。已安装的副本每次只需运行 `.\start.ps1`。在终端按 Ctrl+C 关闭服务。

1. 在 **工程 → 导入 ASS** 选择 `examples\bilingual\input.ass`，点击 **创建工程**。
2. 把 `Han` 设为中文歌词、`Nihon` 设为日文歌词，`Sign` 保持静态文本。保留 KAGE 明朝，点击 **保存工程**。
3. 在 **准备字形** 查看待处理项。示例所需字形已随资源包提供。导入自己的字幕时，可点击 **抓取并自动归并**，对未通过的字进入 **KAGE 字库** 手修。
4. 打开 **样式与预览**，调整笔宽、金带、排版或每字时长。点击 **导出 ASS** 下载成品。有源视频时可选择 **压制整片**。

## 无需视频的命令行示例

```powershell
.\.venv\Scripts\python.exe -X utf8 scripts\run_demo.py
```

| 示例 | 内容 | 成品目录 |
|---|---|---|
| [基本书写](examples/basic/input.ass) | 楷体「此十永必」，四种 karaoke 标签 | `output/basic/` |
| [双语](examples/bilingual/input.ass) | KAGE 明朝，中日文分别排在上下方 | `output/bilingual/` |
| [并写](examples/overlapping/config.json) | 每字 500 ms，起笔间隔 300 ms，使用并写压缩 | `output/overlapping/` |

每份示例生成 `effect_bilingual.ass`、`preview.mp4`、`frames/reference.ass`、`frames/timeline.json` 和 `glyphs.json`。可在命令末尾添加 `bilingual` 仅复跑双语示例。示例可离线运行。

## 支持范围

- **动画字形**可选 KAGE 明朝、KAGE 黑体、AnimCJK 楷体或 Noto 黑体（实验）。书体可以按样式指定。字体名不会改变动画轮廓。英文字母、感叹号、问号和半角连字符采用 Noto 黑体逐笔写出，其余静态文字使用配套的 OFL 字体。
- **时序**支持 `\k`、`\kf`、`\K`、`\ko` 和无标签均分。固定时长会保持起笔时间，在行尾截短。逐字渐变使用通用中日文色板。
- **Noto 黑体**用 AnimCJK 笔顺拟合 Noto Sans CJK SC / JP 的轮廓，准备好资源后可离线生成。首次拟合可能需要几分钟。建议预览交叉笔画和短字时，详见[使用指南](docs/guide.md)。
- **KAGE 手修**支持调整笔顺、合并单元、反向、抬笔和改道。KAGE 黑体和明朝分别校验。缺少参考笔顺或未通过校验的字需要处理后才能导出。
- **金色笔锋**默认开启。在「样式与预览 → 效果配置」取消勾选即可只保留逐笔书写。命令行可用 `--no-gold`。
- **压缩**默认关闭。可选金带蒙版核验、轻量、流畅优先、并写压缩。后三种允许边缘像素变化。[如何选择](docs/guide.md#压缩与时长)
- **排版**面向单行横排。显式换行、移动、动态变换、旋转和源矢量裁剪等不支持的事件会保留并提示。复杂塑形、自动换行和任意字体笔画提取不在支持范围内。

## 预览和压制

进度条覆盖全片。点选一句，按住 Shift 点击另一句即可跨句预览。也可以拖动进度条分别设定起止点，或直接输入秒数。预览使用 FFmpeg/libass，首次拟合较多字形时可能需要几分钟。

支持 A–Z、a–z 共 52 个字母，使用 90 笔独立设计的笔迹和分区。纯英文行可以选中文或日文歌词角色。英文默认至少写 320 ms，句尾为感叹号和问号留出时间，所有动画受行尾限制。

整片压制输出 H.264 MP4 和配套 ASS。遇到 MP4 容器帧数与实际播放帧数不同，Studio 会进一步核对解码帧的时间戳。请保留源文件，建议先检查短片段。

## 本地文件与联网

源码版的工程副本、手修和输出写入 `studio/.studio/projects/`。服务只监听 `127.0.0.1`。安装会下载依赖，在线补字会向 GlyphWiki 请求缺少的字形 ID 和组件 ID。CLI 仅在传入 `--fetch` 时联网补字。分享项目或排错日志前请检查字幕、视频路径和作者信息。

## 开发与许可

[回归测试](docs/validation.md) · [贡献指南](CONTRIBUTING.md) · [变更记录](CHANGELOG.md)

项目自研代码采用 [GPL-3.0-only](LICENSE)。KAGE 引擎、字形数据及字体各有许可。再分发前请阅读[第三方声明](THIRD_PARTY_NOTICES.md)。
