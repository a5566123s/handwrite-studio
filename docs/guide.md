# 使用指南

## 安装方式

Windows 的启动脚本使用项目自己的 `.venv`。如果 `python` 打开 Microsoft Store，可直接指定已安装的 Python 3.12 可执行文件。先进入项目根目录，再在同一个 PowerShell 窗口运行后续命令。

```powershell
.\scripts\setup.ps1 -Python 'C:\Python312\python.exe' -Packs '.\assets\cache'
$python = '.\.venv\Scripts\python.exe'
& $python -X utf8 scripts\check_environment.py
.\start.ps1 --port 8787
```

请把示例路径换成自己的 Python 路径。已有 `py -3.12` 时可省略 `-Python`。如果本机策略不允许运行 PowerShell 脚本，也可逐条运行以下命令。

```powershell
py -3.12 -m venv .venv
$python = '.\.venv\Scripts\python.exe'
& $python -m pip install -r requirements.txt
& $python -X utf8 scripts\download_assets.py
& $python -X utf8 scripts\check_environment.py
& $python -B -X utf8 studio\server.py
```

### 资源包

[版本清单](../assets/manifest.json)记录每个包的 SHA-256。脚本先核对四个包，再安装资源。请把原始压缩包直接放进同一文件夹，不用自己解压。重复安装会更新资源目录，请把手修保存在工程内。

| 文件 | 内容 | 安装位置 |
|---|---|---|
| `fonts.zip` | 六个未修改的静态字体和 OFL 声明 | `assets/fonts` |
| `library.zip` | 303 条明朝字形、编辑操作及可离线使用的组件 | `assets/library` |
| `animcjk.zip` | 中文、日文汉字与假名 SVG 及许可 | `assets/animcjk` |
| `kage-engine-0.7.0.tgz` | npm 上游原包 | `node_modules/@kurgm/kage-engine` |

默认缓存为 `assets/cache`。可使用 `-Packs` 指向其他目录，或用 `-BaseUrl` 指定存放前三个包的 HTTPS 目录。缺少引擎包时脚本按固定版本从 npm registry 下载并验证。Node 依赖也可用 `npm ci` 安装。正式发布前请使用本地资源包。

有网机器可通过 `py -3.12 -m pip download --only-binary=:all: -r requirements.txt -d wheels` 准备相同平台的依赖。离线机器仍需先安装 Python、Node.js、FFmpeg 和 ffprobe。将 `wheels` 及配套资源复制到目标机后运行以下命令。

```powershell
.\scripts\setup.ps1 -Offline -Packs '.\assets\cache' -Wheels '.\wheels'
```

## 输入与输出

导入 UTF-8 或带 BOM 的 UTF-16 ASS，需要 V4+ 样式表、事件格式和正值 PlayRes。上传限制 12 MiB，更大的文件可走本机路径。相对视频路径以字幕所在目录为基准，浏览器上传时需另填原目录。没有视频也可以导出 ASS，默认按 24000/1001 fps 采样。有视频时读取平均帧率。

| 角色 | 适用内容 |
|---|---|
| `cn` | 简体中文汉字按区域字形准备，假名按假名字形处理 |
| `jp` | 日文汉字和假名 |
| `static` | 标题、注释和无需书写的文本 |

中文放底部、日文放顶部时可分别使用对齐 2 和 8。行内 `\pos`、`\an` 等定位标签优先。标点、拉丁字母和数字按静态字体排版，部分有独立 SVG 的符号也可逐笔书写。将 ASS 交给其他机器时，应给渲染器提供相应的静态字体。

```powershell
$python = '.\.venv\Scripts\python.exe'
& $python -X utf8 studio\assemble.py examples\bilingual\input.ass --config examples\bilingual\config.json --output output\my-demo
```

配置中 `roles` 的键必须与源样式名一致。`glyphSources.default` 可选 `mincho`、`gothic`、`animcjk` 或 `noto`，`glyphSources.styles` 可按样式覆盖。`--prepare-only` 只准备字形，`--fetch` 允许查询 GlyphWiki。用 `--work` 指向已有工程的工作目录可复用已保存的手修。失败时请查看 `glyphs.json`。

## 补字和手修

在「默认动画字形来源」或单个样式下选 **Noto 黑体（实验）**，点击「保存工程」。汉字按角色使用 Noto Sans CJK SC 或 JP Regular，假名使用 JP。此模式需要本地字体和 AnimCJK 资源，无需抓取 GlyphWiki。首次拟合可能耗时几分钟，结果缓存在当前进程中。简中「前、声、青」和日文「青」使用内置校正笔迹。建议放大检查交叉处是否提前露墨，字时太短时可适当延长书写时长。拟合失败时可切换该样式的字形来源。KAGE 的笔宽和手修工具仅适用于 KAGE。

1. **准备字形** 中先查看未入库和待处理字。明朝字库按中文、日文、假名分别计数。KAGE 黑体按选定笔宽重新生成并校验。
2. 点击 **抓取并自动归并**。KAGE 使用 GlyphWiki 的原生组件和骨架，依据 AnimCJK 参考路径检查笔数、顺序与方向。检查包含 64 点重采样、11% 同向子弧距离上限、Hungarian 匹配、墨岛和桥接。
3. 对需手修的字，在 **KAGE 字库** 按笔顺选择编号单元，使用成笔、反向、重排、抬笔或改道。核对起点、方向、重叠及轮廓覆盖。全部检查通过后点击 **保存并重建**。原始输入保留，工作副本在 `studio/.studio/projects/<id>/`。
4. 没有可用参考笔顺时，换用另一种动画来源或把对应样式设为静态。纯 AnimCJK 工程直接读取 SVG，不提供 KAGE 编辑器。

## 压缩与时长

在「样式与预览」的「效果配置」里取消勾选「金色笔锋」，笔画会直接以字幕字色写出。这个开关对整个工程生效，预览、ASS 导出和视频压制共用同一设置。重新开启时保留原笔锋参数。老工程默认开启。命令行可用 `--no-gold` 关闭或 `--gold` 开启，也可在配置文件里设置 `settings.goldEnabled` 为 `false` 或 `true`。

中文、日文角色均支持 A–Z、a–z、半角与全角感叹号和问号，以及半角连字符。52 个字母使用内置 Noto Sans CJK JP Regular 的轮廓、逐字设计的笔迹和笔画分区。连续曲线按整笔书写，横竖交叉处按笔顺补齐。中日角色共用这一套字母。切换 KAGE 笔宽不会改变英文。默认英文书写 320 ms，标点书写 160 ms。英文后连续的句尾感叹号和问号在单词收笔后依次起笔，必要时缩短字母书写时间，所有动画均受行尾截断。固定每字时长优先。显式零时长的字母和标点保留静态。

预览进度条覆盖全片。拖动后点「设为开始」「设为结束」或输入秒数，点击播放。点选一句后按住 Shift 点击另一句可扩展选段。

`settings.writingDurationMs` 为正整数毫秒，省略或 `null` 沿用原时间。`\k30` 对应 300 ms。连续两个字在 0 和 300 ms 起笔时，设为 500 ms 会分别在 500 和 800 ms 写完，行尾不足时截短。窗口不足两次采样的字直接完整显示。CLI 的 `--writing-duration-ms 500` 优先。

`settings.outlineGradient` 或 `--outline-gradient` 可启用白色字身、逐字渐变描边和 `\blur3`。金带另行绘制。默认金带停留 100 ms，弧长上限 30%。明朝宽度参数默认为 3.5 和 9，黑体默认为 5。

| `settings.compact` | 选择建议 |
|---|---|
| `false` | 默认，保留逐帧绘图和原裁剪 |
| `true` | 缩短金带裁剪路径，在当前脚本分辨率逐条核验蒙版 |
| `"light"` | 优先减小文件，简化动态轮廓 |
| `"fast"` | 在轻量模式基础上收紧混合范围，缩放时可能改变边缘 |
| `"paired"` | 并写时合并符合条件的金带与字身事件。混排、非零字距或遮挡风险会触发回退 |

## 压制与排错

整片压制默认 H.264、CRF 16、medium、yuv420p，保持视频时间戳并直接复制音频。音轨须能封装进 MP4。独立命令如下。

```powershell
.\.venv\Scripts\python.exe -X utf8 studio\burn.py --ass output\bilingual\effect_bilingual.ass --video input.mp4 --output output\burned.mp4
```

请勿使用 `python -O`，它会关闭几何断言。端口占用时可执行 `.\start.ps1 --port 8788`。网页脚本更新后请重启服务并刷新页面。若出现缺字，先确认三套 SVG、六个字体及对应的字形资源已通过环境检查。
