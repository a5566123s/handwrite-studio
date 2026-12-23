from shapely import LineString, union_all
from shapely.geometry import mapping
from measure import ink
import render
def native_glyph(base, geometry):
    rings = {i: group for i, group in enumerate(geometry["units"], 1) if group}
    assert sorted(i for s in base["strokes"] for p in s["parts"] for i in p["sourceUnits"]) == sorted(rings)
    units = {i: ink(group) for i, group in rings.items()}
    strokes = []
    bridge_losses = []
    for stroke in base["strokes"]:
        parts = []
        stroke_outlines = []
        for p in stroke["parts"]:
            outline = union_all([units[i] for i in p["sourceUnits"]])
            assert outline.is_valid and outline.area > 0, base["character"]
            stroke_outlines.append(outline)
            parts.append(dict(p, outline=mapping(outline)))
            for bridge in p.get("bridges", ()):
                a, b = bridge["points"]
                if a != b:
                    escaped = LineString([a,b]).difference(outline).length
                    if escaped > 1e-8:
                        bridge_losses.append([stroke["referenceStroke"], bridge["units"], escaped])
        strokes.append(dict(stroke, parts=parts, outline=mapping(union_all(stroke_outlines))))
    assert not bridge_losses, (base["character"], bridge_losses)
    return dict(base, strokes=strokes, fullOutline=geometry["fullOutline"])
