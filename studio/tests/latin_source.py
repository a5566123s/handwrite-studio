"""Exercise all Latin guides through a mixed-language project."""
from string import ascii_letters
from acceptance import HERE, compose, staging
from general import variant_for
from latin import PATHS
from noto import transfer
from glyph_sources import SOURCES
from general import GeneralPipeline
from pathlib import Path

with staging(HERE / ".studio") as work:
    fixture = Path(__file__).parent / "fixtures/sources.ass"
    path = work / "letters.ass"
    header = fixture.read_text("utf-8-sig").split("Dialogue:")[0]
    path.write_text(header + "".join(
        f"Dialogue: 0,0:00:{i:02}.00,0:00:{i+4:02}.00,CN,,0,0,0,,{ascii_letters[i:i+4]}\n"
        for i in range(0, 52, 4)), encoding="utf8")
    project = GeneralPipeline(path, work, roles={"CN":"cn"})
    assert set(PATHS) == set(ascii_letters)
    assert len(project.required()) == 52
    for letter in ascii_letters:
        record, _, stats = transfer("latin", letter)
        assert stats["authored"] and stats["delta"] < 1e-8
        assert len(record["strokes"]) == len(PATHS[letter])
        for stroke in record["strokes"]:
            assert stroke["parts"][0]["outline"]["type"] == "Polygon"
    out = work / project.export({})["url"].lstrip("/")
    rows = compose.read(out.parent / "frames/timeline.json")["rows"]
    chars = [item for row in rows for item in row["chars"]]
    assert "".join(item["char"] for item in chars) == ascii_letters
    for item in chars:
        areas = item["bodyArea"]
        assert len(areas) > 1 and areas[0] < areas[-1] == 1 and areas == sorted(areas), item["char"]
    for source in SOURCES:
        assert all(variant_for("jp", c, source) == "latin" for c in ascii_letters)
    short = work / "short.ass"
    short.write_text(header + "Dialogue: 0,0:00:00.00,0:00:02.00,JP,,0,0,0,," +
                     "".join(r"{\k8}" + c for c in "Make it fun!!-！?？") + "\n", encoding="utf8")
    current = GeneralPipeline(short, work, roles={"JP":"jp"})
    for opts, duration in [({}, 320), ({"writingDurationMs":500}, 500)]:
        result = work / current.export(dict(opts, goldEnabled=False, compact="paired"))["url"].lstrip("/")
        letters = compose.read(result.parent / "frames/timeline.json")["rows"][0]["chars"]
        assert "".join(x["char"] for x in letters) == "Makeitfun!!-！?？"
        for x in letters:
            a, b = x["animationWindowMs"]
            expected = 160 if not opts and not x["char"].isalpha() else duration
            assert a >= x["window"][0]*10 and b-a == expected
            assert len(x["bodyArea"]) >= (7 if expected >= 320 else 3)
            assert x["bodyArea"][0] < x["bodyArea"][-1] == 1
            assert not x["goldWidth"]
    # With 80 ms karaoke windows the word must finish before either mark appears.
    tail = work / "tail.ass"
    tail.write_text(header + "Dialogue: 0,0:00:00.00,0:00:00.51,JP,,0,0,0,," +
                    "".join(r"{\k8}" + c for c in "fun!!") + "\n", encoding="utf8")
    project = GeneralPipeline(tail, work, roles={"JP":"jp"})
    path = work / project.export({"goldEnabled":False, "compact":"paired"})["url"].lstrip("/")
    chars = compose.read(path.parent / "frames/timeline.json")["rows"][0]["chars"]
    assert [c["char"] for c in chars] == list("fun!!")
    windows = [c["animationWindowMs"] for c in chars]
    assert max(b for a,b in windows[:3]) <= windows[3][0] < windows[4][0]
    assert windows[-1][1] == 510
    assert all(len(c["parts"]) == 2 for c in chars[-2:])
    print("PASS 52 Latin letters, short karaoke, forced duration and paired export")
