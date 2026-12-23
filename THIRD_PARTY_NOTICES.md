# Handwrite Studio 第三方资源

## 开源字体

下列字体为随附的未修改字体文件，均采用 SIL Open Font License 1.1。字体版权、保留名称和完整许可见各许可证及字体内嵌的 OpenType 名称表。

| 字体文件 | 实际版本 | 上游获取 | 随附许可 |
|---|---|---|---|
| `SourceHanSerifCN-Bold.otf` | 2.003，简体中文区域子集 | [Adobe 2.003R，Subset OTF CN](https://github.com/adobe-fonts/source-han-serif/releases/tag/2.003R) | [CN OFL](licenses/fonts/Source-Han-Serif-OFL.txt) |
| `SourceHanSerifJP-Bold.otf` | 1.001，日本区域子集 | [Adobe 1.001R，Subset OTF JP](https://github.com/adobe-fonts/source-han-serif/releases/tag/1.001R) | [JP OFL](licenses/fonts/Source-Han-Serif-JP-OFL.txt) |
| `NotoSansCJKsc-Regular.otf` | 2.004 | [Noto Sans CJK 2.004，SC](https://github.com/notofonts/noto-cjk/blob/Sans2.004/Sans/OTF/SimplifiedChinese/NotoSansCJKsc-Regular.otf) | [Noto OFL](licenses/fonts/Noto-Sans-CJK-OFL.txt) |
| `NotoSansCJKjp-Regular.otf` | 2.004 | [Noto Sans CJK 2.004，JP](https://github.com/notofonts/noto-cjk/blob/Sans2.004/Sans/OTF/Japanese/NotoSansCJKjp-Regular.otf) | [Noto OFL](licenses/fonts/Noto-Sans-CJK-OFL.txt) |
| `LXGWWenKaiGBLite-Regular.ttf` | 1.530，2026-10-18 | [霞鹜文楷 GB Lite 发布页](https://github.com/lxgw/LxgwWenkaiGB-Lite/releases) | [霞鹜 OFL](licenses/fonts/LXGW-WenKai-OFL.txt) |
| `KleeOne-Regular.ttf` | 1.000 | [Fontworks Klee One](https://github.com/fontworks-fonts/Klee/blob/master/fonts/ttf/KleeOne-Regular.ttf) | [Klee One OFL](licenses/fonts/Klee-One-OFL.txt) |

运行 `Get-FileHash assets/fonts/*tf -Algorithm SHA256` 可核对随附文件。

```text
4ee555ae58b3d22f6a95c2c494f2c36b7cccfc1d2224635f6461a03756f0e3c1  SourceHanSerifCN-Bold.otf
1b336e012afc102e3dab1863b4114a0f16a6328399f39c3c333cf3b4bc382f01  SourceHanSerifJP-Bold.otf
2c76254f6fc379fddfce0a7e84fb5385bb135d3e399294f6eeb6680d0365b74b  NotoSansCJKsc-Regular.otf
68a3fc98800b2a27b371f2fb79991daf3633bd89309d4ffaa6946fd587f375b5  NotoSansCJKjp-Regular.otf
8a07213b51a7c5a61d7ce192728f21483cdbbcb9c74cedf461c57ab35a762d45  LXGWWenKaiGBLite-Regular.ttf
74cb0a6523cc22b221ceaa7b78b56cea66512ec14b4145fd0102ffe27c30d084  KleeOne-Regular.ttf
```


## 软件

Handwrite Studio 自研程序使用 [GPL-3.0-only](LICENSE)。该声明仅覆盖有权以此方式发布的自研部分。字体、字形、外部引擎和用户输入保留各自的版权与许可。

- [@kurgm/kage-engine 0.7.0 的源代码及构建说明](https://github.com/kurgm/kage-engine/tree/v0.7.0) 和 [上游许可](https://github.com/kurgm/kage-engine/blob/v0.7.0/COPYING)。项目直接使用其 Kage、KShotai 与 Polygons。安装器从 npm 获取原包或使用用户提供的本地原包，依据清单固定 SHA-256。公开源码包不含该编译包。若另行分发编译包，须同时安排符合 GPL 第 6 条的对应源代码提供方式。
- [NumPy](https://github.com/numpy/numpy)、[SciPy](https://github.com/scipy/scipy) 采用 BSD 类许可，[fontTools](https://github.com/fonttools/fonttools) 采用 MIT，[Pillow](https://github.com/python-pillow/Pillow) 采用 MIT-CMU，[Shapely](https://github.com/shapely/shapely) 采用 BSD 类许可。详见每个安装包内的 LICENSE 及第三方库声明，特别是随 wheel 附带的 GEOS 和数值库。版本见 [requirements.txt](requirements.txt)。
- [Python](https://www.python.org/)、[Node.js](https://nodejs.org/) 和 [FFmpeg/ffprobe](https://ffmpeg.org/legal.html) 由用户安装。FFmpeg 的许可与编译配置有关。仓库及三个数据包不捆绑这些可执行程序。

## GlyphWiki

[数据及条目许可日文原文](https://glyphwiki.org/wiki/GlyphWiki:データ・記事のライセンス) · [Mozilla 保存的日英许可文本](https://raw.githubusercontent.com/mozilla/gecko-dev/master/layout/reftests/fonts/glyphwiki-license.txt)

根据 GlyphWiki《著作权与许可协议》（中文页面修订于 2020 年 9 月 13 日）及上述日文许可文本，字形数据可自由使用、复制、修改和再分发，包括商业用途，无特定署名要求。文章中引用的第三方内容须另行核对授权。日文原文优先。GlyphWiki 数据保留原许可，不作为公共领域或 GPL 数据分发。

library.zip 包括以原始组件 ID 标识的 GlyphWiki 数据、KAGE 轮廓、分组路线和手修操作。组件可按 ID 在 GlyphWiki 查询。来源标记区分自动、人工和辅助修正。测试目录保留「春」「桜」的最小 API 响应样本，用于离线回归。参考笔序来自 AnimCJK。项目自有的编排和修正部分按 GPL-3.0-only 提供。

## AnimCJK

© 2016–2026 FM&SH。[上游项目与固定修订](https://github.com/parsimonhi/animCJK/tree/99dba566b92daf45ae20d05e6c91d3f68d8619f2) · [原始声明](licenses/animcjk/COPYING.txt)

- 资源包保留 svgsZhHans、svgsJa、svgsJaKana 三个目录中的未改动 SVG 及上游许可证。普通汉字 SVG 适用 [Arphic Public License](licenses/animcjk/APL/english/ARPHICPL.TXT)，原始字形来自文鼎及 Make Me a Hanzi 等上游资源。转发原文件时请原样保留许可。分发修改版时须按 APL 标明修改内容和日期，并依原条款提供修改。
- 假名 SVG 可选 [LGPL-3.0-or-later](licenses/animcjk/LGPL.txt)，参阅 [GPL v3 全文](LICENSE)。本项目在分发假名 SVG 时采用该选项。
- 使用 KAGE 归并和手修也需要参考 SVG。将楷体轮廓导出为可复用矢量数据、重组为字库或向他人分发时，需单独判断适用的数据条款。工具的代码许可不授权用户提供的歌词、音视频、商标或其他字体。

## 示例

本项目的演示短句、合成背景和配置可随自研代码使用和修改。预览动图使用 KAGE 轮廓，生成方式见 [preview.py](scripts/preview.py)。示例不依赖第三方歌曲或影视原片。
