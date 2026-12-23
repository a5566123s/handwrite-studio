"""A project-local KAGE overlay backed by the archived probe and merge gates."""

from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path
import subprocess
from tempfile import NamedTemporaryFile

from runtime import HERE, LIBRARY, staging, native_modules
from glyphs import GlyphLibrary, frozen_checks, gates, glyph_id, reference_for
from compose import read, save

def atomic_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as file:
        temporary = Path(file.name)
    try:
        save(temporary, value)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


@lru_cache(maxsize=1)
def frozen_mergers():
    from mergers import run_merge, frozen
    from fetch import coverage, alias_target, load
    return run_merge, frozen, coverage, alias_target, load


def component_graph(root, cache, network):

    _, _, coverage, alias_target, load = frozen_mergers()
    cache.mkdir(parents=True, exist_ok=True)
    pending, entries = {root}, {}
    sources = [cache, LIBRARY / "components"]

    def lookup(id):
        item = next((entry for directory in sources if (file := directory / f"{id}.json").is_file()
                     and (entry := read(file))["status"] == "ok"), None)
        return item or load(id, not network, cache)

    with ThreadPoolExecutor(max_workers=5) as worker:
        while pending:
            batch = list(worker.map(lookup, sorted(pending)))
            entries.update((item["id"], item) for item in batch)
            pending = {child for item in batch for child in item["dependencies"]} - entries.keys()
    dependencies, problems = coverage(root, entries)
    return entries, dependencies, problems, alias_target(root, entries)


def proposal(result):
    return {"strokes": [[[-u["expandedIndex"] if u["reversed"] else u["expandedIndex"]
                         for u in stroke["sourceUnits"]]] for stroke in result["strokes"]], "reroute": []}


def automatic_pass(result):
    return result["countMatchesReference"] and result["referenceOrderCorrect"] and not result["falseMergeCount"]


class WorkingLibrary(GlyphLibrary):
    def __init__(self, work, root=None, node="node"):
        super().__init__(root or LIBRARY)
        self.work = work
        self.work.mkdir(parents=True, exist_ok=True)
        self.node = node

    def record_path(self, variant, char):
        if variant not in self.entries or len(char) != 1:
            raise ValueError("无效字形编号")
        return self.work / variant / (glyph_id(variant, char) + ".json")

    def record(self, variant, char):
        path = self.record_path(variant, char)
        return read(path) if path.is_file() else None

    def unit_path(self, variant, char):
        path = self.work / "units" / variant / (glyph_id(variant, char) + ".json")
        return path if path.is_file() else super().unit_path(variant, char)

    def base(self, variant, char):
        record = self.record(variant, char)
        if record is not None and record.get("glyph"):
            return record["glyph"]
        return super().base(variant, char)

    def original_ops(self, variant, char):
        record = self.record(variant, char)
        return record["ops"] if record is not None else super().original_ops(variant, char)

    def status(self, variant, char, manual):
        record = self.record(variant, char)
        key = variant, char
        entry = self.entries[variant].get(char)
        if key in manual:
            name, ready, errors = "manual", True, []
        elif record is not None:
            name, ready, errors = record["status"], bool(record.get("glyph")), record.get("errors", [])
        elif entry:
            name, ready, errors = entry["source"], True, []
        else:
            name, ready, errors = "missing", False, []
        return dict(variant=variant, char=char, id=glyph_id(variant, char), status=name, ready=ready,
                    editable=self.unit_path(variant, char) is not None, errors=errors,
                    projectGlyph=record is not None or key in manual)

    def listing(self, manual):
        base = super().listing(manual)
        for variant in self.entries:
            for path in (self.work / variant).glob("*.json"):
                record = read(path)
                base["glyphs"].append(self.status(variant, record["char"], manual))
        return base

    def prepare(self, variant, char, network):
        path = self.record_path(variant, char)
        current = self.record(variant, char)
        if current is not None and current["status"] in ("auto", "repair", "no_reference"):
            return
        status = dict(char=char, status="fetch_failed", errors=[])
        try:
            self.collect(variant, char, network, status)
        except (AssertionError, OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
            status["errors"] = [str(exc) or type(exc).__name__]
        atomic_json(path, status)

    def collect(self, variant, char, network, status):
        bundle = self.graph(variant, char, network, status)
        if bundle is None:
            return
        raw = self.stock_units(bundle)
        self.set_units(variant, char, raw)
        atomic_json(self.work / "graphs" / variant / (glyph_id(variant, char) + ".json"), bundle)
        self.merge(variant, char, raw, status)

    def graph(self, variant, char, network, status):
        gid = glyph_id(variant, char)
        entries, dependencies, problems, alias = component_graph(gid, self.work / "cache", network)
        if problems:
            status["errors"] = [f"{name} · {reason}" for name, reason in problems.items()]
            return None
        root = dict(id=gid, character=char, variant="CN" if variant == "-g" else "default",
                    status="ok", dependencies=dependencies, problems={}, aliasTarget=alias, regionalStatus="exactId")
        return {"root": root, "entries": entries}

    def stock_units(self, bundle):
        with staging(self.work) as stage:
            source, target = stage / "bundle.json", stage / "units.json"
            save(source, bundle)
            command = [self.node, str(HERE / "export_units.mjs"), str(source), str(target)]
            process = subprocess.run(command, capture_output=True, text=True, encoding="utf8", timeout=60)
            if process.returncode:
                raise ValueError(process.stderr.strip().splitlines()[-1] if process.stderr.strip() else "KAGE 展开失败")
            raw = read(target)
        checks = raw["check"]
        if checks["findings"] or not checks["separatedPrimitivesIdentical"]:
            raise ValueError("KAGE 原语校验失败 " + " / ".join(checks["findings"]))
        return raw

    def set_units(self, variant, char, raw):
        atomic_json(self.work / "units" / variant / (glyph_id(variant, char) + ".json"), raw)

    def merge(self, variant, char, raw, status):
        run_merge, frozen, *_ = frozen_mergers()
        status["ops"] = {"strokes": [[[u["expandedIndex"]]] for u in raw["units"] if not u["nonDrawing"]],
                         "reroute": []}
        meta, _, reference = reference_for(variant, char, raw)
        if not reference:
            status.update(status="no_reference", errors=["缺少可用参考笔：" + meta["source"]])
            return
        status["status"] = "repair"
        try:
            result, _ = (run_merge if variant == "-g" else frozen)(raw)
            status["ops"] = proposal(result)
            if not automatic_pass(result):
                status["errors"] = result["failures"] or ["笔数、顺序或桥接需手修"]
                return
            report, glyph = gates(self, variant, char, status["ops"], new=True)
            if not report["passed"]:
                status["errors"] = report["errors"]
                return
            # Verify the project glyph can be swept at the standard native width before offering it.
            from pipeline import GEOMETRY_LOCK, compose
            native = native_modules()[0]
            with GEOMETRY_LOCK:
                native.render.prepare_glyph(native.native_glyph(
                    glyph, self.native_outline(variant, char, compose.DEFAULT["kage"])))
            status.update(status="auto", glyph=dict(glyph, source="auto", provenance="studio/auto"))
        except (AssertionError, ValueError, KeyError) as exc:
            status["errors"] = [str(exc) or "字形校验失败"]

    @lru_cache(maxsize=128)
    def _native_outline(self, variant, char, y, t):

        gid = glyph_id(variant, char)
        graph = self.work / "graphs" / variant / (gid + ".json")
        if not graph.exists():
            graph = self.root / "graphs" / variant / (gid + ".json")
        with staging(self.work) as stage:
            output = stage / "native.json"
            command = [self.node, str(HERE / "export_native.mjs"),
                       str(y), str(t), str(output), variant, str(graph), str(self.unit_path(variant, char))]
            process = subprocess.run(command, capture_output=True, text=True, encoding="utf8", timeout=120)
            if process.returncode:
                raise ValueError(process.stderr.strip()[:900] or "KAGE 原生轮廓生成失败")
            return read(output)["rendered"][variant][gid]

    def native_outline(self, variant, char, settings):
        return self._native_outline(variant, char, settings["kMinWidthY"], settings["kMinWidthT"])


class GothicLibrary(WorkingLibrary):
    def __init__(self, work, mincho, width):
        super().__init__(work, mincho.root, mincho.node)
        self.mincho = mincho
        self.width = width

    def base(self, variant, char):
        record = self.record(variant, char)
        if not record or not record.get("glyph"):
            raise KeyError((variant, char))
        return record["glyph"]

    def unit_path(self, variant, char):
        path = self.work / "units" / variant / (glyph_id(variant, char) + ".json")
        return path if path.is_file() else None

    def status(self, variant, char, manual):
        item = super().status(variant, char, manual)
        if self.record(variant, char) is None and (variant, char) not in manual:
            item.update(status="missing", ready=False)
        item["source"] = "gothic"
        return item

    def listing(self, manual):
        return {"missing": [], "glyphs": [
            self.status(variant, read(path)["char"], manual)
            for variant in self.entries for path in sorted((self.work / variant).glob("*.json"))]}

    def collect(self, variant, char, network, status):
        from glyph_sources import GOTHIC
        from pipeline import GEOMETRY_LOCK

        bundle = self.mincho.graph(variant, char, network, status)
        if bundle is None:
            return
        with staging(self.work) as stage:
            graph, stock, output = (stage / name for name in ("graph.json", "stock.json", "gothic.json"))
            save(graph, bundle)
            path = self.mincho.unit_path(variant, char)
            if path is None:
                save(stock, self.stock_units(bundle))
                path = stock
            command = [self.node, str(HERE / "export_native.mjs"),
                       str(self.width), "0", str(output), variant, str(graph), str(path), "1"]
            process = subprocess.run(command, capture_output=True, text=True, encoding="utf8", timeout=120)
            if process.returncode:
                raise ValueError(process.stderr.strip()[:900] or "KAGE ゴシック轮廓生成失败")
            raw = read(output)
        self.set_units(variant, char, raw)
        status["ops"] = {"strokes": [[[u["expandedIndex"]]] for u in raw["units"] if not u["nonDrawing"]],
                         "reroute": []}
        if not reference_for(variant, char, raw)[2]:
            status.update(status="no_reference", errors=["缺少可用 AnimCJK 参考笔顺"])
            return
        status["status"] = "repair"
        try:
            candidates = [self.mincho.original_ops(variant, char)]
        except (KeyError, FileNotFoundError):
            candidates = []
        if variant != "kana" or not candidates:
            cn, jp, *_ = frozen_mergers()
            try:
                result, _ = (cn if variant == "-g" else jp)(raw)
                candidates.append(proposal(result))
            except (AssertionError, KeyError, ValueError):
                pass
        for ops in candidates or [status["ops"]]:
            status["ops"] = ops
            report, glyph = gates(self, variant, char, ops, regional_ink=True)
            status.update(errors=report["errors"], audit=report["audit"])
            if report["passed"]:
                native = native_modules()[0]
                try:
                    with GEOMETRY_LOCK:
                        native.render.prepare_glyph(native.native_glyph(glyph, self.native_outline(variant, char, {})))
                except (AssertionError, KeyError, ValueError) as exc:
                    status["errors"] = [f"ゴシック扫掠覆盖未通过：{exc}"]
                    continue
                status.update(status="auto", glyph=dict(glyph, source="auto", provenance=f"studio/{GOTHIC}"))
                return

    def native_outline(self, variant, char, settings):
        raw = read(self.unit_path(variant, char))
        return dict(fullOutline=raw["fullOutline"], units=[u["outline"] for u in raw["units"]])
