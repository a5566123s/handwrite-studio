# 参与开发

建议从[双语示例](examples/bilingual/input.ass)和[回归说明](docs/validation.md)开始。

- `studio/server.py` 与 `studio/web/` 负责仅本机可访问的网页。`studio/assemble.py` 提供命令行入口。两者共用 `studio/general.py`。
- `studio/prepare_glyphs.py` 读取组件并调用 Node 导出器。`engine/merge.py`、`engine/check.py`、`engine/parts.py` 和 `studio/glyphs.py` 负责归并、桥接、方向与假名校验。
- `engine/render.py` 按弧长驱动 `engine/sweep.py` 的变宽扫掠，`engine/compose.py` 处理布局和 ASS 绘图。`studio/compact_gold.py`、`light_draw.py`、`paired_draw.py` 分别负责蒙版核验和微损压缩。

每次只改变一个渲染因素，先运行 `studio/tests/duration_acceptance.py` 和 `studio/tests/sources.py` 检查「此十永必」，再运行 `scripts/test.py`。保留原始阈值。提出基准更新时附上旧版与新版的逐帧差异、原因、测试环境及复跑方式。

请提交可公开的最小输入和配置，清除真实歌词、媒体路径、个人姓名和工程缓存。不要提交虚拟环境、依赖目录、完整数据集或未经授权的字体和音视频。代码贡献使用项目的 GPL-3.0-only 许可，第三方材料请同时说明来源和许可。
