import karaoke
from bisect import bisect_right
from dataclasses import dataclass


from math import dist


import numpy as np

from shapely import GEOSException, Polygon, affinity, union_all
from shapely.geometry import shape

from measure import ink
import sweep as width_sweep
import kana
from shapely.geometry.polygon import orient
from strokes import polygons
PRECISION = 5
EMPTY = Polygon()
stock_sample = width_sweep.sample
def timecode(cs):
    minutes, tail = divmod(cs, 6000)
    hours, minutes = divmod(minutes, 60)
    seconds, cs = divmod(tail, 100)
    return f'{hours}:{minutes:02}:{seconds:02}.{cs:02}'

def path_string(geometry):
    out = []
    scale = 2 ** (PRECISION - 1)
    for polygon in polygons(geometry):
        polygon = orient(polygon, sign=1.)
        for ring in (polygon.exterior, *polygon.interiors):
            points = list(dict.fromkeys((round(x * scale), round(y * scale)) for x, y in list(ring.coords)[:-1]))
            if len(points) < 3:
                continue
            first, *tail = points
            out.append(f'm {first[0]} {first[1]} l ' + ' '.join(f'{x} {y}' for x, y in tail))
    return ' '.join(out)

vector=path_string
tc=timecode
def sample_at_turns(line):
    # At an exact reversal the centered chord and gradient both vanish.
    # Use the outgoing native segment to define the normal at that station.
    with np.errstate(divide="ignore", invalid="ignore"):
        stations, centers, tangents = stock_sample(line)
    unresolved = ~np.isfinite(tangents).all(axis=1)
    if unresolved.any():
        segments = np.diff(np.asarray(line.coords), axis=0)
        lengths = np.linalg.norm(segments, axis=1)
        indices = np.minimum(np.searchsorted(lengths.cumsum(), stations[unresolved], side="right"),
                             len(lengths)-1)
        tangents[unresolved] = segments[indices] / lengths[indices, None]
    return stations, centers, tangents


width_sweep.sample = sample_at_turns
@dataclass
class Glyph:
    parts: list
    strokes: list
    ends: list
    complete: list
    final: object

    def body(self, distance):
        active = bisect_right(self.ends, distance)
        if active == len(self.parts):
            return self.final
        p = self.parts[active]
        partial = p.prefix(distance - p.start)
        return self.complete[active].union(partial)

class Part(kana.Part):
    def prefix(self, distance):
        if distance >= self.line.length - 1e-10:
            return self.sweep.outline
        return super().prefix(distance)

def prepare_glyph(record):
    parts, strokes = [], []
    finished = set()
    completed = [EMPTY]
    full = ink(record["fullOutline"])
    unit_ink = {}
    # Use original primitive order for the last frame. Partial frames use only
    # the parts whose own variable-width envelopes have been traversed.
    cursor = 0.
    for number, stroke in enumerate(record["strokes"], 1):
        stroke_parts = []
        for index, raw in enumerate(stroke["parts"], 1):
            line = kana.oriented_line(raw["polyline"])
            outline = shape(raw["outline"])
            guide, offset = kana.start_in_ink(outline, line) if index > 1 else (line, 0.)
            try:
                sweep = kana.Sweep(outline, guide)
            except (GEOSException, IndexError, ValueError) as exc:
                raise ValueError((record["character"], record["group"], number, index)) from exc
            assert sweep.envelope.covers(outline), (record["character"], number, index)
            ids = tuple(raw["sourceUnits"])
            item = Part(number, index, ids, ids, line, sweep, cursor, offset)
            stroke_parts.append(item)
            parts.append(item)
            unit_ink[ids] = outline
            finished.add(ids)
            completed.append(union_all([unit_ink[key] for key in sorted(finished)]))
            cursor = item.end
        strokes.append(kana.Stroke(number, stroke_parts, stroke["lifts"]))
    assert completed[-1].symmetric_difference(full).area < 1e-8, record["character"]
    return Glyph(parts, strokes, [p.end for p in parts], completed, full)

def transform(geometry, size):
    scale = size / 200
    return affinity.affine_transform(geometry, [scale, 0, 0, scale, 0, -size])

def drawing(geometry):
    return vector(geometry.simplify(.04, preserve_topology=True))

def event(row, lo, hi, x, y, clip, path, layer, effect=None):
    assert hi > lo and path
    color = "60DFFF" if layer else "FFFFFF"
    fx = effect or "hw-gen:" + row.code
    tags = rf"{{\an7\pos({x},{y})\bord0\shad0\1c&H{color}&"
    if clip:
        tags += rf"\clip(5,{clip})"
    return f"Dialogue: {layer},{tc(lo)},{tc(hi)},{row.style},,0,0,0,{fx},{tags}\\p5}}{path}"

def animate_char(row, char, glyph, start, end, x, events, references, expected,
                 size, y, frame_cs, frame, pilot):
    final = transform(glyph.final, size)
    left, top, right, bottom = final.bounds
    bounds = [left+x, top+y, right+x, bottom+y]
    assert bounds[0] >= 1 and bounds[1] >= 1 and bounds[2] <= 1919 and bounds[3] <= 1079, bounds
    clip = vector(affinity.translate(final, x, y))
    final_path = drawing(final)
    first_frame = frame(start)
    last_frame = min(frame(end), frame(row.hi) + 1) - 1
    assert first_frame < last_frame, (row.code, char, start, end)
    hits = [0] * len(glyph.parts)
    gold_ratios, widths, max_edges = [], [], []
    gains, areas = [], []
    previous = EMPTY
    worst_retreat = 0.
    max_finish_gain = 0.
    length = glyph.ends[-1]
    for f in range(first_frame, last_frame+1):
        lo = start if f == first_frame else pilot.b.floor_cs(f)
        hi = min(end, pilot.b.floor_cs(f+1)) if f < last_frame else row.hi
        now = length * min(1., ((f + .5) * frame_cs - start) / (end-start))
        if f == last_frame:
            now = length
        active = bisect_right(glyph.ends, now)
        if active < len(glyph.parts):
            hits[active] += 1
        body = glyph.body(now)
        worst_retreat = max(worst_retreat, previous.difference(body).area / glyph.final.area)
        if not previous.is_empty and worst_retreat > 1e-10:
            body = body.union(previous)
        gain = body.difference(previous).area / glyph.final.area
        if f == last_frame:
            max_finish_gain = gain
        gains.append(gain)
        areas.append(body.area / glyph.final.area)
        previous = body
        path = final_path if f == last_frame else drawing(transform(body, size))
        if path:
            events.append(event(row, lo, hi, x, y, clip, path, 0))
        gold = []
        if f != last_frame:
            distance_window = length * (pilot.b.TRAIL * 100) / (end-start)
            for stroke in glyph.strokes:
                if stroke.start >= now or stroke.end <= now - distance_window:
                    continue
                last = min(stroke.end, now)
                first = max(stroke.start, now-distance_window,
                            stroke.start + (1-pilot.b.TRAIL_FRACTION)*(last-stroke.start))
                if last <= first:
                    continue
                current = stroke.prefix(last)
                recent = current.difference(stroke.prefix(first))
                if recent.is_empty:
                    continue
                gold.append(recent)
                gold_ratios.append(recent.area / stroke.prefix(stroke.end).area)
                if last < stroke.end:
                    segment = glyph.parts[active]
                    outline_edge = segment.sweep.outline.boundary.buffer(.001)
                    edge = segment.prefix(now-segment.start).boundary.difference(outline_edge)
                    if edge.length > 0:
                        widths.append(recent.area / edge.length * size / 200)
                        lines = [edge] if edge.geom_type == "LineString" else getattr(edge, "geoms", ())
                        max_edges.extend(dist(a, b)*size/200 for line in lines if line.geom_type == "LineString"
                                         for a, b in zip(line.coords, list(line.coords)[1:]))
            gold_path = drawing(transform(union_all(gold), size))
            if gold_path:
                events.append(event(row, lo, hi, x, y, clip, gold_path, 1))
        if f == first_frame:
            # Keep every original word onset exact to the ASS centisecond.
            # A zero-pixel tip still has a parseable ASS timing event.
            if not path:
                invisible = event(row, lo, hi, x, y, clip, final_path, 0).replace(r"\bord0", r"\alpha&HFF&\bord0")
                events.append(invisible)
            expected.add((row.code, lo, x))
    references.append(event(row, row.lo, row.hi, x, y, clip, final_path, 0, effect="hw-ref:"+row.code))
    return dict(char=char, window=[start, end], x=x, y=y, bounds=bounds,
                frames=[first_frame, last_frame], parts=[
                    dict(stroke=p.stroke, part=p.number, units=p.unit_ids,
                         arc=[p.start, p.end], window=[start+(end-start)*p.start/length, start+(end-start)*p.end/length],
                         activeFrames=n) for p, n in zip(glyph.parts, hits, strict=True)],
                maxRawRetreat=worst_retreat, maxFrameGain=max(gains),
                lastFrameGain=max_finish_gain, maxGoldRatio=max(gold_ratios, default=0.),
                goldWidth=widths, maxFrontEdge=max(max_edges, default=0.), bodyArea=areas)
