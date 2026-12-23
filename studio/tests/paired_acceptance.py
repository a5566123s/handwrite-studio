"""Same-cell libass runs must retain gold timing and avoid crossing neighbors."""
from collections import Counter, defaultdict
from itertools import pairwise

from general_acceptance import HERE, STYLE_HEADER, compose, staging
from general import GeneralPipeline
from light_draw import _ink
from paired_draw import paired_lines
from projects import validate_settings


def main():
    header = STYLE_HEADER.replace("104,95,2,0,1,1,0", "100,100,0,0,1,2,0")
    line = (r"Dialogue: 2,0:00:00.56,0:00:01.86,Han,,0,0,0,,"
            r"{\k30}此{\kf30}十{\K30}永{\ko40}必")
    root = HERE / ".studio"
    root.mkdir(exist_ok=True)
    with staging(root) as work:
        source = work / "source.ass"
        source.write_text(header + line + "\n", "utf-8-sig")
        pipeline = GeneralPipeline(source, work / "project", roles={"Han": "cn"},
                                   glyph_sources={"default": "animcjk", "styles": {}})

        def generate(mode):
            settings = {"writingDurationMs": 500, "compact": mode}
            validate_settings(settings, pipeline.doc.styles, pipeline.roles, work / "config.json")
            path = pipeline.work / pipeline.export(settings)["url"].lstrip("/")
            values = [e.values for e in compose.ass(path).events if e.kind == "dialogue"]
            cells = Counter()
            areas = defaultdict(list)
            holds = []
            for e in values:
                text = e["text"]
                xy = compose.POS.search(text)[0]
                key = (e["layer"], e["start"], e["end"], e["style"], xy)
                for part in text.split("{")[1:]:
                    tags, shape = part.split("}")
                    gold = "60DFFF" in tags
                    cells[key, gold] += 1
                    if not gold:
                        areas[xy].append(_ink(shape).area)
                if e["end"] == "0:00:01.86":
                    holds.append(e)
            timeline = compose.read(path.parent / "frames/timeline.json")
            assert len(values) == timeline["events"]
            return cells, holds, timeline, areas

        base, holds, timeline, _ = generate("fast")
        result, final, audit, areas = generate("paired")
        assert result == base and holds == final and len(holds) == 4
        assert audit["rows"] == timeline["rows"]
        assert audit["pairedGold"] == timeline["events"] - audit["events"] > 0
        assert all(a <= b for samples in areas.values() for a, b in pairwise(samples))

        prefix = r"Dialogue: 2,0:00:00.56,0:00:00.60,Han,,0,0,0,hw-gen:line-1,{\an7\pos(10,20)"
        body = prefix + r"\p5\clip(9,9,21,21)}m 0 -160 l 160 -160 160 0"
        gold = prefix + r"\bord0\1c&H60DFFF&\p5\clip(10,10,15,15)}m 0 -160 l 80 -160 80 -80"
        doc = pipeline.doc
        assert paired_lines([body, gold], doc) == [
            body + r"{\bord0\1c&H60DFFF&\pbo-80}m -160 -160 l -80 -160 -80 -80"]
        for rows in ([body, body.replace("10,20", "11,20"), gold],
                     [body, gold.replace("00.60", "00.61")],
                     [body, gold.replace("10,10,15", "8,10,15")],
                     [body, gold, gold], [body, gold.replace("hw-gen:", "hw-text:")]):
            assert paired_lines(rows, doc) == rows
        doc.styles["Han"]["spacing"] = "2"
        assert paired_lines([body, gold], doc) == [body, gold]
    print("PASS: independent timed gold, area, final holds, clip, order and fallback")


if __name__ == "__main__":
    main()
