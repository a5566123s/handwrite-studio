![Handwrite Studio — the five strokes of 永 synchronized with an ASS subtitle timeline](docs/social-preview.gif)

# Handwrite Studio · 逐笔手写字幕

[中文](README.md) · [License](LICENSE) · [Third-party notices](THIRD_PARTY_NOTICES.md)

**v0.1.0-beta** · Generate stroke-by-stroke Chinese, Japanese and English subtitles from an ASS file. A gold trail follows the pen tip, then fades back to the text color. The output is editable ASS vector art. Use the local web app to repair glyphs, preview the result with libass, or burn subtitles into a video.

![Bilingual handwriting rendered with libass](docs/preview.gif)

The full-video timeline supports typed start and end times, setting endpoints at the playhead and Shift-clicking a second lyric to preview several lines. All 52 Latin letters use 90 authored strokes.

## Windows x64 portable edition

**[Download the portable ZIP (202 MiB)](https://github.com/a5566123s/handwrite-studio/releases/download/v0.1.0-beta/Handwrite-Studio-v0.1.0-beta-Windows-x64-Portable.zip)** · [SHA-256](https://github.com/a5566123s/handwrite-studio/releases/download/v0.1.0-beta/Handwrite-Studio-v0.1.0-beta-Windows-x64-Portable.zip.sha256)

1. Extract the entire archive to a writable folder and run **启动逐笔手写字幕.exe**. Python, Node.js, fonts and glyphs are included. No separate data packs are needed.
2. On first launch, Studio downloads FFmpeg 9.0.2 from GitHub (about 95 MiB), verifies it and opens your browser. Bundled glyphs, previews and video encoding then work offline. Fetching missing glyphs still requires internet access.
3. Import `app/examples/bilingual/input.ass`. Assign Han to Chinese and Nihon to Japanese, leaving Sign static. Use `示例/空白底片.mp4` as the preview background.

If the download fails, place the [original FFmpeg ZIP](https://github.com/GyanD/codexffmpeg/releases/download/9.0.2/ffmpeg-9.0.2-full_build-shared.zip) in `UserData` beside the launcher without extracting it. Click **重试** to retry. Exit the launcher and back up `UserData` before upgrading. Keep the original media and subtitle files.

Recommended on Windows 10/11 x64 with .NET Framework 4.8 and a browser. The launcher is unsigned. Closing the browser tab leaves the service running. Exit via the launcher.

## Install from source on Windows

Tested with 64-bit Python 3.12, Node.js 24 and FFmpeg 9. Put `node`, `ffmpeg` and `ffprobe` on PATH. The FFmpeg build needs the `ass` filter, libx264 and `-enc_time_base demux` support.

For a source ZIP, place the matching `animcjk.zip`, `fonts.zip` and `library.zip` in `assets/cache/` before setup. The installer fetches KAGE from npm and checks [SHA-256 hashes](assets/manifest.json). A GitHub clone named handwrite-studio can fetch the three data packs from the matching release. Run these commands from the project root.

```powershell
.\scripts\setup.ps1
.\.venv\Scripts\python.exe -X utf8 scripts\run_demo.py
.\start.ps1
```

Open [Studio](http://127.0.0.1:8787). The interface is in Chinese. Under **工程**, import `examples/bilingual/input.ass`. Choose **创建工程**, assign `Han` to Chinese, `Nihon` to Japanese and `Sign` to static text. Save with **保存工程**, open **样式与预览** and click **导出 ASS**.

The setup script accepts `-Python`, `-Packs` and `-BaseUrl`. For offline installation, pass `-Offline -Packs .\assets\cache -Wheels .\wheels` with the matching Python wheels. The installation checks SHA-256 before extracting the font, glyph, AnimCJK and KAGE packages. The examples run offline after setup.

## CLI

```powershell
$python = '.\.venv\Scripts\python.exe'
& $python -X utf8 studio\assemble.py examples\bilingual\input.ass --config examples\bilingual\config.json --output output\my-demo
& $python -X utf8 scripts\test.py
```

Use `roles` to map input styles to `cn`, `jp` or `static`. Select `mincho`, `gothic`, `animcjk` or `noto` in `glyphSources.default`. The CLI fetches missing GlyphWiki components only with `--fetch`. In the web app, **抓取并自动归并** sends the requested glyph IDs to GlyphWiki. Repair ambiguous assignments in **KAGE 字库**. Source installations store projects under `studio/.studio/projects`.

Turn off **金色笔锋** in the effects panel or pass `--no-gold` to keep the writing animation without the gold highlight. English letters A–Z and a–z use Noto Sans CJK JP Regular outlines with hand-authored paths and stroke masks on both Chinese and Japanese tracks.

Single-line horizontal lyrics support `\k`, `\kf`, `\K` and `\ko`. Untimed lines use equal character windows. Try `--writing-duration-ms 500` for overlapping animation. `settings.compact` accepts `false`, `true` (mask verification), `"light"`, `"fast"` and `"paired"`. The last three may change edge pixels.

The experimental `noto` option fits AnimCJK stroke guides to Noto Sans CJK SC or JP Regular offline. Allow a few minutes for the first fit. Preview intersections and short syllables before exporting. If fitting fails, switch the affected style to another source. Only KAGE sources support manual editing. Arbitrary font outlines, complex shaping and animated overrides are outside the supported scope. Unsupported events are retained with warnings. Some glyphs require manual repair, especially in Gothic. Supply the matching static fonts to other players.

Original software is licensed under [GPL-3.0-only](LICENSE). The fonts and glyph resources have their own licenses.
