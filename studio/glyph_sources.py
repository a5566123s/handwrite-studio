"""Project animation choices and the direct AnimCJK adapter."""

from functools import lru_cache
import re
from types import FunctionType
from xml.etree import ElementTree as ET

from shapely import affinity, union_all
from shapely.geometry import mapping

from runtime import PROJECT, native_modules

MINCHO, GOTHIC, ANIMCJK = "mincho", "gothic", "animcjk"
NOTO = "noto"
SOURCES = {MINCHO: "KAGE 明朝", GOTHIC: "KAGE ゴシック", ANIMCJK: "AnimCJK 楷体", NOTO: "Noto 黑体（实验）"}
GOTHIC_DEFAULT = {"kWidth": 5}
DATA = PROJECT / "assets" / "animcjk"
SVG = "{http://www.w3.org/2000/svg}"


def source_selection(value, styles):
    if not isinstance(value, dict) or set(value) - {"default", "styles"}:
        raise ValueError("动画字形需要全局默认值和按样式覆盖")
    default = value.get("default", MINCHO)
    overrides = value.get("styles", {})
    if (not isinstance(default, str) or default not in SOURCES or not isinstance(overrides, dict)
            or set(overrides) - set(styles) or any(not isinstance(s, str) or s not in SOURCES for s in overrides.values())):
        raise ValueError("动画字形来源或样式名无效")
    return {"default": default, "styles": overrides}


@lru_cache(maxsize=2048)
def svg_file(variant, char):
    folders = {"-g": ("svgsZhHans", "svgsJaKana"), "default": ("svgsJa", "svgsJaKana"),
               "kana": ("svgsJaKana",)}
    return next((path for folder in folders[variant]
                 if (path := DATA / folder / f"{ord(char)}.svg").is_file()), None)


@lru_cache(maxsize=256)
def svg_record(variant, char):
    native_modules()
    from normalize import measure

    path = svg_file(variant, char)
    if path is None:
        raise ValueError("AnimCJK 对应区域没有这个字符")
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError as exc:
        raise ValueError("AnimCJK SVG 无法解析") from exc
    animated = [el for el in root.iter(SVG + "path") if el.get("clip-path")]
    parts = []
    for el in animated:
        clip = re.fullmatch(r"url\(#z\d+c(\d+)[a-z]*\)", el.get("clip-path"))
        delay = re.search(r"--d:\s*([\d.]+)", el.get("style", ""))
        if not clip or not delay:
            raise ValueError("AnimCJK 笔序标记无效")
        parts.append((float(delay[1]), int(clip[1])))
    ids = {el.get("id") for el in root.iter(SVG + "path") if el.get("id")}
    clips = {el.get("id"): next(iter(el), None) for el in root.iter(SVG + "clipPath")}
    used = [clips[el.get("clip-path")[5:-1]] for el in animated]
    if any(use is None for use in used):
        raise ValueError("AnimCJK 缺少裁切轮廓")
    references = [(use.get("href") or use.get("{http://www.w3.org/1999/xlink}href") or "")[1:]
                  for use in used]
    parts.sort(key=lambda part: part[0])
    numbers = list(dict.fromkeys(n for _, n in parts))
    if numbers != list(range(1, len(numbers) + 1)) or not numbers or len(ids) != len(parts) or ids != set(references):
        raise ValueError("AnimCJK 原图的轮廓、轨迹或笔数不一致")
    source = measure.load_svg(path)
    scale = 200 / 256
    full = affinity.scale(source["shape"], scale, scale, origin=(0, 0))
    strokes = {n: dict(referenceStroke=n, parts=[], lifts=[]) for n in numbers}
    outlines = []
    # AnimCJK uses the same logical stroke number for simultaneous clipped parts.
    for i, ((_, number), item) in enumerate(zip(parts, source["strokes"], strict=True), 1):
        outline = affinity.scale(item["shape"], scale, scale, origin=(0, 0))
        line = affinity.scale(item["path"], scale, scale, origin=(0, 0))
        outlines.append(outline)
        strokes[number]["parts"].append(dict(sourceUnits=[i], outline=mapping(outline), polyline=list(line.coords)))
    coverage = full.intersection(union_all(outlines)).area / full.area
    if coverage < 1 - 1e-10 or full.symmetric_difference(union_all(outlines)).area > 1e-8:
        raise ValueError(f"AnimCJK 墨迹覆盖率 {coverage:.6f}")
    return dict(character=char, group=ANIMCJK, fullOutline=None, strokes=list(strokes.values())), full, {
        "source": path.relative_to(DATA).as_posix(), "strokeCount": len(strokes), "svgPathCount": len(animated),
        "coverage": coverage,
    }


def prepare_svg(variant, char):
    record, full, audit = svg_record(variant, char)
    prepare = native_modules()[0].render.prepare_glyph
    bound = FunctionType(prepare.__code__, dict(prepare.__globals__, ink=lambda _: full))
    return bound(record), audit
