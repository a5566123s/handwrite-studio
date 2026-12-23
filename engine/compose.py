import argparse
from collections import Counter
from functools import lru_cache
import json
from pathlib import Path
import re
import sys

from fontTools.ttLib import TTFont

from ass_style import Document, color, origin, resolve
ROOT=Path(__file__).resolve().parent
DEFAULT = json.loads((ROOT / "config.json").read_bytes())
# Normalization scales of the archived ASS drawings, independent of the output style.
DRAW = "effect_bilingual.ass"
REF = "frames/reference.ass"
POS = re.compile(r"\\pos\(([^,]+),([^)]*)\)")
CLIP = re.compile(r"\\clip\(5,([^)]*)\)")
PAIR = re.compile(r"(-?\d+) (-?\d+)")



def read(path):
    return json.loads(path.read_bytes())


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2)+"\n", "utf8")


def ass(path):
    return Document(path.read_text("utf-8-sig"))


def write(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(rows)+"\n", "utf-8-sig")


def load_config(path):
    result = read(path)
    if not all(set(result[k]) == set(DEFAULT[k]) for k in DEFAULT):
        raise ValueError("Config sections must match config.json")
    if result["unwritten"] != DEFAULT["unwritten"]:
        raise ValueError("SecondaryColour is reserved; unwritten ink is always hidden")
    gold, sweep, kage = (result[k] for k in ("gold", "sweep", "kage"))
    if not (gold["trail_ms"] > 0 and 0 < gold["max_arc_fraction"] <= 1
            and sweep["step"] > 0 and isinstance(sweep["sides"], int) and sweep["sides"] >= 12
            and isinstance(sweep["max_fit_passes"], int) and sweep["max_fit_passes"] >= 1
            and sweep["fit_margin"] > 1 and all(v > 0 for v in kage.values())):
        raise ValueError("Invalid gold, sweep or KAGE setting")
    return result


def place_rows(doc, timeline, karaoke, rows, em_advance, original_size):
    frozen = {row["row"]: row for row in timeline["rows"]}
    layouts, ignored = {}, Counter()
    for code, name, event in rows:
        if code not in frozen:
            raise ValueError(f"No geometry cache entry for {code}")
        row = frozen[code]
        start, end = (karaoke.cs(event.values[key]) for key in ("start", "end"))
        tokens, _ = karaoke.windows(event.values["text"], start, end)
        if (start, end) != (row["start"], row["end"]) or tokens != [
                (c["char"], *c["window"]) for c in row["chars"]]:
            raise ValueError(f"{code}: text or karaoke timing differs from the timeline")
        source_style = doc.styles[name]
        runs, alignment, position = resolve(event, source_style, ignored)
        assert [c for c, _ in runs] == [c["char"] for c in row["chars"]], code
        margins = tuple(int(event.values[key]) or int(source_style[key])
                        for key in ("marginl", "marginr", "marginv"))
        widths = [em_advance(name, ch)*s.size*s.scale_x/100 for ch, s in runs]
        gaps = [s.spacing*s.scale_x/100 for _, s in runs[:-1]] + [0]
        line_width = sum(widths)+sum(gaps)
        height = max(s.size*s.scale_y/100 for _, s in runs)
        x, y = origin(alignment, position, margins, (doc.width,doc.height), (line_width,height))
        placements = []
        for (_, s), adv, gap in zip(runs, widths, gaps, strict=True):
            placements.append(dict(x=x, y=y, sx=s.size*s.scale_x/(100*original_size),
                                   sy=s.size*s.scale_y/(100*original_size), font_size=s.size, style=s))
            x += adv+gap
        layouts[code] = (event, {c["x"]: p for c,p in zip(row["chars"],placements,strict=True)})
    if set(layouts) != set(frozen):
        raise ValueError("Layout and timing rows differ")
    return layouts, ignored

def fmt(value):
    return f"{value:.5f}".rstrip("0").rstrip(".")

def paint(channel, value):
    alpha, bgr = value
    return rf"\{channel}c&H{bgr:06X}&\{channel}a&H{alpha:02X}&"

def map_path(path, sx, sy, dx=0, dy=0):
    if (sx, sy, dx, dy) == (1,1,0,0):
        return path
    return PAIR.sub(lambda m: f"{round(int(m[1])*sx+16*dx)} {round(int(m[2])*sy+16*dy)}", path)

def paint_event(values, item, config, layer, mode):
    tags, vector = values["text"].split("}", 1)
    old_x, old_y = map(float, POS.search(tags).groups())
    x,y,sx,sy = (item[k] for k in ("x","y","sx","sy"))
    gold = color(config["gold"]["color"])
    s = item["style"]
    # The whole-line anchor was already resolved. Each drawing now uses
    # a top-left ASS anchor with baseline-relative drawing coordinates.
    alpha_hidden = r"\alpha&HFF&" if r"\alpha&HFF&" in tags else ""
    clip = CLIP.search(tags)
    tags = rf"{{\an7\pos({fmt(x)},{fmt(y)})\fscx100\fscy100\frz0\b0\i0\u0\s0"
    if layer:
        tags += r"\bord0\shad0" + paint(1,(max(s.primary[0],gold[0]),gold[1]))
        if clip:
            path = map_path(clip[1],sx,sy,x-old_x*sx,y-old_y*sy)
            tags += rf"\clip(5,{path})"
    else:
        tags += rf"\bord{fmt(s.outline)}\shad{fmt(s.shadow)}"
        tags += paint(1,s.primary)+paint(3,s.outline_color)+paint(4,s.back_color)
    tags += alpha_hidden+r"\p5"
    return tags+"}"+map_path(vector,sx,sy)
