"""Shorten only clip edges entirely outside the visible gold drawing."""
from collections import OrderedDict
import hashlib
import shutil
from threading import Lock
from pathlib import Path
import re
import subprocess

import numpy as np
import shapely as sh

from runtime import staging

_CLIP = re.compile(r"\\clip\(5,([^)]*)\)")
_POS = re.compile(r"\\pos\((-?[\d.]+),(-?[\d.]+)\)")
_PATH = re.compile(r"m -?\d+ -?\d+ l -?\d+ -?\d+(?: -?\d+ -?\d+)*(?: m -?\d+ -?\d+ l -?\d+ -?\d+(?: -?\d+ -?\d+)*)*")


def _rings(path):
    for part in path.split("m ")[1:]:
        yield np.array(re.findall(r"-?\d+", part), dtype=np.float64).reshape(-1, 2)


def _short_ring(ring, fixed, ink):
    # Keep a real contour around every extremum. Moving the bounding box can
    # change libass rasterization even when the modified edges are far away.
    if not fixed.any() and not sh.intersects(ink, sh.Polygon(ring)):
        return None
    while len(ring) > 3:
        vertices = np.stack((np.roll(ring, 1, axis=0), ring, np.roll(ring, -1, axis=0)), axis=1)
        safe = ~sh.intersects(ink, sh.polygons(vertices)) & ~fixed
        if not safe.any():
            break
        # Nonadjacent corners have independent swept triangles. Never remove
        # both endpoints of the same edge in a single pass.
        remove = np.zeros(len(ring), dtype=bool)
        budget = len(ring) - 3
        for i in np.flatnonzero(safe):
            if not remove[i - 1] and not remove[(i + 1) % len(ring)]:
                remove[i] = True
                budget -= 1
                if not budget:
                    break
        ring, fixed = ring[~remove], fixed[~remove]
    pairs = ["%d %d" % tuple(p) for p in ring]
    return "m " + pairs[0] + " l " + " ".join(pairs[1:])


def compact_gold(text):
    tags, _, drawing = text.partition("}")
    clip, pos = _CLIP.search(tags), _POS.search(tags)
    if not (clip and pos and tags.endswith(r"\p5") and _PATH.fullmatch(drawing)
            and _PATH.fullmatch(clip[1]) and r"\bord0\shad0" in tags):
        return text
    # p5 and clip(5) both use 16 units per pixel. Guard each drawing ring
    # separately, including holes, to keep a conservative protected region.
    offset = np.array(pos.groups(), dtype=float) * 16
    rings = list(_rings(clip[1]))
    if any(len(r) < 3 for r in rings):
        return text
    try:
        ink = sh.union_all([sh.Polygon(r + offset).buffer(16, quad_segs=3)
                            for r in _rings(drawing) if len(r) >= 3])
        if ink.is_empty:
            return text
        sh.prepare(ink)
        points = np.concatenate(rings)
        fixed = np.zeros(len(points), dtype=bool)
        fixed[points.argmin(axis=0)] = True
        fixed[points.argmax(axis=0)] = True
        paths = []
        start = 0
        for ring in rings:
            path = _short_ring(ring, fixed[start:start + len(ring)], ink)
            start += len(ring)
            if path:
                paths.append(path)
    except sh.errors.GEOSException:
        return text
    return text[:clip.start(1)] + " ".join(paths) + text[clip.end(1):] if paths else text


def _box_candidate(text):
    tags, _, drawing = text.partition("}")
    clip = _CLIP.search(tags)
    pos = _POS.search(tags)
    if not (clip and pos and tags.endswith(r"\p5") and _PATH.fullmatch(drawing)
            and _PATH.fullmatch(clip[1]) and r"\bord0\shad0" in tags):
        return text
    x, y = (float(v) * 16 for v in pos.groups())
    coords = list(map(int, re.findall(r"-?\d+", drawing)))
    xs, ys = coords[::2], coords[1::2]
    # Keep a four-pixel guard around all painted pixels at script resolution.
    bounds = (x + min(xs) - 64, x + max(xs) + 64,
              y + min(ys) - 64, y + max(ys) + 64)
    contours = []
    for ring in clip[1].split("m ")[1:]:
        numbers = list(map(int, re.findall(r"-?\d+", ring)))
        contours.append(list(zip(numbers[::2], numbers[1::2])))
    points = [p for ring in contours for p in ring]
    fixed = {fn(points, key=lambda p: p[axis]) for axis in (0, 1) for fn in (min, max)}
    result = []
    for ring in contours:
        # Within a convex exterior half-plane, a chord and the chain it
        # replaces have the same winding contribution everywhere in bounds.
        for side, limit in enumerate(bounds):
            axis = side // 2
            sign = 1 if side % 2 else -1
            outside = [sign * (p[axis] - limit) > 0 for p in ring]
            ring = [p for i, p in enumerate(ring) if p in fixed or not
                    (outside[i-1] and outside[i] and outside[(i+1) % len(ring)])]
            if len(ring) < 3:
                break
        if len(ring) >= 3:
            pairs = ["%d %d" % p for p in ring]
            result.append("m " + pairs[0] + " l " + " ".join(pairs[1:]))
    if not result:
        return text
    return text[:clip.start(1)] + " ".join(result) + text[clip.end(1):]


def _stamp(n):
    seconds, frame = divmod(n, 25)
    return f"{seconds//3600}:{seconds//60%60:02d}:{seconds%60:02d}.{frame*4:02d}"


# Per-process, preview-only. Full exports always verify from scratch.
_preview_masks = OrderedDict()
_preview_lock = Lock()


def _preview_key(header, width, height):
    binary = shutil.which("ffmpeg")
    if not binary:
        return None
    stat = Path(binary).stat()
    return (binary, stat.st_size, stat.st_mtime_ns, width, height,
            hashlib.sha256("\n".join(header).encode("utf8")).digest())


def verified_lines(lines, folder, doc, *, preview=False):
    """Compare isolated coverage at PlayRes before accepting each substitution."""
    width, height = doc.width, doc.height
    if doc.event_fields != "layer start end style name marginl marginr marginv effect text".split():
        return lines
    if not (0 < width <= 8192 and 0 < height <= 8192):
        return lines
    source = set(doc.lines)
    header, jobs = [], []
    events = False
    for i, line in enumerate(lines):
        if line.strip().lower() == "[events]":
            events = True
        if not events or line.strip().lower() == "[events]" or line.startswith("Format:"):
            header.append(line)
            continue
        if line in source or not line.startswith("Dialogue:") or r"\clip(5," not in line:
            continue
        fields = line.split(",", 9)
        if len(fields) != 10 or not fields[8].startswith("hw-gen:"):
            continue
        jobs.append((i, fields[9]))
    if not jobs:
        return lines
    result = list(lines)
    context = _preview_key(header, width, height) if preview else None
    if context:
        pending = []
        with _preview_lock:
            for i, text in jobs:
                key = (context, lines[i])
                if key in _preview_masks:
                    result[i] = _preview_masks[key]
                    _preview_masks.move_to_end(key)
                else:
                    pending.append((i, text))
        jobs = pending
    # Retain the original box method for cases where libass rejects a
    # triangle or the box representation is shorter. Always compare against
    # the unmodified event, even on the second pass.
    for candidate in (compact_gold, _box_candidate):
        indices, pairs = [], []
        for i, original in jobs:
            short = candidate(original)
            if len(lines[i]) - len(original) + len(short) < len(result[i]):
                indices.append(i)
                pairs.append((original, short))
        if indices:
            _verify_batch(lines, folder, width, height, header, indices, pairs, result)
    if context:
        with _preview_lock:
            for i, _ in jobs:
                key = (context, lines[i])
                _preview_masks[key] = result[i]
                _preview_masks.move_to_end(key)
                if len(_preview_masks) > 512:
                    _preview_masks.popitem(last=False)
    return result


def _verify_batch(lines, folder, width, height, header, indices, pairs, result):
    with staging(folder) as work:
        # A synthetic 25 fps clock isolates one event per frame. Keep its
        # position and style, but test coverage with opaque primary alpha.
        for k in (0, 1):
            with (Path(work) / f"{k}.ass").open("w", encoding="utf-8-sig") as out:
                print(*header, sep="\n", file=out)
                for n, (i, pair) in enumerate(zip(indices, pairs)):
                    fields = lines[i].split(",", 9)
                    fields[1:3] = [_stamp(n), _stamp(n + 1)]
                    fields[9] = re.sub(r"\\1a&H[0-9A-Fa-f]{2}&", lambda _: r"\1a&H00&", pair[k])
                    print(",".join(fields), file=out)
        graph = ("split[l][r];[l]ass=0.ass:alpha=1,alphaextract[a];"
                 "[r]ass=1.ass:alpha=1,alphaextract[b];[a][b]blend=all_mode=difference")
        cmd = ["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i",
               f"color=black@0:s={width}x{height}:r=25,format=rgba",
               "-filter_complex", graph, "-frames:v", str(len(indices)),
               "-pix_fmt", "gray", "-f", "framehash", "-hash", "sha256", "-"]
        hashes = subprocess.check_output(cmd, cwd=work).decode().splitlines()
        blank = hashlib.sha256(bytes(width * height)).hexdigest()
        frames = [row.split(",") for row in hashes if not row.startswith("#")]
        if len(frames) != len(indices):
            raise ValueError("libass 蒙版核对帧数不符")
        for n, (row, i, pair) in enumerate(zip(frames, indices, pairs)):
            if int(row[2]) == n and row[-1].strip() == blank:
                result[i] = lines[i][:-len(pair[0])] + pair[1]
