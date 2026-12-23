"""Index the archived units and adapt coordinate-free edits to the frozen checks."""

from collections import Counter
from functools import lru_cache


from types import FunctionType

import numpy as np

from shapely.geometry import mapping, shape

from runtime import LIBRARY
from compose import read


@lru_cache
def frozen_checks():
    import check, parts as kana
    assert (check.M.LIMIT, check.M.SAMPLES) == (.11, 64)
    return check, kana


def glyph_id(variant, char):
    return f"u{ord(char):04x}" + ("-g" if variant == "-g" else "")


def join_id(left, right):
    return f"{abs(left)}>{abs(right)}"


class GlyphLibrary:
    def __init__(self, root=LIBRARY):
        self.root = root
        self.entries = read(root / "index.json")["variants"]
        self.units = {}
        self.missing = []
        for variant, chars in self.entries.items():
            for char in chars:
                gid = glyph_id(variant, char)
                path = self.root / "units" / variant / (gid + ".json")
                if not path.is_file():
                    path = None
                if path is None:
                    self.missing.append({"variant": variant, "char": char, "id": gid})
                else:
                    self.units[variant, gid] = path

    @lru_cache(maxsize=400)
    def base(self, variant, char):
        return read(self.root / self.entries[variant][char]["file"])

    def unit_path(self, variant, char):
        return self.units.get((variant, glyph_id(variant, char)))

    @lru_cache(maxsize=96)
    def details(self, variant, char):
        check, _ = frozen_checks()
        m = check.M
        path = self.unit_path(variant, char)
        if path is None:
            raise ValueError("该字形尚无 KAGE 单元")
        raw = read(path)
        units = {u["expandedIndex"]: u for u in raw["units"] if not u["nonDrawing"]}
        curves = {k: m.curve(u) for k, u in units.items()}
        fills = {k: m.ink(u["outline"]) for k, u in units.items()}
        full = m.ink(raw["fullOutline"])
        meta, reference, paths = reference_for(variant, char, raw)
        expected = np.array([m.sample(p, reference.bounds) for p in paths])
        return path, units, curves, fills, full, meta, reference, paths, expected, raw

    def original_ops(self, variant, char):
        glyph = self.base(variant, char)
        return {k: glyph["ops"][k] for k in ("strokes", "reroute")}

    def kana_ops(self, char):
        return getattr(self, "mincho", self).base("kana", char)["ops"]

    def listing(self, manual):
        return {"missing": self.missing, "glyphs": [
            {"variant": v, "char": c, "id": glyph_id(v, c),
             "status": "manual" if (v, c) in manual else e["source"],
             "editable": (v, glyph_id(v, c)) in self.units}
            for v, entries in self.entries.items() for c, e in entries.items()]}

    def view(self, variant, char, manual):
        path, units, curves, fills, full, meta, reference, paths, _, _ = self.details(variant, char)
        saved = manual.get((variant, char))
        try:
            glyph = saved["glyph"] if saved else self.base(variant, char)
        except KeyError:
            glyph = {"source": "repair" if paths else "no_reference", "strokes": []}
        label = path.name
        return {"id": glyph_id(variant, char), "char": char, "variant": variant,
                "status": glyph["source"], "source": label,
                "savedAt": saved["savedAt"] if saved else None, "bounds": full.bounds,
                "outline": mapping(full), "units": [
                    {"id": k, "outline": mapping(fills[k]), "native": curves[k].tolist()} for k in units],
                "reference": meta, "referenceBounds": reference.bounds if paths else None,
                "referencePaths": [p.tolist() for p in paths],
                "ops": saved["ops"] if saved else self.original_ops(variant, char),
                "parts": [[p["polyline"] for p in s["parts"]] for s in glyph["strokes"]]}


def reference_for(variant, char, raw):
    check, _ = frozen_checks()
    return check.M.reference(char, "CN" if variant == "-g" else "JP", raw["aliasTarget"])


def validate_ops(ops, units):
    if not isinstance(ops, dict) or set(ops) != {"strokes", "reroute"}:
        raise ValueError("操作需要 strokes 和 reroute")
    strokes, reroute = ops["strokes"], ops["reroute"]
    if not isinstance(strokes, list) or not strokes:
        raise ValueError("至少需要一笔")
    for stroke in strokes:
        if not isinstance(stroke, list) or not stroke:
            raise ValueError("每笔至少需要一个 part")
        for part in stroke:
            if not isinstance(part, list) or not part or any(type(i) is not int or abs(i) not in units for i in part):
                raise ValueError("每个 part 只接受非空的有符号单元编号")
    ids = [abs(i) for stroke in strokes for part in stroke for i in part]
    adjacent = {join_id(a, b) for stroke in strokes for part in stroke for a, b in zip(part, part[1:])}
    if not isinstance(reroute, list) or any(not isinstance(k, str) or k not in adjacent for k in reroute):
        raise ValueError("改道必须指定同一 part 中相邻的两个单元")
    return Counter(ids) == Counter(units.keys())


def bridge_segments(part, chain, curves, joins, check, fills):
    """Retain the verified legs so native_glyph can check them at render width."""
    for a, b in zip(chain, chain[1:]):
        left, right = abs(a), abs(b)
        p, q = curves[left][::1 if a > 0 else -1], curves[right][::1 if b > 0 else -1]
        join = joins[join_id(a, b)]
        if "shared" in join:
            shared = join["shared"]
            adjusted = (fills[left].covers(check.edge(p[-2], shared))
                        and fills[right].covers(check.edge(shared, q[1])))
            points = [p[-2].tolist(), shared, q[1].tolist()] if adjusted else [p[-1].tolist(), shared, q[0].tolist()]
        else:
            points = [p[-1].tolist(), q[0].tolist()]
        for start, end in zip(points, points[1:]):
            part["bridges"].append({"units": [left, right], "points": [start, end]})


def materialize(variant, char, details, groups, checked, check):
    _, units, curves, fills, _, meta, _, _, _, raw = details
    from normalize import part, materialize as normalize

    joins = {j["pair"]: j for j in checked["joins"]}
    strokes = []
    for n, (stroke, groups_for_stroke) in enumerate(zip(checked["strokes"], groups, strict=True), 1):
        parts = []
        for chain, polyline in zip(groups_for_stroke, stroke["parts"], strict=True):
            p = part([abs(i) for i in chain], polyline, fills, bridges=[])
            bridge_segments(p, chain, curves, joins, check, fills)
            parts.append(p)
        strokes.append(dict(referenceStroke=n, parts=parts))
    return normalize(dict(reference=meta, strokes=strokes), raw, char, "kana", "manual",
                     "studio/manual") | {"group": variant}


def kana_verifier(kana, check, groups, checked, details, requested):
    """Pass server-routed parts through the frozen kana proof and raster audit."""
    _, _, curves, fills, _, _, _, _, _, _ = details
    joins = {j["pair"]: j for j in checked["joins"]}
    routes = {tuple(chain): points for stroke, result in zip(groups, checked["strokes"], strict=True)
              for chain, points in zip(stroke, result["parts"], strict=True)}

    def part(units, chain):
        result = kana.part(units, chain)
        selected = {join_id(a, b) for a, b in zip(chain, chain[1:])} & requested
        if not selected:
            return result
        bridges = {"bridges": []}
        bridge_segments(bridges, chain, curves, joins, check, fills)
        instroke = shape(result["outline"])
        native_rings = list(kana.rings(units, chain))
        for bridge in result["bridges"]:
            left, right = bridge["units"]
            key = join_id(left, right)
            if key not in selected:
                continue
            legs = [b["points"] for b in bridges["bridges"] if b["units"] == [left, right]]
            bridge["inside"] = (
                not bridge["inside"] and "shared" in joins[key]
                and all(kana.covered(a, b, native_rings) and kana.check(a, b, instroke) for a, b in legs)
            )
            bridge["route"] = legs
        result["polyline"] = routes[tuple(chain)]
        result["bridges"] = [dict(units=b["units"], points=leg, inside=b["inside"])
                             for b in result["bridges"] for leg in b.get("route", [b["points"]])]
        return result

    return FunctionType(kana.verify.__code__, dict(vars(kana), part=part))


def gates(library, variant, char, ops, *, new=False, regional_ink=False):
    check, kana = frozen_checks()
    details = library.details(variant, char)
    _, units, curves, fills, full, meta, _, paths, expected, raw = details
    unique = validate_ops(ops, units)
    groups = ops["strokes"]
    count_ok = bool(paths) and len(groups) == len(paths)
    missing = not paths
    checks = {"reference": not missing, "count": count_ok, "unique": unique,
              "order": None, "direction": None, "bridges": None, "outline": None}
    audit = {}
    errors = []
    if missing:
        errors.append(f"缺少可用参考笔：{meta['source']}")
    elif not count_ok:
        errors.append(f"笔数 {len(groups)}/{len(paths)}")
    if not unique:
        errors.append("单元重复或遗漏")
    if unique:
        ordered = [abs(i) for stroke in groups for part in stroke for i in part]
        rings = [r for i in ordered for r in units[i]["outline"]]
        identical = Counter(map(str, rings)) == Counter(map(str, raw["fullOutline"]))
        equal = identical and check.M.ink(sorted(rings)).equals(check.M.ink(sorted(raw["fullOutline"])))
        checks["outline"] = equal
        if equal:
            audit = {"iou": 1, "coverage": 1, "falseMerges": None}
        else:
            errors.append("KAGE 原语并集不等于完整字形")
    if not count_ok or not unique or not checks["outline"]:
        return dict(passed=False, checks=checks, errors=errors, audit=audit, parts=[]), None

    joins = {key: "reroute" for key in ops["reroute"]}
    seq = []
    for stroke in groups:
        seq.append([i for part in stroke for i in part])
        joins.update({join_id(a[-1], b[0]): "lift" for a, b in zip(stroke, stroke[1:])})

    if variant == "kana":
        new = new or char not in library.entries["kana"]
        original = {} if new else library.kana_ops(char)
        prefix = original.get("requiredStart", {})
        for n, start in prefix.items():
            if seq[int(n)-1][:len(start)] != start:
                errors.append(f"第 {n} 笔起笔须沿用 {start}")
        verify = kana.verify
        if not errors and ops["reroute"]:
            try:
                checked = check.evaluate(seq, curves, fills, full, expected, joins)
                verify = kana_verifier(kana, check, groups, checked, details, set(ops["reroute"]))
            except AssertionError:
                errors.append("改道需要一处未通过的直桥")
        if not errors:
            result, record = verify(char, dict(original, strokes=groups),
                                    lambda _: (units, full, details[6], paths, meta))
            errors.extend(result["errors"])
            direction_ok = True
            reference_library = library.mincho if regional_ink else library
            approved_paths = expected if new else [
                np.array(kana.samples(s["parts"], full.bounds)) for s in reference_library.base(variant, char)["strokes"]]
            for stroke, forward in zip(record["strokes"], approved_paths, strict=True):
                actual = np.array(kana.samples(stroke["parts"], full.bounds))
                if np.linalg.norm(actual-forward, axis=1).mean() > np.linalg.norm(actual[::-1]-forward, axis=1).mean():
                    errors.append(f"第 {stroke['referenceStroke']} 笔方向与冻结假名路线相反")
                    direction_ok = False
            checks.update(order=result["order"] == list(range(1, len(paths)+1)),
                          direction=direction_ok, bridges=all(b["inside"] for b in result["bridges"]),
                          outline=result["iou"] == result["coverage"] == 1 and not result["alphaDiff"]
                          and not result["vectorXor"])
            audit.update(iou=result["iou"], coverage=result["coverage"])
            from normalize import materialize as normalize
            glyph = normalize(record, raw, char, variant, "manual", "studio/manual") if not errors else None
            parts = [[p["polyline"] for p in s["parts"]] for s in record["strokes"]]
            audit["falseMerges"] = sum(not b["inside"] for b in result["bridges"])
            return dict(passed=not errors, checks=checks, errors=errors, audit=audit, parts=parts), glyph
        return dict(passed=False, checks=checks, errors=errors, audit=audit, parts=[]), None

    try:
        checked = check.evaluate(seq, curves, fills, full, expected, joins)
    except AssertionError:
        errors.append("改道需要一处未通过的直桥；已合格的直桥请使用连接")
        checks["bridges"] = False
        return dict(passed=False, checks=checks, errors=errors, audit=audit, parts=[]), None
    errors.extend(checked["errors"])
    order_ok = checked["referenceOrder"] == list(range(1, len(paths)+1))
    invalid = [j for j in checked["joins"] if j["op"] != "lift" and not j["direct"] and "shared" not in j]
    checks.update(order=order_ok, direction=not any(e.startswith(("U", "S")) for e in errors),
                  bridges=not invalid)
    audit["falseMerges"] = len(invalid)
    glyph = materialize(variant, char, details, groups, checked, check) if not errors else None
    return dict(passed=not errors, checks=checks, errors=errors, audit=audit,
                parts=[s["parts"] for s in checked["strokes"]]), glyph
