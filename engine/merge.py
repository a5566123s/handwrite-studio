"""Group KAGE drawing units without editing their outlines."""
from collections import defaultdict
from itertools import combinations, product
import json


from measure import LIMIT, SAMPLES, curve, ink, legacy, polygons, reference, sample
import numpy as np
from scipy.optimize import linear_sum_assignment
from shapely import LineString, Point, union_all

FOCUS = "日目永飛鬱あのふが"
DIAGONAL = np.sqrt(2)
STARTS, ENDS = np.triu_indices(SAMPLES, k=1)
POSITIONS = STARTS[:, None] + (ENDS - STARTS)[:, None] * np.linspace(0, 1, SAMPLES)


def read(directory, file):
    return json.loads((directory / file).read_text(encoding="utf-8"))


def segment_costs(actual, expected):
    """Use the Legacy mean point distance on contiguous intervals of each reference."""
    forward = np.empty((len(actual), len(expected), 2))
    bounds = np.empty((len(actual), len(expected), 2, 2))
    grid = np.arange(SAMPLES)
    for j, ref in enumerate(expected):
        windows = np.stack([np.interp(POSITIONS, grid, ref[:, axis]) for axis in range(2)], axis=-1)
        centers = windows.mean(axis=1)
        for i, unit in enumerate(actual):
            # Centroid distance is a lower bound on the mean point distance.
            lower = np.linalg.norm(centers - unit.mean(axis=0), axis=1) / DIAGONAL
            for flip, path in enumerate((unit, unit[::-1])):
                upper = np.linalg.norm(path - ref, axis=1).mean() / DIAGONAL
                indices = np.flatnonzero(lower <= upper + 1e-12)
                delta = windows[indices] - path
                errors = np.sqrt(np.square(delta).sum(axis=-1)).mean(axis=-1) / DIAGONAL
                best = int(np.argmin(errors))
                window = indices[best]
                forward[i, j, flip] = errors[best]
                bounds[i, j, flip] = [STARTS[window] / (SAMPLES - 1), ENDS[window] / (SAMPLES - 1)]
    return forward, bounds


def match_units(ids, anchor_pairs, costs, spans):
    best = costs.min(axis=2)
    seeds = {ids.index(row["expandedIndex"]): row["referenceStroke"] - 1
             for row in anchor_pairs if row["withinLimit"]}
    kinds = {i: "legacyHungarian" for i in seeds}
    remaining = [i for i in range(len(ids)) if i not in seeds]
    vacant = sorted(set(range(costs.shape[1])) - set(seeds.values()))
    if remaining and vacant:
        fragment = best[np.ix_(remaining, vacant)]
        # Prefer the largest number of admissible anchors, then minimize distance.
        rows, cols = linear_sum_assignment(np.where(fragment <= LIMIT, fragment, len(ids) + 1))
        for r, c in zip(rows, cols):
            if fragment[r, c] <= LIMIT:
                i = remaining[r]
                seeds[i] = vacant[c]
                kinds[i] = "fragmentHungarian"

    assignments = {}
    for i, unit_id in enumerate(ids):
        j = seeds[i] if i in seeds else int(best[i].argmin())
        tied = [int(index + 1) for index in np.flatnonzero(np.isclose(best[i], best[i, j], rtol=0, atol=1e-12))
                if index != j]
        accepted = bool(best[i, j] <= LIMIT and (i in seeds or not tied))
        assignments[unit_id] = dict(
            referenceStroke=j + 1, matchAccepted=accepted, method=kinds.get(i, "nearestFragment"),
            distance=float(best[i, j]), equallyCloseReferences=tied,
            otherReferencesWithinLimit=[int(k + 1) for k in np.flatnonzero(best[i] <= LIMIT) if k != j],
            directions=[dict(reversed=bool(flip), distance=float(costs[i, j, flip]),
                             referenceInterval=spans[i, j, flip].tolist()) for flip in range(2)],
        )
    return assignments


def pair_candidates(left, right, paths, geoms, assignments, scale):
    pair_ink = geoms[left].union(geoms[right])
    islands = polygons(pair_ink)
    options, checked = [], []
    for first, second in ((left, right), (right, left)):
        for a, b in product((0, 1), repeat=2):
            a_fit = assignments[first]["directions"][a]
            b_fit = assignments[second]["directions"][b]
            start = paths[first][0 if a else -1]
            end = paths[second][-1 if b else 0]
            distance = float(np.linalg.norm(start - end))
            normalized = float(np.linalg.norm((start - end) / scale) / DIAGONAL)
            p, q = Point(start), Point(end)
            same_island = any(part.covers(p) and part.covers(q) for part in islands)
            bridge = p if distance == 0 else LineString([start, end])
            covered = pair_ink.covers(bridge)
            direction_ok = (max(a_fit["distance"], b_fit["distance"]) <= LIMIT and
                            sum(a_fit["referenceInterval"]) < sum(b_fit["referenceInterval"]))
            row = dict(units=[first, second], reversed=[bool(a), bool(b)],
                       fromPoint=start.tolist(), toPoint=end.tolist(), distanceKage=distance,
                       normalizedDistance=normalized, sameInkIsland=bool(same_island),
                       withinEndpointLimit=bool(normalized <= LIMIT),
                       bridgeInPairInk=bool(covered), referenceDirection=bool(direction_ok))
            checked.append(row)
            if normalized <= LIMIT and same_island and covered and direction_ok:
                options.append(row)
    return options, checked


def components(links):
    pending = set(links)
    while pending:
        stack = [min(pending)]
        connected = set()
        while stack:
            node = stack.pop()
            if node in connected:
                continue
            connected.add(node)
            stack.extend(links[node] - connected)
        pending -= connected
        yield sorted(connected)


def chains(ids, links, options):
    """Commit an entire connected component only if it has one coherent chain."""
    outgoing, incoming = defaultdict(list), defaultdict(list)
    for option in options:
        left, right = option["units"]
        outgoing[left].append(option)
        incoming[right].append(option)
    groups, ambiguous, conflicts = [], [], []
    for connected in components({i: links[i] for i in ids}):
        if len(connected) == 1:
            groups.append((connected, []))
            continue
        if any(len(outgoing[i]) > 1 or len(incoming[i]) > 1 for i in connected):
            ambiguous.append(connected)
        else:
            start = [i for i in connected if not incoming[i]]
            links_in_order = []
            if len(start) == 1:
                order = start[:]
                while outgoing[order[-1]]:
                    link = outgoing[order[-1]][0]
                    links_in_order.append(link)
                    order.append(link["units"][1])
                if len(order) == len(connected) and all(
                        a["reversed"][1] == b["reversed"][0]
                        for a, b in zip(links_in_order, links_in_order[1:])):
                    groups.append((order, links_in_order))
                    continue
                conflicts.append(connected)
            else:
                ambiguous.append(connected)
        groups.extend(([i], []) for i in connected)
    return groups, ambiguous, conflicts


def group_outline(item, order, bridges, paths, geoms, assignments):
    direction_flags = ([bridges[0]["reversed"][0]] + [edge["reversed"][1] for edge in bridges]) if bridges else [
        min(assignments[order[0]]["directions"], key=lambda row: row["distance"])["reversed"]
        if assignments[order[0]]["directions"] else False]
    sources = []
    by_id = {u["expandedIndex"]: u for u in item["units"]}
    for index, flipped in zip(order, direction_flags, strict=True):
        unit = by_id[index]
        sources.append(dict(expandedIndex=index, reversed=flipped, type=unit["drawingType"],
                            designSkeleton=unit["designSkeleton"],
                            orientedPolyline=paths[index][::-1 if flipped else 1].tolist()))
    geometry = union_all([geoms[i] for i in order])
    # Certify again against the resulting stroke outline, independent of the candidate filter.
    for edge in bridges:
        a, b = edge["fromPoint"], edge["toPoint"]
        connector = Point(a) if a == b else LineString([a, b])
        edge["verifiedInMergedInk"] = bool(geometry.covers(connector))
    ref = assignments[order[0]]["referenceStroke"]
    return dict(referenceStroke=ref, matchAccepted=assignments[order[0]]["matchAccepted"],
                sourceUnits=sources, bridges=bridges, outline=geometry.__geo_interface__)


def process(item, old, review):
    drawn = [u for u in item["units"] if not u["nonDrawing"]]
    ids = [u["expandedIndex"] for u in drawn]
    paths = {u["expandedIndex"]: curve(u) for u in drawn}
    geoms = {u["expandedIndex"]: ink(u["outline"]) for u in drawn}
    full = ink(item["fullOutline"])
    meta, ref, canonical = reference(item["character"], item["variant"], item["aliasTarget"])
    for key in ("source", "referencePathCount", "referenceStrokeCount"):
        assert meta[key] == old["reference"][key], (item["id"], key)
    failures = set()
    groups = [([i], []) for i in ids]
    diagnostics = []
    baseline = None
    if canonical and drawn and not full.is_empty:
        baseline = legacy(list(paths.values()), ids, full, canonical, ref)
        assert baseline == old["legacy"], item["id"]
        actual = [sample(paths[i], full.bounds) for i in ids]
        expected = [sample(path, ref.bounds) for path in canonical]
        costs, spans = segment_costs(actual, expected)
        assignments = match_units(ids, baseline["assignedEitherDirection"], costs, spans)
        buckets = defaultdict(list)
        for i, row in assignments.items():
            if row["matchAccepted"]:
                buckets[row["referenceStroke"]].append(i)
            else:
                failures.add("ambiguity" if row["equallyCloseReferences"] and row["distance"] <= LIMIT else "other")
        groups = [([i], []) for i, row in assignments.items() if not row["matchAccepted"]]
        box = np.asarray(full.bounds).reshape(2, 2)
        scale = box[1] - box[0]
        for number, members in sorted(buckets.items()):
            if len(members) == 1:
                groups.append((members, []))
                continue
            accepted, checks = [], []
            links = {i: set() for i in members}
            for left, right in combinations(members, 2):
                options, checked = pair_candidates(left, right, paths, geoms, assignments, scale)
                checks.extend(checked)
                if options:
                    links[left].add(right)
                    links[right].add(left)
                    accepted.extend(options)
            proposed, ambiguous, conflicts = chains(members, links, accepted)
            groups.extend(proposed)
            reasons = set()
            if ambiguous:
                reasons.add("ambiguity")
            if conflicts:
                reasons.add("directionConflict")
            if sum(1 for _ in components(links)) > 1:
                partition = {i: j for j, part in enumerate(components(links)) for i in part}
                spanning = [c for c in checks if partition[c["units"][0]] != partition[c["units"][1]]]
                if any(c["withinEndpointLimit"] and c["sameInkIsland"] and c["bridgeInPairInk"] for c in spanning):
                    reasons.add("directionConflict")
                else:
                    reasons.add("notConnected")
            failures |= reasons
            diagnostics.append(dict(referenceStroke=number, units=members, failures=sorted(reasons),
                                    ambiguousComponents=ambiguous, conflictingComponents=conflicts,
                                    viableLinks=accepted, candidateLinksChecked=checks))
        if set(buckets) != set(range(1, len(canonical) + 1)):
            failures.add("other")
    else:
        assignments = {i: dict(referenceStroke=None, matchAccepted=False, directions=[]) for i in ids}
        failures.add("missingReference" if not canonical else "other")
    groups.sort(key=lambda group: min(group[0]))
    strokes = [group_outline(item, order, bridges, paths, geoms, assignments) for order, bridges in groups]
    covered_ids = sorted(u["expandedIndex"] for stroke in strokes for u in stroke["sourceUnits"])
    assert covered_ids == sorted(ids), item["id"]
    sequence = [stroke["referenceStroke"] if stroke["matchAccepted"] else None for stroke in strokes]
    count_match = len(strokes) == meta["referenceStrokeCount"]
    across_stroke_order = bool(canonical and sequence == list(range(1, len(canonical) + 1)))
    all_bridges = [edge for stroke in strokes for edge in stroke["bridges"]]
    result = dict(id=item["id"], character=item["character"], variant=item["variant"],
                  regionalStatus=item["regionalStatus"], aliasTarget=item["aliasTarget"],
                  reference=meta, referenceCompatibility=old["reference"]["compatibility"],
                  drawingUnitCount=len(ids), mergedStrokeCount=len(strokes), countMatchesReference=count_match,
                  referenceOrder=sequence, referenceOrderCorrect=across_stroke_order,
                  bridgeCount=len(all_bridges), falseMergeCount=sum(not b["verifiedInMergedInk"] for b in all_bridges),
                  failures=sorted(failures), priorReview=review, legacy=baseline,
                  assignments=assignments, groupDiagnostics=diagnostics, strokes=strokes,
                  nonDrawingOperations=[u["expandedIndex"] for u in item["units"] if u["nonDrawing"]])
    return result, (full, paths, geoms)
