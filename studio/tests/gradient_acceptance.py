"""Check per-character paint across previews, short holds and all compact modes."""
import re

from general_acceptance import HERE, STYLE_HEADER, compose, staging
from general import GeneralPipeline
from projects import validate_settings


def main():
    root = HERE / ".studio"
    root.mkdir(exist_ok=True)
    header = STYLE_HEADER.replace("104,95,2,0,1,1,0", "100,100,0,0,1,2,0").replace(
        "52,&H00FFFFFF", "52,&H00000000")
    line = (r"Dialogue: 2,0:00:00.56,0:00:07.49,Han,,0,0,0,,"
            r"{\k30}此{\kf30}十{\K30}永{\ko40}必")
    with staging(root) as work:
        source = work / "source.ass"
        source.write_text(header + line + "\n", "utf-8-sig")
        pipeline = GeneralPipeline(source, work / "project", roles={"Han": "cn"},
                                   glyph_sources={"default": "animcjk", "styles": {}})
        for invalid in (1, "true", None, []):
            try:
                validate_settings({"outlineGradient": invalid}, pipeline.doc.styles,
                                  pipeline.roles, work / "config.json")
            except ValueError:
                continue
            raise AssertionError(invalid)

        def generate(settings):
            path = pipeline.work / pipeline.export(settings)["url"].lstrip("/")
            assert line.replace("Dialogue:", "Comment:") in path.read_text("utf-8-sig")
            return path

        def events(path):
            return [e.values for e in compose.ass(path).events if e.kind == "dialogue"]

        assert generate({}).read_bytes() == generate({"outlineGradient": False}).read_bytes()
        for mode in (False, True, "light", "fast", "paired"):
            settings = dict(writingDurationMs=500, compact=mode, outlineGradient=True)
            path = generate(settings)
            rows = events(path)
            audit = compose.read(path.parent / "frames/timeline.json")
            chars = audit["rows"][0]["chars"]
            assert len(rows) == audit["events"] and len(chars) == 4
            colors = dict(zip([compose.fmt(c["x"]) for c in chars], ["FFE775", "F7CAA0", "F0ADCB", "E890F6"]))
            holds = golds = pairs = 0
            for e in rows + events(path.parent / "frames/reference.ass"):
                assert e["layer"] == "2"
                text = e["text"]
                x = compose.POS.search(text)[1]
                parts = re.findall(r"\{([^}]*)\}", text)
                for i, tags in enumerate(parts):
                    if r"\bord0" in tags:
                        golds += 1
                        pairs += i
                        assert r"\1c&H60DFFF&" in tags and r"\blur3" not in tags
                        assert i == 0 or r"\blur0" in tags
                    else:
                        assert r"\1c&HFFFFFF&" in tags and r"\blur3" in tags
                        assert rf"\3c&H{colors[x]}&" in tags, tags
                        holds += e["end"] == "0:00:07.49"
            assert holds == 8 and golds > 0
            if mode == "paired":
                assert pairs == audit["pairedGold"] > 0
            with staging(work) as preview:
                partial = pipeline.compose_style(settings, preview, window=(.8, 1.01))
                assert events(partial) == [e for e in rows if compose.POS.search(e["text"])[1] in list(colors)[:2]]
        short = generate(dict(writingDurationMs=1, outlineGradient=True))
        assert len(events(short)) == 4 and all(r"\blur3" in e["text"] for e in events(short))
        mixed = work / "mixed.ass"
        line = line.replace("此", "此12").replace("0:00:07.49", "0:00:06.49")
        mixed.write_text(header + line +
                         "\nDialogue: 0,0:00:00.00,0:00:02.00,Sign,,0,0,0,,Label\n", "utf-8-sig")
        pipeline = GeneralPipeline(mixed, work / "mixed", roles={"Han": "cn"},
                                   glyph_sources={"default": "animcjk", "styles": {}})
        actual = events(generate(dict(outlineGradient=True, compact="paired")))
        label, = [e for e in actual if e["style"] == "Sign"]
        assert label["text"] == "Label"
        run, = [e["text"] for e in actual if e["effect"].startswith("hw-text:")]
        assert r"\1c&HFFFFFF&" in run and r"\blur3" in run
        assert run.endswith(r"{\3c&HFAD68F&}1{\3c&HF6C4A9&}2")
    print("PASS: gradient, overlaps, compact modes, reference, partial preview, short holds, off and validation")


if __name__ == "__main__":
    main()
