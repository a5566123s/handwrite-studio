"""Variable-width nib swept along a KAGE centerline in its native coordinates."""

from math import ceil, tau

import numpy as np
from shapely import LineString, MultiPoint, Polygon, get_coordinates, get_parts, union_all

STEP = 1.0
SIDES = 96
FIT_MARGIN = 1.035
MAX_FIT_PASSES = 12
ANGLES = np.linspace(0, tau, SIDES, endpoint=False)
COS, SIN = np.cos(ANGLES), np.sin(ANGLES)


def sample(line):
    points = np.asarray(line.coords)
    lengths = np.linalg.norm(np.diff(points, axis=0), axis=1)
    knots = np.r_[0, lengths.cumsum()]
    stations = np.concatenate([
        np.linspace(lo, hi, ceil(hi - lo) + 1)[:-1]
        for lo, hi in zip(knots, knots[1:])
    ] + [knots[-1:]])
    def positions(s):
        return np.column_stack([np.interp(s, knots, axis) for axis in points.T])

    centers = positions(stations)
    tangents = positions(stations + STEP / 2) - positions(stations - STEP / 2)
    zero = np.linalg.norm(tangents, axis=1) < 1e-9
    tangents[zero] = np.gradient(centers, axis=0)[zero]
    tangents /= np.linalg.norm(tangents, axis=1, keepdims=True)
    return stations, centers, tangents


def cross_section(outline, center, normal, reach):
    section = outline.intersection(LineString([center - reach * normal, center + reach * normal]))
    intervals = []
    for span in get_parts(section):
        if span.geom_type == "LineString" and not span.is_empty:
            ends = (np.asarray(span.coords)[[0, -1]] - center) @ normal
            intervals.append(sorted(ends))
    if not intervals:
        return center, 0., 0.
    lo, hi = min(intervals, key=lambda span: max(span[0], -span[1], 0))
    # Design skeletons can lie outside the rendered Mincho outline.
    offset = np.clip(0., lo, hi)
    return center + offset * normal, offset - lo, hi - offset


class Sweep:
    def __init__(self, outline, line):
        self.outline = outline
        self.stations, centers, tangents = sample(line)
        self.length = float(self.stations[-1])
        normals = tangents[:, [1, 0]] * [-1, 1]
        reach = np.linalg.norm(np.subtract(outline.bounds[2:], outline.bounds[:2])) + 1
        sections = [cross_section(outline, p, n, reach) for p, n in zip(centers, normals)]
        left, right = np.array([(lo, hi) for _, lo, hi in sections]).T
        # At a fold, a normal can run down the adjoining leg. Use the robust
        # distribution of this stroke's ray widths to reject those long runs.
        typical = np.quantile((left + right)[left + right > 0], 0.75) / 2
        shifted = np.asarray([p for p, _, _ in sections])
        offset = np.sum((shifted - centers) * normals, axis=1)
        centers = centers + np.clip(offset, -typical, typical)[:, None] * normals
        left, right = np.minimum([left, right], max(12, 2 * typical))
        depth = (left + right) / 2
        # Recenter the ellipse between the two ray hits. This preserves both
        # measured edges and makes the front smooth across the tangent axis.
        centers += normals * ((right - left) / 2)[:, None]
        self.centers, self.tangents, self.normals = centers, tangents, normals
        self.radius = np.maximum(depth, 0.05)
        self.scale = np.ones((len(centers), 2, 2))
        self.build()
        self.ray_only_residual = outline.difference(self.envelope).area / outline.area
        self.fit_outline()
        self.contact = min(STEP, self.length * 0.05)
        self.contact_point = np.broadcast_to(self.centers[0], (SIDES, 2))

    def fit_outline(self):
        """Fit the cap/turn envelope before playback, including between-ray gaps.

        Increase the closest suitable ellipses in their local tangent/normal
        axes. The contour samples drive the nib fit and never become ASS events.
        """
        guard = self.outline.buffer(0.002, quad_segs=8)
        for step in range(MAX_FIT_PASSES):
            if self.envelope.covers(self.outline):
                self.fit_passes = step
                return
            missing = guard.difference(self.envelope)
            points = np.concatenate([get_coordinates(polygon.convex_hull) for polygon in get_parts(missing)])
            self.fit_points(points)
            self.build()
        raise ValueError(f"Nib envelope misses {self.outline.difference(self.envelope).area:.6g} KAGE²")

    def fit_points(self, points):
        delta = points[:, None, :] - self.centers
        offsets = np.stack([
            np.sum(delta * axis, axis=-1) for axis in (self.tangents, self.normals)
        ], axis=-1)
        signs = (offsets >= 0).astype(int)
        radii = self.scale * self.radius[:, None, None]
        extents = np.take_along_axis(np.broadcast_to(radii, (*offsets.shape, 2)), signs[..., None], axis=-1)[..., 0]
        fractions = np.abs(offsets) / extents
        distances = np.linalg.norm(fractions, axis=-1)
        # Prefer nearby stations even when a distant, wide nib could be cheaper.
        score = distances + np.linalg.norm(delta, axis=-1) / 24
        indices = np.argmin(score, axis=1)
        rows = np.arange(len(points))
        frac = fractions[rows, indices]
        need = np.maximum(1, distances[np.arange(len(points)), indices] * FIT_MARGIN)
        # An off-axis corner can be covered primarily by extending the tangent
        # axis, keeping the measured cross-section as close as possible.
        normal = np.minimum(need, np.maximum(1, frac[:, 1] * 1.28))
        tangent = frac[:, 0] / np.sqrt(1 - np.minimum(frac[:, 1] * FIT_MARGIN / normal, 0.9999) ** 2)
        tangent_fit = tangent * FIT_MARGIN < need * 1.25
        factors = np.column_stack([
            np.where(tangent_fit, np.maximum(1, tangent * FIT_MARGIN), need),
            np.where(tangent_fit, normal, need),
        ])
        # Spread adjustments a few samples along the path to avoid a width step.
        proposals = self.scale[indices].copy()
        proposals[rows[:, None], np.arange(2), signs[rows, indices]] *= factors
        for index, proposed in zip(indices, proposals):
            weight = np.exp(-((self.stations - self.stations[index]) / 3) ** 2)
            blended = 1 + weight[:, None, None] * (proposed - 1)
            np.maximum(self.scale, blended, out=self.scale)

    def build(self):
        axes = self.scale * self.radius[:, None, None]
        depth = axes[:, 0, (COS >= 0).astype(int)] * COS
        width = axes[:, 1, (SIN >= 0).astype(int)] * SIN
        offsets = (
            self.tangents[:, None, :] * depth[..., None]
            + self.normals[:, None, :] * width[..., None]
        )
        self.rims = self.centers[:, None, :] + offsets
        self.links = [self.hull(a, b) for a, b in zip(self.rims, self.rims[1:])]
        self.envelope = union_all(self.links)

    @staticmethod
    def hull(first, last):
        return MultiPoint(np.concatenate([first, last])).convex_hull

    def prefix(self, position):
        if position <= 0:
            return Polygon()
        if position >= self.length:
            return self.outline.intersection(self.envelope)
        if position <= self.contact:
            tip = self.contact_point + position / self.contact * (self.rims[0] - self.contact_point)
            return self.outline.intersection(Polygon(tip))
        position = (position - self.contact) * self.length / (self.length - self.contact)
        index = int(np.searchsorted(self.stations, position, side="right")) - 1
        a, b = self.stations[index:index + 2]
        u = (position - a) / (b - a)
        first, last = self.rims[index:index + 2]
        tip = self.hull(first, first + u * (last - first))
        return self.outline.intersection(union_all([*self.links[:index], tip]))
