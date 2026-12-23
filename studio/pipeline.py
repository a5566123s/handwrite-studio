"""Compose styles, rebuild affected glyph occurrences, and render actual ASS previews."""


from copy import deepcopy

from decimal import Decimal
from functools import cached_property
from hashlib import sha256
from math import isfinite
from pathlib import Path
from threading import RLock
import json
import re
import shutil
import subprocess
from time import perf_counter
from urllib.parse import quote

from burn import burn, check_cancel, check_output, stage_fonts
from runtime import HERE, staging
import compose
import geometry_config
from ass_style import color, number

from glyph_sources import GOTHIC_DEFAULT

COLOR_FIELDS = {"primarycolour", "outlinecolour", "backcolour"}
EDITABLE = ("fontsize", "primarycolour", "outlinecolour", "backcolour", "outline", "shadow",
            "alignment", "marginl", "marginr", "marginv", "spacing", "scalex", "scaley")
FIXED = ("bold", "italic", "underline", "strikeout")
COLOR = re.compile(r"(?:&[Hh][0-9A-Fa-f]{1,8}&?|-?[0-9]{1,10})\Z")
SECTIONS = ("gold", "kage", "sweep")
GEOMETRY_LOCK = RLock()  # The frozen sweep exposes its parameters as module globals.


def ass_color(value):
    if not COLOR.fullmatch(value):
        raise ValueError("ASS 颜色应为 &HAABBGGRR 或十进制整数")
    alpha, bgr = color(value)
    return f"&H{alpha:02X}{bgr:06X}"


def style_value(field, value):
    value = str(value).strip()
    if field in COLOR_FIELDS:
        return ass_color(value)
    n = number(value)
    if field in {"alignment", "marginl", "marginr", "marginv"}:
        if not n.is_integer() or not (1 <= n <= 9 if field == "alignment" else n >= 0):
            raise ValueError(f"{field} 需要有效整数")
        return str(int(n))
    if field in {"fontsize", "scalex", "scaley"} and n <= 0 or field in {"outline", "shadow"} and n < 0:
        raise ValueError(f"{field} 超出范围")
    return format(Decimal(value), "f")


def configuration(settings, path):
    config = deepcopy(compose.DEFAULT)
    if set(settings) - set(SECTIONS):
        raise ValueError("不支持的配置项")
    for section, changes in settings.items():
        if set(changes) - config[section].keys():
            raise ValueError(f"{section} 含不支持的字段")
        for key, value in changes.items():
            if key == "color":
                config[section][key] = ass_color(str(value))
            else:
                n = number(value)
                if isinstance(config[section][key], int) and n.is_integer():
                    n = int(n)
                config[section][key] = n
    compose.save(path, config)
    return compose.load_config(path)


def gothic_parameters(settings):
    changes = settings.get("gothic", {})
    if not isinstance(changes, dict) or changes.keys() - GOTHIC_DEFAULT.keys():
        raise ValueError("不支持的哥特体参数")
    width = number(changes.get("kWidth", GOTHIC_DEFAULT["kWidth"]))
    if width <= 0:
        raise ValueError("哥特体笔宽 kWidth 须大于 0")
    return {"kWidth": width}


def style_configuration(settings, path):
    gothic = gothic_parameters(settings)
    return configuration({name: values for name, values in settings.items() if name != "gothic"}, path) | {"gothic": gothic}


def key_for(value):
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def window_overlaps(start, end, window):
    return window is None or start < window[1] and end > window[0]

class Pipeline:
    def __init__(self, source, work=HERE / ".studio", video=None, node="node"):
        self.source = Path(source).resolve()
        self.work = Path(work).resolve()
        self.video = Path(video).resolve() if video else None
        self.node = node
        self.url_prefix = ""
        self.work.mkdir(parents=True, exist_ok=True)
        self.media = self.work / "media"
        self.media.mkdir(exist_ok=True)
        self.exports = self.work / "exports"
        self.exports.mkdir(exist_ok=True)
        self.output = self.work / "output"
        self.lock = RLock()
        self.manual_lock = RLock()
        self.preview_locks = [RLock() for _ in range(16)]

    def snapshot(self):
        path = self.work / "manual.json"
        with self.manual_lock:
            if not path.is_file():
                return {}
            return {((r["glyphSource"], r["width"], r["variant"], r["char"]) if "glyphSource" in r
                     else (r["variant"], r["char"])): r for r in compose.read(path)}

    def commit(self, manual):
        temp = self.work / "manual.tmp"
        with self.manual_lock:
            compose.save(temp, list(manual.values()))
            temp.replace(self.work / "manual.json")

    def source_copy(self, changes, target):
        doc = self.read_source()
        changes = {name: fields for name, fields in changes.items() if fields}
        if not changes:
            return self.source, doc
        for name, fields in changes.items():
            if not self.editable_style(name) or name not in doc.styles or set(fields) - set(EDITABLE):
                raise ValueError(f"不支持的样式或字段：{name}")
            row = doc.styles[name]
            row.update({key: style_value(key, value) for key, value in fields.items()})
            doc.lines[doc.style_lines[name]] = doc.serialize("Style", doc.style_fields, row)
        compose.write(target, doc.lines)
        return target, doc

    @cached_property
    def video_clock(self):
        if self.video is None or not self.video.is_file():
            raise ValueError(f"请指定可读的本机预览视频：{self.video or '未指定'}")
        response = subprocess.check_output(["ffprobe", "-v", "error", "-protocol_whitelist", "file", "-select_streams", "v:0",
            "-show_entries", "packet=pts_time,duration_time,flags", "-of", "json", str(self.video)], timeout=30)
        packets = json.loads(response)["packets"]
        packets = [p for p in packets if "D" not in p.get("flags", "")]
        times = sorted(float(packet["pts_time"]) for packet in packets if "pts_time" in packet)
        if not times:
            raise ValueError("源视频没有可用的视频帧")
        return times, max(float(p["pts_time"]) + float(p.get("duration_time", .042)) for p in packets if "pts_time" in p)

    def preview(self, settings, start, end, size=540, still=False):
        from bisect import bisect_left, bisect_right

        if size not in (540, 720) or not all(isfinite(t) for t in (start, end)):
            raise ValueError("无效的预览尺寸或时间")
        if not still and start >= end:
            raise ValueError("预览结束时间必须大于开始时间")
        times, duration = self.video_clock
        if start >= duration or end < 0:
            raise ValueError("预览时间超出视频范围")
        start, end = max(0, start), min(end, duration)
        if still:
            first = max(0, bisect_right(times, start)-1)
            last = first + 1
        else:
            first, last = bisect_left(times, start), bisect_left(times, end)
            if first >= last:
                raise ValueError("所选区间内没有视频帧")
        start = times[first]
        end = times[last] if last < len(times) else duration
        ext = "png" if still else "mp4"
        begun = perf_counter()
        with staging(self.work) as folder:
            ass = self.compose_style(settings, folder, window=(start, end))
            fingerprint = sha256(ass.read_bytes()).hexdigest()
            video_key = None
            if self.video:
                stamp = self.video.stat()
                video_key = [str(self.video), stamp.st_mtime_ns, stamp.st_size]
            inputs = [fingerprint, video_key, first, last, size, ext]
            fonts = self.font_paths()
            if fonts:
                inputs.append([(str(path), path.stat().st_mtime_ns, path.stat().st_size) for path in fonts])
            cache_key = key_for(inputs)
            output = self.media / f"{cache_key}.{ext}"
            with self.preview_locks[int(cache_key[0], 16)]:
                cached = output.is_file()
                if not cached:
                    self.render_clip(folder, output, start, last-first, size, still)
            return dict(url=f"{self.url_prefix}/media/{output.name}", start=start, end=end, frames=last-first,
                        drop=0, cached=cached, seconds=round(perf_counter()-begun, 3))

    def render_clip(self, folder, output, start, frames, size, still):
        # Preserve source timestamps through libass, then reset the playable clip to zero.
        seek = max(0, start-.00025)
        width = 960 if size == 540 else 1280
        path = folder / output.name
        fonts_arg = stage_fonts(folder, self.font_paths())
        filters = (f"trim=start={seek:.6f},ass={compose.DRAW}{fonts_arg},"
                   f"scale={width}:{size}:force_original_aspect_ratio=decrease,"
                   f"pad={width}:{size}:(ow-iw)/2:(oh-ih)/2,setsar=1,setpts=PTS-STARTPTS")
        codec = ["-c:v", "png", "-update", "1"] if still else [
            "-c:v", "libx264", "-preset", "ultrafast", "-crf", "18", "-pix_fmt", "yuv420p", "-movflags", "+faststart"]
        if self.video:
            source = ["-ss", f"{seek:.6f}", "-threads", "4", "-protocol_whitelist", "file", "-i", str(self.video)]
        else:
            doc = self.read_source()
            w, h = (2 * max(1, round(value / 2)) for value in (doc.width, doc.height))
            source = ["-f", "lavfi", "-itsoffset", f"{start:.9f}", "-i", f"color=c=0x252830:s={w}x{h}:r=24000/1001"]
        command = ["ffmpeg", "-v", "error", "-nostdin", "-y", "-progress", "pipe:1", "-copyts", *source,
                   "-map", "0:v:0", "-filter_threads", "2",
                   "-vf", filters, "-an", "-fps_mode", "passthrough", "-frames:v", str(frames), *codec, str(path)]
        result = subprocess.run(command, cwd=folder, capture_output=True, text=True, encoding="utf8",
                                errors="replace", timeout=120)
        if result.returncode or not path.is_file():
            raise ValueError(result.stderr.strip() or "ffmpeg 未生成预览")
        progress = dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)
        if (int(progress["frame"]), int(progress.get("drop_frames", 0)),
                int(progress.get("dup_frames", 0))) != (frames, 0, 0):
            raise ValueError("ffmpeg 帧数与源视频所选区间不一致")
        path.replace(output)

    def export(self, settings, manual=None, progress=lambda _: None):
        manual = self.snapshot() if manual is None else manual
        inputs = [settings, list(manual.values()), sha256(self.source.read_bytes()).hexdigest()]
        if (extra := self.export_inputs()) is not None:
            inputs.append(extra)
        if settings.get("compact") is True:
            inputs.append("compact-gold-v2")
        elif settings.get("compact") == "light":
            inputs.append("light-draw-v1")
        elif settings.get("compact") == "fast":
            inputs.append("fast-draw-v1")
        elif settings.get("compact") == "paired":
            inputs.append("paired-draw-v1")
        export_id = key_for(inputs)
        folder = self.exports / export_id
        with self.lock:
            if not folder.is_dir():
                with staging(self.work) as directory:
                    stage = directory / "export"
                    stage.mkdir()
                    self.compose_style(settings, stage, manual, progress=progress)
                    stage.rename(folder)
        return {"url": f"{self.url_prefix}/exports/{export_id}/{compose.DRAW}",
                "sourceUrl": f"{self.url_prefix}/exports/{export_id}/source.ass" if (folder / "source.ass").is_file() else None}

    def burn_full(self, settings, video, manual, crf, preset, cancel, update, log):
        video = self.burn_video_path(video) if video else self.video
        if video is None or not video.is_file():
            raise ValueError(f"请指定可读的本机视频文件：{video or '未指定'}")
        name = video.stem + "_hardsub"
        mp4 = self.output / (name + ".mp4")
        sidecar = self.output / (name + ".ass")
        check_output(mp4, video, self.source)
        check_output(sidecar, video, self.source)

        def composing(message):
            check_cancel(cancel)
            update(message)

        composing("用当前配置生成 effect ASS")
        exported = self.export(settings, manual, composing)
        effect = self.work / exported["url"].removeprefix(self.url_prefix).lstrip("/")
        with staging(self.work) as folder:
            ass = folder / sidecar.name
            shutil.copyfile(effect, ass)
            result = burn(ass, video, folder / mp4.name, crf=crf, preset=preset, cancel=cancel, fonts=self.font_paths(),
                          progress=lambda stats: update("正在压制整片", progress=stats), log=log)
            check_cancel(cancel)
            self.output.mkdir(exist_ok=True)
            check_output(mp4, video, self.source)
            check_output(sidecar, video, self.source)
            previous = folder / "previous.ass"
            if sidecar.exists():
                shutil.copyfile(sidecar, previous)
            ass.replace(sidecar)
            try:
                (folder / mp4.name).replace(mp4)
            except OSError:
                if previous.exists():
                    previous.replace(sidecar)
                else:
                    sidecar.unlink()
                raise
        return dict(result, url=self.url_prefix + "/output/" + quote(mp4.name),
                    assUrl=self.url_prefix + "/output/" + quote(sidecar.name),
                    name=mp4.name, video=str(video), crf=crf, preset=preset)
