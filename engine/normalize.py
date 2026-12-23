from collections import Counter
from shapely import union_all
from shapely.geometry import mapping, shape
import measure
from measure import ink
def part(ids, points, outlines, **details):
    return dict(sourceUnits=ids, polyline=points, outline=mapping(union_all([outlines[i] for i in ids])), **details)

def materialize(record, raw, char, variant, source, path, review=None):
    rings = {u["expandedIndex"]: u["outline"] for u in raw["units"] if u["outline"]}
    assert Counter(map(str, raw["fullOutline"])) == Counter(str(r) for group in rings.values() for r in group)
    outlines = {index: ink(group) for index, group in rings.items()}
    strokes = []
    for stroke in record["strokes"]:
        if variant == "kana":
            parts = stroke["parts"]
        elif source == "agent":
            ids = [unit["expandedIndex"] for unit in stroke["sourceUnits"]]
            lifts = {join["pair"] for join in record["joins"] if join["op"] == "lift"}
            groups = [[ids[0]]]
            for left, right in zip(ids, ids[1:]):
                if f"{left}>{right}" in lifts:
                    groups.append([])
                groups[-1].append(right)
            parts = [part(group, points, outlines)
                     for group, points in zip(groups, stroke["parts"], strict=True)]
        else:
            units = stroke["sourceUnits"]
            points = [point for unit in units for point in unit["orientedPolyline"]]
            parts = [dict(sourceUnits=[u["expandedIndex"] for u in units],
                          polyline=points, outline=stroke["outline"])]
        lifts = [dict(up=left["polyline"][-1], down=right["polyline"][0])
                 for left, right in zip(parts, parts[1:])]
        outline = stroke.get("outline")
        if outline is None:
            outline = mapping(union_all([shape(p["outline"]) for p in parts]))
        strokes.append(dict(referenceStroke=stroke["referenceStroke"], outline=outline,
                            partCount=len(parts), parts=parts, lifts=lifts,
                            matchSource=source, sourceUnits=stroke.get("sourceUnits")))
    used = [i for stroke in strokes for p in stroke["parts"] for i in p["sourceUnits"]]
    assert sorted(used) == sorted(rings), (variant, char)
    assert source == "provisional" or [s["referenceStroke"] for s in strokes] == list(range(1, len(strokes)+1)), char
    for stroke in strokes:
        for p in stroke["parts"]:
            geometry = shape(p["outline"])
            expected = union_all([outlines[i] for i in p["sourceUnits"]])
            assert geometry.is_valid and geometry.area > 0, (variant, char)
            assert geometry.symmetric_difference(expected).area < 1e-8, (variant, char)
    item = dict(character=char, group=variant, source=source, passed=source != "provisional",
                provenance=path, reference=record.get("reference"), fullOutline=raw["fullOutline"],
                referenceOrder=[s["referenceStroke"] for s in strokes], strokes=strokes)
    if review:
        item["review"] = review
    return item
