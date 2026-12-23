from dataclasses import dataclass
from functools import lru_cache


from sweep import Sweep


from shapely import LineString, Point, Polygon, get_parts, union_all

from shapely.ops import substring
EMPTY=Polygon()
@dataclass(eq=False)
class Part:
    stroke: int
    number: int
    chain: list
    unit_ids: list
    line: LineString
    sweep: Sweep
    start: float
    ink_offset: float

    @property
    def end(self):
        return self.start + self.line.length

    @lru_cache(maxsize=64)
    def prefix(self, distance):
        if distance <= self.ink_offset:
            return EMPTY
        if distance >= self.line.length:
            return self.sweep.outline
        return self.sweep.prefix(distance - self.ink_offset)

@dataclass
class Stroke:
    number: int
    parts: list
    lifts: list

    @property
    def start(self):
        return self.parts[0].start

    @property
    def end(self):
        return self.parts[-1].end

    def prefix(self, distance):
        return union_all([part.prefix(distance - part.start) for part in self.parts if part.start < distance])

def oriented_line(points):
    coords = [tuple(points[0])]
    for point in map(tuple, points[1:]):
        if point != coords[-1]:
            coords.append(point)
    return LineString(coords)

def start_in_ink(outline, line):
    if outline.contains(Point(line.coords[0])):
        return line, 0.
    # A KAGE design start may be just outside its painted cap. A normal from
    # there can hit the return leg first. Start rays just inside the first
    # positive-length ink interval along the original, ordered centerline.
    offset = 0.
    for start, end in zip(line.coords[:-1], line.coords[1:]):
        edge = LineString([start, end])
        spans = []
        for span in get_parts(edge.intersection(outline)):
            if span.geom_type == "LineString" and span.length > 1e-8:
                limits = sorted(edge.project(Point(point)) for point in (span.coords[0], span.coords[-1]))
                spans.append(limits)
        if spans:
            left, right = min(spans)
            distance = offset + left + min(.001, (right - left) / 2)
            return substring(line, distance, line.length), distance
        offset += edge.length
    raise ValueError("The part skeleton has no positive-length interval inside its outline")
