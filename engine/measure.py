"""Compare KAGE outlines and AnimCJK references, then render contact sheets."""
from collections import defaultdict
from functools import lru_cache

import math
from pathlib import Path
import re

import xml.etree.ElementTree as ET

from fetch import KANA
import numpy as np


from shapely import GeometryCollection, LineString, Polygon, contains_xy, prepare, union_all
from shapely.ops import polygonize
from scipy.optimize import linear_sum_assignment
from strokes import FlatPen, load_svg, polygons, REV

DATA = Path(__file__).resolve().parents[1] / "assets" / "animcjk"
SIZE = 256
SUPER = 4
PAD = 4
SAMPLES = 64
LIMIT = .11
FOCUS = "十日目永必飛鬱あのふが"
RESOLUTION = SIZE * SUPER
COORDS = (np.arange(RESOLUTION) + .5) * (200 + PAD * 2) / RESOLUTION - PAD


def winding(point, ring):
    x, y = point.coords[0]
    result = 0
    for (ax, ay), (bx, by) in zip(ring, ring[1:] + ring[:1]):
        side = (bx - ax) * (y - ay) - (by - ay) * (x - ax)
        result += int(ay <= y < by and side > 0) - int(by <= y < ay and side < 0)
    return result


def ink(outline):
    # Each primitive is an independent nonzero-filled SVG polygon. Resolve a
    # self-crossing under that rule before doing the true geometric union.
    shapes = []
    for primitive in outline:
        ring = [(x, y) for x, y, _ in primitive]
        poly = Polygon(ring)
        if poly.is_valid:
            shapes.append(poly)
        else:
            edges = union_all([LineString([a, b]) for a, b in zip(ring, ring[1:] + ring[:1]) if a != b])
            shapes.extend(face for face in polygonize(edges)
                          if winding(face.representative_point(), ring) != 0)
    return union_all(shapes) if shapes else GeometryCollection()


def alpha(geom):
    mask = np.zeros((RESOLUTION, RESOLUTION), dtype=np.uint8)
    if not geom.is_empty:
        x1, y1, x2, y2 = geom.bounds
        xa, xb = np.searchsorted(COORDS, [x1, x2], side="left")
        ya, yb = np.searchsorted(COORDS, [y1, y2], side="left")
        prepare(geom)
        mask[ya:yb, xa:xb] = contains_xy(geom, COORDS[None, xa:xb], COORDS[ya:yb, None])
    return mask.reshape(SIZE, SUPER, SIZE, SUPER).sum(axis=(1, 3), dtype=np.uint8)


def difference(target, result, full_area, area_diff):
    ref, test = target >= SUPER**2 / 2, result >= SUPER**2 / 2
    missing = int(np.count_nonzero(ref & ~test))
    extra = int(np.count_nonzero(~ref & test))
    overlap = int(np.count_nonzero(ref & test))
    alpha_diff = result.astype(np.int16) - target
    return dict(iou=overlap / (overlap + missing + extra) if overlap + missing + extra else 1.0,
                missingInkPixels=missing, extraInkPixels=extra,
                alphaMAE=float(np.abs(alpha_diff).mean() / SUPER**2),
                differentAlphaPixels=int(np.count_nonzero(alpha_diff)),
                geometrySymmetricDifferenceArea=area_diff, fullInkArea=full_area)


def curve(unit):
    segments = unit["designSkeleton"]
    pen = FlatPen(tolerance=.025)
    pen.moveTo(segments[0]["points"][0])
    for segment in segments:
        rest = segment["points"][1:]
        if segment["command"] == "L":
            pen.lineTo(rest[0])
        elif segment["command"] == "Q":
            pen.qCurveTo(*rest)
        else:
            pen.curveTo(*rest)
    return np.array(pen.finish()[0])


@lru_cache(maxsize=None)
def reference(character, variant, alias):
    if character in KANA:
        folder = "svgsJaKana"
    else:
        cn = variant == "CN" or (variant == "default" and alias.partition("@")[0].endswith("-g"))
        folder = "svgsZhHans" if cn else "svgsJa"
    file = DATA / folder / f"{ord(character)}.svg"
    meta = dict(source=f"{folder}/{file.name}", referencePathCount=None,
                referenceStrokeCount="unknown", status="missing")
    if not file.is_file():
        return meta, None, []
    root = ET.parse(file).getroot()
    animated = [el for el in root.iter() if el.tag.endswith("}path") and el.get("clip-path")]
    labels = []
    for element in animated:
        match = re.fullmatch(r"url\(#z\d+c(\d+)([a-z]*)\)", element.get("clip-path"))
        delay = re.search(r"--d:\s*([\d.]+)", element.get("style", ""))
        if match and delay:
            labels.append((float(delay[1]), int(match[1]), match[2]))
    try:
        ref = load_svg(file)
    except ValueError as error:
        return dict(meta, status="unreadable", referencePathCount=len(animated), error=str(error)), None, []
    paths = [np.array(s["path"].coords) for s in ref["strokes"]]
    meta.update(status="available", referencePathCount=len(paths))
    if len(labels) != len(paths):
        return meta, ref["shape"], []
    groups = defaultdict(list)
    for (delay, number, suffix), path in zip(sorted(labels, key=lambda item: item[0]), paths, strict=True):
        groups[number].append((delay, suffix, path))
    canonical = []
    for number in range(1, len(groups) + 1):
        group = groups.get(number, [])
        if len(group) == 1 and group[0][1] == "":
            canonical.append(group[0][2])
        elif len(group) > 1 and len({delay for delay, _, _ in group}) == 1 and (
                sorted(suffix for _, suffix, _ in group) == list("abcdefghijklmnopqrstuvwxyz"[:len(group)])):
            canonical.append(next(path for _, suffix, path in group if suffix == "a"))
        else:
            return meta, ref["shape"], []
    meta.update(referenceStrokeCount=len(canonical), countBasis="AnimCJK clip IDs and animation onsets",
                splitReferenceStrokes=[i for i, group in groups.items() if len(group) > 1])
    return meta, ref["shape"], canonical


def sample(points, bbox):
    lo, hi = np.asarray(bbox).reshape(2, 2)
    normalized = (points - lo) / (hi - lo)
    d = np.r_[0, np.cumsum(np.linalg.norm(np.diff(normalized, axis=0), axis=1))]
    uniform = np.linspace(0, d[-1], SAMPLES)
    return np.column_stack([np.interp(uniform, d, c) for c in normalized.T])


def legacy(curves, indices, full, paths, ref):
    actual = np.array([sample(c, full.bounds) for c in curves])
    expected = np.array([sample(p, ref.bounds) for p in paths])
    forward = np.linalg.norm(actual[:, None] - expected[None], axis=3).mean(axis=2) / math.sqrt(2)
    reverse = np.linalg.norm(actual[:, None] - expected[None, :, ::-1], axis=3).mean(axis=2) / math.sqrt(2)
    bidir = np.minimum(forward, reverse)
    def match(cost):
        rows, cols = linear_sum_assignment(cost)
        return [dict(expandedIndex=indices[i], referenceStroke=int(j + 1),
                     distance=float(cost[i, j]), forward=float(forward[i, j]), reverse=float(reverse[i, j]),
                     withinLimit=bool(cost[i, j] <= LIMIT), prefersReverse=bool(reverse[i, j] < forward[i, j]))
                for i, j in zip(rows, cols)]
    a, b = match(forward), match(bidir)
    n = len(paths)
    ordered = int(np.count_nonzero(np.diag(forward) <= LIMIT))
    ordered_bidir = int(np.count_nonzero(np.diag(bidir) <= LIMIT))
    n_a, n_b = [sum(p["withinLimit"] for p in pairs) for pairs in [a, b]]
    return dict(referenceDenominator=n, orderedForward=ordered, orderedEitherDirection=ordered_bidir,
                reassignedForward=n_a, reassignedEitherDirection=n_b,
                wholeOrderInferredFromEitherDirection=bool(len(actual) == n and
                    all(p["withinLimit"] and indices.index(p["expandedIndex"]) == p["referenceStroke"] - 1 for p in b)),
                assignedForward=a, assignedEitherDirection=b)
