import merge
def reorder(row):
    seq = row["referenceOrder"]
    count = row["reference"]["referenceStrokeCount"]
    target = list(range(1, count + 1)) if isinstance(count, int) else None
    complete = bool(target and len(seq) == count and None not in seq and sorted(seq) == target)
    row["originalReferenceOrder"] = seq[:]
    row["originalReferenceOrderCorrect"] = row["referenceOrderCorrect"]
    row["reordered"] = bool(complete and seq != target)
    if row["reordered"]:
        row["strokes"].sort(key=lambda stroke: stroke["referenceStroke"])
        row["referenceOrder"] = [stroke["referenceStroke"] for stroke in row["strokes"]]
        row["referenceOrderCorrect"] = row["referenceOrder"] == target
    return row
def run_merge(item):
    char, variant, alias = (item[k] for k in ("character", "variant", "aliasTarget"))
    meta, ref, paths = merge.reference(char, variant, alias)
    fallback = False
    if meta["status"] == "missing" and meta["source"].startswith("svgsJa/"):
        alternate, alt_shape, alt_paths = merge.reference(char, "CN", alias)
        if alt_paths:
            item = dict(item, variant="CN")
            meta, ref, paths = alternate, alt_shape, alt_paths
            fallback = True
    drawing = [u for u in item["units"] if not u["nonDrawing"]]
    full = merge.ink(item["fullOutline"])
    indices = [u["expandedIndex"] for u in drawing]
    curves = [merge.curve(u) for u in drawing]
    baseline = merge.legacy(curves, indices, full, paths, ref) if curves and paths and not full.is_empty else None
    old = dict(reference=dict(meta, compatibility="unreviewed"), legacy=baseline)
    result, _ = merge.process(item, old, item["humanReview"])
    result = reorder(result)
    result.update(variant=variant, referenceFallback=fallback)
    assert not result["falseMergeCount"], item["id"]
    return result, full
def frozen(item):
    # JP here selects the comparison SVG. The exported root stays the default uXXXX.
    japanese = dict(item, variant="JP")
    meta, ref, paths = merge.reference(item["character"], "JP", item["aliasTarget"])
    full = merge.ink(item["fullOutline"])
    drawing = [u for u in item["units"] if not u["nonDrawing"]]
    ids = [u["expandedIndex"] for u in drawing]
    curves = [merge.curve(u) for u in drawing]
    baseline = merge.legacy(curves, ids, full, paths, ref) if curves and paths and not full.is_empty else None
    row, geometry = merge.process(japanese, dict(reference=dict(meta, compatibility="unreviewed"),
                                                 legacy=baseline), item["humanReview"])
    return dict(reorder(row), variant="default", referenceFallback=False), geometry
