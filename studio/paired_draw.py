"""Share timing and placement for two non-interfering p5 runs in one cell."""
from collections import defaultdict
import re

from compact_gold import _PATH

# Match only Studio's inherited, untransformed drawing format after fast clipping.
_DRAW = re.compile(
    r"\{\\an7(\\pos\(-?\d+,-?\d+\))"
    r"(?:(\\bord0\\1c&H[0-9A-F]{6}&)|(?:\\1c&HFFFFFF&)?(?:\\3c&H[0-9A-F]{6}&)?\\blur3)?\\p5"
    r"\\clip\((-?\d+),(-?\d+),(-?\d+),(-?\d+)\)\}"
)
_PAIR = re.compile(r"(-?\d+) (-?\d+)")


def _worth_sharing(body, gold):
    left, top, right, bottom = body
    x, y, u, v = gold
    if not (left <= x < u <= right and top <= y < v <= bottom):
        return False
    # Estimate extra bitmap padding exposed by using the larger body clip.
    # A 16-pixel tile can leave up to 15 unused pixels along either axis.
    extra = (min(right, u + 15) - x) * (min(bottom, v + 15) - y) - (u - x) * (v - y)
    return extra <= 400


def _additional_run(body, gold, paint):
    # libass advances by the first drawing's width. Its baseline is shared
    # with the next run. Equalize ascents with pbo, in p5 drawing units.
    points = list(map(int, re.findall(r"-?\d+", body)))
    xs, ys = points[::2], points[1::2]
    gy = list(map(int, re.findall(r"-?\d+", gold)))[1::2]
    width = max(xs) - min(xs)
    delta = (max(gy) - min(gy)) - (max(ys) - min(ys))
    if delta:
        paint += rf"\pbo{delta}"
    shifted = _PAIR.sub(lambda m: f"{int(m[1]) - width} {m[2]}", gold)
    return "{" + paint + "}" + shifted


def paired_lines(lines, doc):
    """Leave unrelated events, ambiguous pairs and intersecting neighbors in place."""
    if doc.event_fields != "layer start end style name marginl marginr marginv effect text".split():
        return lines
    source = set(doc.lines)
    rows = defaultdict(list)
    by_cell = defaultdict(list)
    blocked = set()
    for i, line in enumerate(lines):
        if not line.startswith("Dialogue:") or line in source:
            continue
        fields = line.split(",", 9)
        if len(fields) != 10:
            continue
        effect = fields[8]
        if effect.startswith("hw-text:"):
            blocked.add(effect[8:])
        if not effect.startswith("hw-gen:"):
            continue
        row = effect[7:]
        style = doc.styles.get(fields[3], {})
        text = fields[9]
        match = _DRAW.match(text)
        bounds = tuple(map(int, match.groups()[2:])) if match else None
        rows[row].append((i, fields[1], fields[2], bounds))
        if not match or style.get("spacing") != "0" or style.get("shadow") != "0":
            continue
        path = text[match.end():]
        if _PATH.fullmatch(path):
            key = (*fields[:9], match[1])
            by_cell[key].append((i, bounds, path, match[2]))

    out = list(lines)
    for key, pair in by_cell.items():
        row = key[8][7:]
        if row in blocked or len(pair) != 2:
            continue
        (i, body_box, body, first), (j, box, gold, paint) = pair
        if first or not paint or not _worth_sharing(body_box, box):
            continue
        # In the source writer every row is contiguous. A gold run may cross
        # intervening events only if they cannot paint into its clip.
        x, y, u, v = box
        for k, start, end, other in rows[row]:
            if not (i < k < j and start < key[2] and key[1] < end):
                continue
            if other is None or (other[0] < u and x < other[2] and other[1] < v and y < other[3]):
                break
        else:
            if r"\blur3" in lines[i]:
                paint += r"\blur0"
            out[i] += _additional_run(body, gold, paint)
            out[j] = None
    return [line for line in out if line is not None]
