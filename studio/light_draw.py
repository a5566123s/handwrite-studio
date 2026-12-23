"""Optional lightweight ASS drawings for Studio's generated events."""
from functools import lru_cache
from math import ceil, floor
import re

import numpy as np
import shapely as sh

from compact_gold import _CLIP, _PATH, _POS, _rings


@lru_cache(maxsize=384)
def _ink(path):
    """Build filled faces using the nonzero winding rule, including overlaps."""
    rings = [r for r in _rings(path) if len(r) >= 3]
    polygons = [sh.Polygon(r) for r in rings]
    if len(polygons) == 1 and polygons[0].is_valid:
        return polygons[0]
    edges = sh.union_all([p.boundary for p in polygons])
    faces = sh.get_parts(sh.polygonize([edges]))
    if not len(faces):
        return sh.Polygon()
    a, b = np.concatenate(rings).T
    c, d = np.concatenate([np.roll(r, -1, axis=0) for r in rings]).T
    def filled(face):
        x, y = face.representative_point().coords[0]
        cross = (c - a) * (y - b) - (d - b) * (x - a)
        up = np.count_nonzero((b <= y) & (y < d) & (cross > 0))
        down = np.count_nonzero((d <= y) & (y < b) & (cross < 0))
        return up != down
    return sh.union_all([face for face in faces if filled(face)])


def _encode(points):
    pairs = ["%d %d" % tuple(p) for p in points]
    return "m " + pairs[0] + " l " + " ".join(pairs[1:])


def _cut(tags, path, clip, pos):
    offset = np.array(pos.groups(), dtype=float) * 16
    shape = _ink(path)
    mask = sh.transform(_ink(clip[1]), lambda xy: xy - offset)
    if mask.covers(shape):
        return tags.replace(clip[0], ""), path
    result = sh.orient_polygons(shape.intersection(mask))
    paths = []
    for polygon in sh.get_parts(result):
        if polygon.geom_type != 'Polygon' or polygon.is_empty:
            continue
        for ring in [polygon.exterior, *polygon.interiors]:
            points = np.rint(ring.coords[:-1]).astype(int)
            points = points[np.any(points != np.roll(points, 1, axis=0), axis=1)]
            if len(points) >= 3:
                paths.append(_encode(points))
    if not paths:
        return tags, path
    return tags.replace(clip[0], ""), " ".join(paths)


@lru_cache(maxsize=512)
def _simplify(path, tolerance):
    output = []
    for ring in _rings(path):
        if len(ring) > 3:
            shape = sh.Polygon(ring)
            if shape.is_valid:
                short = shape.simplify(tolerance, preserve_topology=True)
                if (not short.is_empty and short.geom_type == "Polygon"
                        and short.exterior.is_ccw == shape.exterior.is_ccw):
                    ring = np.asarray(short.exterior.coords[:-1], dtype=int)
        output.append(_encode(ring))
    return " ".join(output)


def _inherited(style):
    """Only elide exact matches to serialized source style defaults."""
    defaults = set()
    for key, tag, value in (("scalex", "fscx", "100"), ("scaley", "fscy", "100"),
                            ("angle", "frz", "0"), ("bold", "b", "0"),
                            ("italic", "i", "0"), ("underline", "u", "0"),
                            ("strikeout", "s", "0")):
        if style.get(key) == value:
            defaults.add("\\" + tag + value)
    if style.get("borderstyle") == "1":
        for key, tag in (("outline", "bord"), ("shadow", "shad")):
            value = style.get(key, "")
            if re.fullmatch(r"\d+(?:\.\d+)?", value):
                defaults.add("\\" + tag + value)
    for channel, key in [(1, "primarycolour"), (3, "outlinecolour"), (4, "backcolour")]:
        color = style.get(key, "").upper()
        if re.fullmatch(r"&H[0-9A-F]{8}", color):
            defaults.update((rf"\{channel}c&H{color[4:]}&", rf"\{channel}a&H{color[2:4]}&"))
    return defaults


_STROKE = re.compile(r"\\bord(\d+(?:\.\d+)?)\\shad(\d+(?:\.\d+)?)")
_DRAW_PREFIX = re.compile(r"^\{\\an7\\pos\([^)]+\)\\fscx100\\fscy100\\frz0\\b0\\i0\\u0\\s0")


def _limit_blend(tags, path, pos, *, guard=0.125):
    """Clip libass bitmap padding, not the visible fill, outline or shadow."""
    stroke = _STROKE.search(tags)
    if not stroke or not _DRAW_PREFIX.match(tags) or r"\clip(" in tags:
        return ""
    # Only the inherited Studio writer emits this untransformed p5 form.
    # Both axes are in 1/16 script pixels. Round outwards to cover AA.
    values = list(map(int, re.findall(r"-?\d+", path)))
    xs, ys = values[::2], values[1::2]
    x, y = map(float, pos.groups())
    border, shadow = map(float, stroke.groups())
    # The soft outline extends beyond the stroke. Leave four blur radii
    # on every side, including for paired events sharing this rectangle.
    margin = border + guard + (12 if r"\blur3" in tags else 0)
    left = floor(x + min(xs) / 16 - margin)
    top = floor(y + min(ys) / 16 - margin)
    right = ceil(x + max(xs) / 16 + margin + shadow)
    bottom = ceil(y + max(ys) / 16 + margin + shadow)
    return rf"\clip({left},{top},{right},{bottom})"


def _bounded_body(raw, short, limit):
    """Work backwards from the unchanged final glyph to avoid area reversals."""
    if _ink(short).area <= limit:
        return short
    # Rounding to p5 can reverse two near-equal samples late in a stroke.
    # Prefer the same sample with more of its original vertices retained.
    choices = {raw, *(_simplify(raw, t) for t in (0.5, 1, 1.5, 2, 2.5, 3))}
    valid = [(area, p) for p in choices if (area := _ink(p).area) <= limit]
    if valid:
        return max(valid)[1]
    # The choice of start vertex affects closed-ring simplification. Try
    # other starts without changing winding, timing or the error tolerance.
    rings = list(_rings(raw))
    for offset in range(1, min(32, max(map(len, rings))) + 1):
        rotated = " ".join(_encode(np.roll(r, -offset, axis=0)) for r in rings)
        for tolerance in (1, 1.5, 2, 2.5, 3):
            candidate = _simplify(rotated, tolerance)
            if _ink(candidate).area <= limit:
                return candidate
    return raw


def light_lines(lines, doc, *, legacy=False, fast=False, paired=False):
    if doc.event_fields != "layer start end style name marginl marginr marginv effect text".split():
        return lines
    source = set(doc.lines)
    limit = fast and not legacy and doc.info.get("scaledborderandshadow", "").lower() == "yes"
    defaults = {} if legacy else {k: _inherited(v) for k, v in doc.styles.items()}
    ends = {e.values["end"] for e in doc.events}
    result = list(lines)
    next_area = {}
    for i in reversed(range(len(lines))) if paired else range(len(lines)):
        line = lines[i]
        if not line.startswith("Dialogue:") or line in source or "hw-gen:" not in line:
            continue
        fields = line.split(",", 9)
        if len(fields) != 10 or not fields[8].startswith("hw-gen:"):
            continue
        tags, _, path = fields[9].partition("}")
        pos = _POS.search(tags)
        if not (pos and tags.endswith(r"\p5") and _PATH.fullmatch(path)):
            continue
        original = path
        clip = _CLIP.search(tags)
        try:
            if clip and _PATH.fullmatch(clip[1]) and r"\bord0\shad0" in tags:
                tags, path = _cut(tags, path, clip, pos)
            if not _CLIP.search(tags) and (clip or fields[2] not in ends):
                path = _simplify(path, 1.5)
        except sh.errors.GEOSException:
            continue
        # Preserve static holds and vector-clipped fallback drawings verbatim.
        moving = paired and limit and not _CLIP.search(tags) and (clip is not None or fields[2] not in ends)
        if moving:
            try:
                path = _simplify(path, 3.0)
            except sh.errors.GEOSException:
                moving = False
        if paired and limit and clip is None:
            cell = fields[8], pos[0]
            try:
                if moving and cell in next_area:
                    path = _bounded_body(original, path, next_area[cell])
                next_area[cell] = _ink(path).area
            except sh.errors.GEOSException:
                next_area.pop(cell, None)
                path = original
                moving = False
        bounds = ""
        if limit and doc.styles.get(fields[3], {}).get("borderstyle") == "1":
            bounds = _limit_blend(tags, path, pos, guard=0 if moving else 0.125)
        omit = defaults.get(fields[3], set())
        tags = re.sub(r"\\[^\\]+", lambda m: "" if m[0] in omit else m[0], tags)
        fields[9] = tags + bounds + "}" + path
        result[i] = ",".join(fields)
    return result
