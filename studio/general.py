"""Analyze and compose single-line ASS lyrics using the existing Studio renderer."""

from collections import Counter
from dataclasses import dataclass, replace
from fractions import Fraction
from functools import cached_property, lru_cache
from itertools import groupby
import json
from math import ceil
from pathlib import Path
import re
import subprocess
from types import SimpleNamespace
import unicodedata

from pipeline import (EDITABLE, FIXED, GEOMETRY_LOCK, SECTIONS, Pipeline, compose, geometry_config,
                      gothic_parameters, key_for, style_configuration)
from runtime import LIBRARY, native_modules
from latin import PUNCTUATION
from ass_style import BLOCK, EVENT_FIELDS, Document, number, resolve

from glyph_sources import ANIMCJK, GOTHIC, GOTHIC_DEFAULT, MINCHO, NOTO, SOURCES, prepare_svg, svg_file
from static_fonts import keep_character, normalize_static, resolve_face, retained_text, strip_font_attachments, strip_font_tags

ROLES = ("static", "cn", "jp")
HAN = re.compile(r"[\u3005\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\U00020000-\U0002ffff\U00030000-\U000323af]")
KANA = re.compile(r"[\u3041-\u3096\u309d-\u309f\u30a1-\u30fa\u30fc-\u30ff\u31f0-\u31ff"
                  r"\uff66-\uff9d\U0001aff0-\U0001afff\U0001b000-\U0001b16f]")
KARAOKE = re.compile(r"\\(?:kf|ko|K|k)\s*\d+(?=\s*(?:\\|$))")
DRAW_X, DRAW_Y, DRAW_EM = 400, 500, 100


def variant_for(role, char, source=MINCHO):
    if char in PUNCTUATION or (char.isascii() and char.isalpha()):
        return "latin"
    if KANA.fullmatch(char):
        return "kana"
    variant = "-g" if role == "cn" else "default"
    if HAN.fullmatch(char) or (source == ANIMCJK and svg_file(variant, char)):
        return variant
    return None


def document(raw):
    charset = "utf-16" if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
    try:
        doc = Document(raw.decode(charset))
    except UnicodeError as exc:
        raise ValueError("ASS 需要 UTF-8 或带 BOM 的 UTF-16 编码") from exc
    except KeyError as exc:
        raise ValueError("ASS 缺少必要字段 " + str(exc.args[0])) from exc
    if not (doc.width > 0 and doc.height > 0 and doc.styles and hasattr(doc, "event_fields")):
        raise ValueError("需要带正值 PlayResX / PlayResY、V4+ 样式和 Events Format 的 ASS")
    return doc


@dataclass
class Lyric:
    event: object
    code: str
    role: str
    source: str
    start: int
    end: int
    tokens: list
    timing: str
    warnings: list

    @property
    def active(self):
        return bool(self.tokens) and not self.warnings and any(
            self.variant(*token) for token in self.tokens)

    def ink_source(self, char):
        return NOTO if self.variant(char) == "latin" else self.source

    def variant(self, char, start=None, end=None):
        if start is not None and start == end and (char.isascii() or char in PUNCTUATION):
            return None
        return variant_for(self.role, char, self.source)


def analyze(doc, roles, comments=False, source_for=lambda _: MINCHO):
    render = native_modules()[0].render
    karaoke = render.karaoke
    for event in doc.events:
        values = event.values
        style = values["style"].strip()
        role = roles.get(style, "static")
        source = source_for(style)
        text = values["text"]
        code = f"line-{event.line_index + 1}"
        start, end = (karaoke.cs(values[k].strip()) for k in ("start", "end"))
        has_k = any(KARAOKE.search(match[1]) for match in BLOCK.finditer(text))
        timing = "karaoke" if has_k else "equal"
        warnings, tokens = [], []
        if role != "static" and (event.kind == "dialogue" or comments):
            row = doc.styles[style]
            render_text = strip_font_tags(text)
            if re.search(r"\\[Nn]", BLOCK.sub("", text)):
                warnings.append("多行 / 换行")
            ignored = Counter()
            runs, alignment, _ = resolve(replace(event, values=values | {"text": render_text}), row, ignored)
            if ignored:
                warnings.append("不支持的标签 " + " / ".join("\\" + k for k in ignored))
            if not 1 <= alignment <= 9 or float(row["angle"]) or row["borderstyle"].strip() != "1":
                warnings.append("不支持的对齐、样式旋转或边框类型")
            try:
                tokens, _ = karaoke.windows(render_text, start, end)
                if end <= start or len(tokens) != len(runs) or any(
                        c != run[0] for (c, _, _), run in zip(tokens, runs)):
                    raise ValueError("无法对齐字窗")
            except ValueError:
                warnings.append("时间无效或 karaoke 窗口超出行长")
            if not warnings and any(variant_for(role, c, source) not in (None, "latin") and a == b for c, a, b in tokens):
                if any(variant_for(role, c, source) not in (None, "latin") and a >= end for c, a, _ in tokens):
                    warnings.append("零长度字窗位于行尾")
        yield Lyric(event, code, role, source, start, end, tokens, timing, warnings)


def ass_windows(lyrics):
    return {"rows": [
        dict(row=r.code, start=r.start, end=r.end, equal=r.timing == "equal",
             chars=[dict(char=c, window=[a, b], x=i, variant=r.variant(c, a, b))
                    for i, (c, a, b) in enumerate(r.tokens)])
        for r in lyrics if r.active]}


def em_width(widths, char):
    if ord(char) in widths:
        return widths[ord(char)]
    if unicodedata.combining(char) or unicodedata.category(char) == "Cf":
        return 0
    return 1 if unicodedata.east_asian_width(char) in ("F", "W") else .5


def layout(doc, lyrics, config, metrics):
    render = native_modules()[0].render
    active = [r for r in lyrics if r.active]
    rows = (
        (r.code, r.event.values["style"].strip(), r.event) for r in active)
    return compose.place_rows(doc, ass_windows(active), render.karaoke, rows,
                              lambda name, char: em_width(metrics[name], char), DRAW_EM)[0]


def gold_enabled(settings):
    value = settings.get("goldEnabled", True)
    if type(value) is not bool:
        raise ValueError("金色笔锋开关需要布尔值")
    return value


def outline_gradient_enabled(settings):
    value = settings.get("outlineGradient", False)
    if not isinstance(value, bool):
        raise ValueError("逐字描边渐变必须是布尔值")
    return value


def outline_colors(row):
    """Resolve once per full lyric so preview windows never restart the gradient."""
    colors = ("F0A57B", "B37CFF") if row.role == "jp" else ("FFE775", "E890F6")
    count = len(row.tokens)
    if len(colors) == count:
        return [int(c, 16) for c in colors]
    first, last = bytes.fromhex(colors[0]), bytes.fromhex(colors[-1])
    steps = max(1, count - 1)
    return [int.from_bytes(bytes(round((a * (steps - i) + b * i) / steps)
                                 for a, b in zip(first, last)), "big") for i in range(count)]


def text_event(doc, row, chars, item, colors=None):
    source = row.event.values
    s = item["style"]
    if colors:
        # Keep a single text run and its anchor for punctuation and preview fallbacks.
        chars = [rf"{{\3c&H{color:06X}&}}" + char for char, color in zip(chars, colors, strict=True)]
        s = replace(s, primary=(s.primary[0], 0xFFFFFF))
    text = "".join(chars).replace(" ", r"\h")
    tags = (rf"\an1\q2\pos({compose.fmt(item['x'])},{compose.fmt(item['y'])})"
            rf"\fs{compose.fmt(s.size)}\fscx{compose.fmt(s.scale_x)}\fscy{compose.fmt(s.scale_y)}"
            rf"\fsp{compose.fmt(s.spacing)}\b{int(s.bold)}\i{int(s.italic)}"
            rf"\bord{compose.fmt(s.outline)}\shad{compose.fmt(s.shadow)}"
            + compose.paint(1, s.primary) + compose.paint(3, s.outline_color) + compose.paint(4, s.back_color))
    if colors:
        tags += r"\blur3"
    return doc.serialize("Dialogue", doc.event_fields, dict(source, effect="hw-text:" + row.code,
                                                          text="{" + tags + "}" + text))


def generated_event(doc, lyric, line, item, config, outline=None, final=None):
    values = dict(zip(EVENT_FIELDS, line.partition(": ")[2].split(",", 9), strict=True))
    layer = int(values["layer"])
    if outline is not None and not layer:
        style = item["style"]
        item = dict(item, style=replace(style, primary=(style.primary[0], 0xFFFFFF),
                                       outline_color=(style.outline_color[0], outline)))
    values["text"] = compose.paint_event(values, item, config, layer, "source")
    if final and not layer and line.endswith("}"+final[0]):
        values["text"] = values["text"].split("}", 1)[0] + "}" + final[1]
    if outline is not None and not layer:
        values["text"] = values["text"].replace(r"\p5}", r"\blur3\p5}", 1)
    original = lyric.event.values
    # Keep the layer of the source row relative to untouched events.
    effect = values["effect"].partition(":")[0] + ":" + lyric.code
    return doc.serialize("Dialogue", doc.event_fields, dict(original, start=values["start"], end=values["end"],
                                                          text=values["text"], effect=effect))


def writing_duration(settings):
    value = settings.get("writingDurationMs")
    if value is not None and (type(value) is not int or value <= 0):
        raise ValueError("书写时长必须是正整数毫秒，关闭时请省略或传 null")
    return value


def trailing_marks(row):
    """Reserve the end of the line for punctuation after fast Latin lyrics."""
    i = len(row.tokens)
    while i and row.tokens[i-1][0] in "!?！？" and row.tokens[i-1][2] > row.tokens[i-1][1]:
        i -= 1
    count = len(row.tokens) - i
    if not i or not count or not row.tokens[i-1][0].isascii() or not row.tokens[i-1][0].isalpha():
        return None
    # Keep original onsets as lower bounds. Allow close marks to overlap.
    first = row.tokens[i][1]
    ideal = row.tokens[i-1][1] + 32
    boundary = max(first, min(ideal, row.end - 16 - 6 * (count - 1)))
    return i, boundary, min(6, max(0, (row.end - boundary - 1) // max(1, count - 1)))


def assemble(doc, lyrics, config, font_widths, window, animate, progress, pending, duration_ms=None,
             outline_gradient=False):
    placements = layout(doc, lyrics, config, font_widths)
    selected, output, ref = set(), [], []
    audit = []
    for row in lyrics:
        if not row.active or not (window is None or row.start / 100 < window[1] and row.end / 100 > window[0]):
            continue
        selected.add(row.event.line_index)
        _, positions = placements[row.code]
        colors = outline_colors(row) if outline_gradient else None
        glyphs, solids, golds, static = [], [], [], []
        tail = trailing_marks(row) if duration_ms is None else None
        ticks = enumerate(row.tokens)
        def static_char(char, start, end):
            return not row.variant(char, start, end) or (row.ink_source(char), row.variant(char), char) in pending

        for _, batch in groupby(ticks, lambda pair: static_char(*pair[1])):
            group = list(batch)
            if static_char(*group[0][1]):
                for _, run in groupby(group, key=lambda pair: positions[pair[0]]["style"]):
                    cells = list(run)
                    first = cells[0][0]
                    static.append(text_event(doc, row, [cell[1][0] for cell in cells], positions[first],
                                             colors[first:first + len(cells)] if colors else None))
                continue
            for index, (char, start, end) in group:
                original_start = start
                if tail and index >= tail[0]:
                    start = max(start, tail[1] + tail[2] * (index - tail[0]))
                if window is not None and start / 100 >= window[1]:
                    continue
                progress(f"生成 {row.code} · {char}")
                # Layout and the source audit keep the karaoke clock. Only the sweep
                # gets a different end, including for concurrent glyphs on one row.
                write_end = end
                if duration_ms is None and row.variant(char) == "latin":
                    minimum = 16 if char in PUNCTUATION else 32
                    write_end = min(row.end, max(end, start + minimum))
                    if tail and index < tail[0]:
                        write_end = min(write_end, tail[1])
                if duration_ms is not None:
                    end_ms = min(start * 10 + duration_ms, row.end * 10)
                    write_end = Fraction(end_ms, 10)
                lines, refs, metrics = animate(row, char, start, write_end)
                if duration_ms is not None or write_end != end or start != original_start:
                    metrics = dict(metrics, animationWindowMs=[start * 10, int(write_end * 10)])
                item = positions[index]
                outline = colors[index] if colors else None
                final = None
                if row.ink_source(char) == NOTO and refs:
                    from noto import final_path
                    final = (refs[0].split("}", 1)[1],
                             final_path(row.variant(char), char, item["sx"] * DRAW_EM, item["sy"] * DRAW_EM))
                for line in lines:
                    (golds if line.startswith("Dialogue: 1,") else solids).append(
                        generated_event(doc, row, line, item, config, outline, final))
                ref.extend(generated_event(doc, row, line, item, config, outline, final) for line in refs)
                if "bounds" in metrics:
                    left, top, right, bottom = metrics["bounds"]
                    metrics = dict(metrics, bounds=[
                        item["x"] + (left - DRAW_X) * item["sx"], item["y"] + (top - DRAW_Y) * item["sy"],
                        item["x"] + (right - DRAW_X) * item["sx"], item["y"] + (bottom - DRAW_Y) * item["sy"]])
                glyphs.append(dict(metrics, char=char, window=[original_start, end], variant=row.variant(char),
                                   x=item["x"], y=item["y"]))
        output.extend(solids + static + golds)
        ref.extend(static)
        audit.append(dict(row=row.code, start=row.start, end=row.end, equal=row.timing == "equal", chars=glyphs))

    def insert(lines):
        result = [re.sub(r"(?i)^(\s*)dialogue(?=\s*:)", r"\1Comment", line) if i in selected else line
                  for i, line in enumerate(doc.lines)]
        result[doc.event_end:doc.event_end] = lines
        return strip_font_attachments(result)
    timeline = {"rows": audit, "events": len(output)}
    if duration_ms is not None:
        timeline["writingDurationMs"] = duration_ms
    return insert(output), insert(ref), timeline


class GeneralPipeline(Pipeline):
    def __init__(self, source, work, *, video=None, node="node", roles=None, comments=False,
                 fonts=None, glyph_sources=None, asset_root=None, library_root=None, url_prefix=""):
        super().__init__(source, work, video=video, node=node)
        from prepare_glyphs import WorkingLibrary

        self.asset_root = Path(asset_root or self.source.parent)
        self.video = Path(video).resolve() if video else None
        self.library = WorkingLibrary(self.work / "glyphs", library_root, node)
        self.roles = roles or {}
        self.comments = comments
        self.fonts = fonts or {}
        self.glyph_sources = glyph_sources or {"default": MINCHO, "styles": {}}
        self.url_prefix = url_prefix

    @cached_property
    def doc(self):
        return document(self.source.read_bytes())

    def read_source(self):
        return document(self.source.read_bytes())


    @cached_property
    def lyrics(self):
        return list(analyze(self.doc, self.roles, self.comments, self.source_for))

    def source_for(self, style):
        return self.glyph_sources["styles"].get(style, self.glyph_sources["default"])

    def rendered_style(self, name):
        name = name.strip()
        if name in self.doc.styles:
            return name
        return next((key for key in self.doc.styles if key.casefold() == name.casefold()),
                    "Default" if "Default" in self.doc.styles else next(iter(self.doc.styles)))

    @cached_property
    def static_faces(self):
        characters, kana = {}, set()
        for row in self.lyrics:
            values = row.event.values
            name = self.rendered_style(values["style"])
            if row.active:
                runs = [(name, "".join(c for c, a, b in row.tokens if not row.variant(c, a, b)))]
            elif row.event.kind == "dialogue":
                runs = retained_text(values["text"], name, self.doc.styles)
            else:
                continue
            for style, text in runs:
                text = normalize_static(text)
                if any(KANA.fullmatch(char) for char in text):
                    kana.add(style)
                characters.setdefault(style, set()).update(
                    ord(c) for c in text if keep_character(c))
        faces = {}
        for name, row in self.doc.styles.items():
            region = self.roles.get(name)
            if region not in ("cn", "jp"):
                region = "jp" if name in kana or row["fontname"].endswith(" JP") else "cn"
            try:
                faces[name] = resolve_face(self.source_for(name), region, row["fontname"], characters.get(name, set()))
            except (OSError, ValueError) as exc:
                faces[name] = str(exc)
        return faces

    @cached_property
    def sample_step(self):
        if self.video and self.video.is_file():
            result = subprocess.check_output(
                ["ffprobe", "-v", "error", "-protocol_whitelist", "file", "-select_streams", "V:0", "-show_entries", "stream=avg_frame_rate",
                 "-of", "csv=p=0", str(self.video)], text=True, timeout=30).strip()
            rate = Fraction(result) if result and result != "0/0" else 0
            if rate > 0:
                return max(Fraction(1), 100 / rate)
        return Fraction(1001, 240)

    @cached_property
    def video_clock(self):
        if self.video:
            return super().video_clock
        step = float(self.sample_step) / 100
        end = max((r.end for r in self.lyrics), default=0) / 100
        count = max(1, ceil((end + .25) / step))
        return [n * step for n in range(count)], count * step

    def source_state(self):
        selection = {r.event.line_index: r.code for r in self.lyrics if r.active}
        events = [dict(r.event.values, style=r.event.values["style"].strip(), kind=r.event.kind,
                       row=selection.get(r.event.line_index), fromSec=r.start / 100, toSec=r.end / 100,
                       timing=r.timing, warnings=r.warnings) for r in self.lyrics]
        duration = max((r.end for r in self.lyrics), default=0) / 100
        if self.video and self.video.is_file():
            duration = self.video_clock[1]
        return dict(videoDuration=duration, source=str(self.source), video=str(self.video) if self.video else None,
                    styles=self.doc.styles, config={k: compose.DEFAULT[k] for k in SECTIONS} | {"gothic": GOTHIC_DEFAULT}, editable=EDITABLE,
                    fixed=FIXED, events=events, roles=self.roles, animateComments=self.comments, fonts=self.fonts,
                    glyphSources=self.glyph_sources, glyphSourceLabels=SOURCES,
                    staticFonts={k: face[1] for k, face in self.static_faces.items()
                                                       if not isinstance(face, str)},
                    fontWarnings={k: f"{k} · {face}" for k, face in self.static_faces.items()
                                                         if isinstance(face, str)},
                    canLegacy=False, canToggleGold=True, timingCounts=dict(Counter(r.timing for r in self.lyrics)),
                    dialogueCount=sum(r.event.kind == "dialogue" for r in self.lyrics))

    def required(self):
        return {(r.ink_source(char), variant, char) for r in self.lyrics if r.active for char, a, b in r.tokens
                if (variant := r.variant(char, a, b))}

    @lru_cache(maxsize=8)
    def gothic_library(self, width):
        from prepare_glyphs import GothicLibrary
        return GothicLibrary(self.work / "glyphs-gothic" / key_for(width), self.library, width)

    def library_for(self, source, settings):
        if source == GOTHIC:
            return self.gothic_library(gothic_parameters(settings.get("config", {}))["kWidth"])
        if source == MINCHO:
            return self.library
        raise ValueError("仅 KAGE 字形可以手修")

    def manual_for(self, source, settings, manual):
        if source == MINCHO:
            return {key: entry for key, entry in manual.items() if len(key) == 2}
        width = gothic_parameters(settings.get("config", {}))["kWidth"]
        return {key[2:]: entry for key, entry in manual.items() if key[:2] == (source, width)}

    @lru_cache(maxsize=512)
    def local_glyph(self, source, variant, char, sweep):
        with GEOMETRY_LOCK:
            render = native_modules()[0].render
            sampler = render.stock_sample
            try:
                config = compose.DEFAULT | {"sweep": json.loads(sweep)}
                geometry_config.apply_parameters(render, config)
                if source == NOTO:
                    from noto import prepare_noto
                    return prepare_noto(variant, char, sweep)
                return prepare_svg(variant, char)
            finally:
                geometry_config.apply_parameters(render, compose.DEFAULT)
                render.stock_sample = sampler

    def preparation(self, settings=None, manual=None):
        settings = settings or {}
        manual = self.snapshot() if manual is None else manual
        sweep = compose.DEFAULT["sweep"] | settings.get("config", {}).get("sweep", {})
        sweep = json.dumps({k: number(v) if k not in ("sides", "max_fit_passes") else int(number(v))
                            for k, v in sweep.items()}, sort_keys=True)
        libraries = {}
        entries = []
        for source, variant, char in sorted(self.required()):
            if source not in (ANIMCJK, NOTO):
                if source not in libraries:
                    libraries[source] = self.library_for(source, settings), self.manual_for(source, settings, manual)
                library, edits = libraries[source]
                item = library.status(variant, char, edits)
                entries.append(item | {"source": source})
                continue
            item = dict(char=char, variant=variant, source=source, editable=False, ready=False, errors=[])
            try:
                _, audit = self.local_glyph(source, variant, char, sweep)
                item.update(status="noto" if source == NOTO else "svg", ready=True, audit=audit)
            except (AssertionError, IndexError, KeyError, OSError, ValueError) as exc:
                item.update(status="noto_failed" if source == NOTO else "svg_failed", errors=[str(exc) or "AnimCJK 扫掠覆盖未通过"])
            entries.append(item)
        return entries

    def fetch(self, progress, network=True, settings=None, only=None):
        with self.lock:
            for item in self.preparation(settings):
                if item["ready"] or item["source"] in (ANIMCJK, NOTO) or (only and item["source"] != only):
                    continue
                variant, char = item["variant"], item["char"]
                progress(f"准备字形 {variant} · {char}")
                self.library_for(item["source"], settings or {}).prepare(variant, char, network)
            return self.preparation(settings)

    def affected(self, variant, char, source=MINCHO):
        return [r.code for r in self.lyrics if r.active and r.source == source and any(
            c == char and r.variant(c) == variant for c, _, _ in r.tokens)]

    def first_ink_time(self, variant, char, source=MINCHO):
        return next(((a + b) / 200 for r in sorted(self.lyrics, key=lambda row: row.start) if r.active
                     for c, a, b in r.tokens if r.source == source and c == char and r.variant(c) == variant), None)

    def export_inputs(self):
        faces = {name: face if isinstance(face, str) else
                 (face[1], face[0].name, face[0].stat().st_mtime_ns) for name, face in self.static_faces.items()}
        inputs = self.roles, self.comments, self.glyph_sources, str(self.sample_step), faces
        if any(v == "latin" for _, v, _ in self.required()):
            return (*inputs, "latin-v4")
        return inputs

    def compose_style(self, settings, folder, manual=None, window=None, progress=lambda _: None):
        if settings.get("mode", "source") != "source":
            raise ValueError("该工程使用通用样式继承")
        duration_ms = writing_duration(settings)
        gradient = outline_gradient_enabled(settings)
        gold = gold_enabled(settings)
        _, doc = self.source_copy(settings.get("styles", {}), folder / "source.ass")
        config = style_configuration(settings.get("config", {}), folder / "config.json")
        manual = self.snapshot() if manual is None else manual
        pending = {(item["source"], item["variant"], item["char"]) for item in self.preparation(
            {"config": {k: config[k] for k in ("gothic", "sweep")}}, manual) if not item["ready"]}
        if pending and window is None:
            raise ValueError("请先准备字形：" + "、".join(f"{c} ({SOURCES[s]} / {v})" for s, v, c in sorted(pending)))
        widths = {}
        for name, row in doc.styles.items():
            face = self.static_faces[name]
            if isinstance(face, str):
                raise ValueError(f"{name}：{face}")
            _, row["fontname"], widths[name] = face
            doc.lines[doc.style_lines[name]] = doc.serialize("Style", doc.style_fields, row)
        lyrics = list(analyze(doc, self.roles, self.comments, self.source_for))
        for lyric in lyrics:
            event = lyric.event
            if event.kind == "dialogue" and not lyric.active:
                event.values["text"] = strip_font_tags(event.values["text"])
                event.values["style"] = self.rendered_style(event.values["style"])
                doc.lines[event.line_index] = doc.serialize("Dialogue", doc.event_fields, event.values)
            if window and lyric.active and lyric.start / 100 < window[1] and lyric.end / 100 > window[0]:
                name = event.values["style"].strip()
                absent = {char for char, _, _ in lyric.tokens
                          if (lyric.ink_source(char), lyric.variant(char), char) in pending and ord(char) not in widths[name]}
                if absent:
                    raise ValueError(f"{name}：这些待处理字缺少开源预览字形 " + "".join(sorted(absent)))
        with GEOMETRY_LOCK:
            render = native_modules()[0].render
            original_sampler = render.stock_sample
            try:
                geometry_config.apply_parameters(render, config)
                drawing, reference, audit = assemble(doc, lyrics, config, widths, window,
                    self.animator(config, manual, gold), progress, pending, duration_ms, gradient)
            finally:
                geometry_config.apply_parameters(render, compose.DEFAULT)
                render.stock_sample = original_sampler
        if settings.get("compact") in ("light", "fast", "paired"):
            from light_draw import light_lines
            progress("预裁剪金带并简化动态轮廓" if gold else "简化动态轮廓")
            drawing = light_lines(drawing, doc, fast=settings["compact"] in ("fast", "paired"),
                                  paired=settings["compact"] == "paired")
            if settings["compact"] == "paired":
                from paired_draw import paired_lines
                before = len(drawing)
                drawing = paired_lines(drawing, doc)
                audit["pairedGold"] = before - len(drawing)
                audit["events"] -= audit["pairedGold"]
        elif gold and settings.get("compact") is True:
            from compact_gold import verified_lines
            progress("逐条核对金带蒙版")
            drawing = verified_lines(drawing, folder, doc, preview=window is not None)
        compose.write(folder / compose.DRAW, drawing)
        if window is None:
            compose.write(folder / compose.REF, reference)
            compose.save(folder / "frames/timeline.json", audit)
        return folder / compose.DRAW

    def editable_style(self, name):
        return self.roles.get(name, "static") != "static"

    def font_paths(self):
        return tuple(sorted({face[0] for face in self.static_faces.values() if not isinstance(face, str)}))

    def burn_video_path(self, video):
        return (self.asset_root / Path(video).expanduser()).resolve()

    def check_glyph(self, variant, char, glyph, config, source=MINCHO):
        render = native_modules()[0].render
        sampler = render.stock_sample
        try:
            geometry_config.apply_parameters(render, config)
            self.prepared_glyph(source, variant, char, json.dumps({k: config[k] for k in ("kage", "gothic", "sweep")}, sort_keys=True),
                                json.dumps(glyph, ensure_ascii=False, sort_keys=True))
        except (AssertionError, KeyError, ValueError) as exc:
            raise ValueError(f"「{char}」无法按当前参数重建：{exc or '原生轮廓校验未通过'}") from exc
        finally:
            geometry_config.apply_parameters(render, compose.DEFAULT)
            render.stock_sample = sampler

    @lru_cache(maxsize=128)
    def prepared_glyph(self, source, variant, char, parameters, override):
        config = json.loads(parameters)
        native = native_modules()[0]
        if source == NOTO:
            from noto import prepare_noto
            return prepare_noto(variant, char, json.dumps(config["sweep"], sort_keys=True))[0]
        if source == ANIMCJK:
            return prepare_svg(variant, char)[0]
        library = self.library_for(source, {"config": config})
        base = json.loads(override) if override else library.base(variant, char)
        if source == GOTHIC:
            outline = library.native_outline(variant, char, config["gothic"])
        elif library.record(variant, char) is not None:
            outline = self.library.native_outline(variant, char, config["kage"])
        elif self.library.root == LIBRARY:
            outline = library.native_outline(variant, char, config["kage"])
        else:
            if config["kage"] != compose.DEFAULT["kage"]:
                raise ValueError("外部字库轮廓不支持调整 KAGE 原生笔宽")
            return native.render.prepare_glyph(base)
        return native.render.prepare_glyph(native.native_glyph(base, outline))

    def animator(self, config, manual, gold=True):
        parameters = json.dumps({k: config[k] for k in ("kage", "gothic", "sweep")}, sort_keys=True)
        edits = {source: self.manual_for(source, {"config": config}, manual) for source in (MINCHO, GOTHIC)}
        trail = config["gold"]["trail_ms"] / 1000, config["gold"]["max_arc_fraction"]

        # A zero trail leaves every body sweep intact and keys a separate cached occurrence.
        if not gold:
            trail = (0., 0.)

        def animate(row, char, start, end):
            variant = row.variant(char)
            source = row.ink_source(char)
            try:
                record = edits.get(source, {}).get((variant, char))
                override = json.dumps(record["glyph"], ensure_ascii=False, sort_keys=True) if record else ""
                lines, refs, audit = self.swept_occurrence(source, variant, char, (row.start, row.end, start, end),
                                                           parameters, trail, override)
                return lines, refs, dict(audit, glyphSource=source)
            except (AssertionError, KeyError, ValueError) as exc:
                raise ValueError(f"{row.code}「{char}」扫掠失败：{exc or '原生轮廓校验未通过'}") from exc
        return animate

    @lru_cache(maxsize=192)
    def swept_occurrence(self, source, variant, char, times, parameters, trail, override):
        row_start, row_end, start, end = times
        render = native_modules()[0].render
        step = self.sample_step
        frame = lambda cs: ceil(cs / step)
        row = SimpleNamespace(style="glyph", code="glyph", lo=row_start, hi=row_end)
        glyph = self.prepared_glyph(source, variant, char, parameters, override)
        if frame(end) - frame(start) < 2:
            path = render.drawing(render.transform(glyph.final, DRAW_EM))
            events = [render.event(row, start, row_end, DRAW_X, DRAW_Y, None, path, 0)]
            refs = [render.event(row, row_start, row_end, DRAW_X, DRAW_Y, None, path, 0, effect="hw-ref:glyph")]
            return events, refs, {"shortWindow": True}
        # Bind a project clock and coordinate system to the existing KAGE sweep.
        clock = SimpleNamespace(b=SimpleNamespace(floor_cs=lambda index: int(index * step),
                                                  TRAIL=trail[0], TRAIL_FRACTION=trail[1]))
        events, refs = [], []
        audit = render.animate_char(row, char, glyph, start, end, DRAW_X, events, refs, set(),
                                    DRAW_EM, DRAW_Y, step, frame, clock)
        return events, refs, audit
