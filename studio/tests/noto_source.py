"""Local Noto source, mixed styles, missing glyph handling and libass regression."""
from pathlib import Path

from acceptance import HERE, compose, np, staging
from general import GeneralPipeline
from sources import frames, stage_fonts


def main():
    root = HERE / ".studio"
    root.mkdir(exist_ok=True)
    with staging(root) as work:
        fixture = (Path(__file__).parent / "fixtures/sources.ass").read_text("utf-8-sig")
        path = work / "sample.ass"
        path.write_text(fixture.replace("此中", "呼前声青").replace("永必あ々", "呼青あを"), encoding="utf8")
        project = GeneralPipeline(path, work, roles={"CN": "cn", "JP": "jp", "Kai": "jp"},
                                  glyph_sources={"default": "noto", "styles": {"Sign": "animcjk"}})
        prepared = project.fetch(print, network=False)
        assert all(item["ready"] and not item["editable"] for item in prepared)
        assert {(i["variant"], i["char"]) for i in prepared if i["audit"]["manual"]} == {
            ("-g", "前"), ("-g", "声"), ("-g", "青"), ("default", "青")}
        out = work / project.export({})["url"].lstrip("/")
        ref = out.parent / compose.REF
        raw = list(frames(out, stage_fonts(out.parent, project.font_paths())))
        expected = list(frames(ref, stage_fonts(ref.parent, project.font_paths())))
        assert len(raw) == len(expected) == 120 and raw[-12:] == expected[-12:]
        rows = compose.read(out.parent / "frames/timeline.json")["rows"]
        chars = [x for r in rows for x in r["chars"]]
        assert set("此十永必呼前声青あを") <= {x["char"] for x in chars}
        for x in chars:
            assert x["glyphSource"] == "noto" and x["maxGoldRatio"] < 1
            assert min(np.diff(x["bodyArea"]), default=0) >= -1e-9 and x["bodyArea"][-1] == 1

        # Toggle on the same pipeline to exercise the sweep cache as well as export keys.
        plain = work / project.export({"goldEnabled": False})["url"].lstrip("/")
        baseline = out.read_text("utf-8-sig").splitlines()
        body = [line for line in baseline if r"\clip(5," not in line]
        assert len(body) < len(baseline) and body == plain.read_text("utf-8-sig").splitlines()
        plain_rows = compose.read(plain.parent / "frames/timeline.json")["rows"]
        plain_chars = [x for r in plain_rows for x in r["chars"]]
        assert all(not x["goldWidth"] and x["maxGoldRatio"] == 0 for x in plain_chars)
        assert [x["bodyArea"] for x in chars] == [x["bodyArea"] for x in plain_chars]
        restored = work / project.export({"goldEnabled": True})["url"].lstrip("/")
        assert restored.read_bytes() == out.read_bytes()

        bad = work / "missing.ass"
        bad.write_text(fixture.replace("此中", chr(0x323AF)), encoding="utf8")
        pending = GeneralPipeline(bad, work, roles={"CN": "cn"},
                                  glyph_sources={"default": "mincho", "styles": {"CN": "noto"}})
        entry, = pending.fetch(print, network=False)
        assert not entry["ready"] and entry["status"] == "noto_failed" and entry["errors"]
        print("PASS Noto preparation, rendering, held frames and missing glyph")


if __name__ == "__main__":
    main()
