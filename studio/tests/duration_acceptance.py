"""Regression tests for fixed-duration writing on the general source pipeline."""
from fractions import Fraction
from math import ceil

from general_acceptance import HERE, STYLE_HEADER, compose, staging
from general import GeneralPipeline
from projects import validate_settings


def main():
    line = (r"Dialogue: 2,0:00:00.56,0:00:01.86,Han,,0,0,0,,"
            r"{\k30}此{\kf30}十{\K30}永{\ko40}必")
    raw = (STYLE_HEADER + line + "\n").encode("utf-8-sig")
    root = HERE / ".studio"
    root.mkdir(exist_ok=True)
    with staging(root) as work:
        source = work / "song.ass"
        source.write_bytes(raw)
        pipeline = GeneralPipeline(source, work / "project", roles={"Han": "cn"},
                                   glyph_sources={"default": "animcjk", "styles": {}})
        for invalid in (True, False, 0, -10, 1.2, "500"):
            try:
                validate_settings({"writingDurationMs": invalid}, pipeline.doc.styles,
                                  pipeline.roles, work / "config.json")
            except ValueError:
                continue
            raise AssertionError(invalid)

        def generate(settings):
            result = pipeline.export(settings)
            path = pipeline.work / result["url"].lstrip("/")
            text = path.read_text("utf-8-sig")
            assert line.replace("Dialogue:", "Comment:") in text
            events = [event.values for event in compose.ass(path).events if event.kind == "dialogue"]
            assert all(e["layer"] == "2" and e["end"] <= "0:00:01.86" for e in events)
            return path.read_bytes(), compose.read(path.parent / "frames/timeline.json"), events

        default = generate({})
        assert default == generate({"writingDurationMs": None})
        assert "writingDurationMs" not in default[1]
        windows = [[56, 86], [86, 116], [116, 146], [146, 186]]
        def centiseconds(time):
            return int(time.rsplit(":", 1)[1].replace(".", ""))

        def cell_events(events, x):
            return [e for e in events if compose.POS.search(e["text"])[1] == compose.fmt(x)]

        for ms in (500, 123, 1000, 1):
            _, audit, events = generate({"writingDurationMs": ms})
            assert audit["writingDurationMs"] == ms
            chars = audit["rows"][0]["chars"]
            assert [g["window"] for g in chars] == windows
            for g, (start, _) in zip(chars, windows):
                end_ms = min(start * 10 + ms, 1860)
                assert g["animationWindowMs"] == [start * 10, end_ms]
                first = ceil(start / pipeline.sample_step)
                last = ceil(Fraction(end_ms, 10) / pipeline.sample_step) - 1
                cell = cell_events(events, g["x"])
                assert min(centiseconds(e["start"]) for e in cell) == start
                hold, = [e for e in cell if e["end"] == "0:00:01.86"]
                original, = [e for e in cell_events(default[2], g["x"]) if e["end"] == "0:00:01.86"]
                assert hold["text"] == original["text"]
                hold_start = start if last <= first else int(last * pipeline.sample_step)
                assert centiseconds(hold["start"]) == hold_start
                assert all(centiseconds(e["end"]) <= hold_start for e in cell if e != hold)
                if last <= first:
                    assert g["shortWindow"]
                else:
                    assert g["frames"] == [first, last] and g["bodyArea"][-1] == 1
                    assert g["parts"][0]["window"][0] == start
                    assert abs(g["parts"][-1]["window"][1] * 10 - end_ms) < 1e-6
            if ms == 500:
                active = [e for e in events if e["start"] <= "0:00:00.90" < e["end"]]
                assert len({compose.POS.search(e["text"])[1] for e in active if "60DFFF" in e["text"]}) == 2
                for mode in (True, "light", "fast"):
                    _, other, compact = generate({"compact": mode, "writingDurationMs": ms})
                    assert audit == other
                    assert [{k: v for k, v in e.items() if k != "text"} for e in events] == [
                        {k: v for k, v in e.items() if k != "text"} for e in compact]
        assert source.read_bytes() == raw
        print("PASS: duration, overlaps, original windows, clamping, compact modes and validation")


if __name__ == "__main__":
    main()
