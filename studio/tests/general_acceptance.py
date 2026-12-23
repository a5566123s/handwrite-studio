"""Import, prepare, repair, save, preview, export and burn a new bilingual song."""

import argparse
from base64 import b64encode
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import shutil
import subprocess
import sys
from threading import Thread
from time import perf_counter
from urllib.parse import urlencode, unquote

from acceptance import Client, HERE, Pipeline, compose, create_server, movie_frames, np, staging
from burn import stage_fonts
from general import KARAOKE, document
from pipeline import style_value
from prepare_glyphs import atomic_json

STYLE_HEADER = (
    "[Script Info]\nScriptType: v4.00+\nPlayResX: 854\nPlayResY: 480\n"
    "ScaledBorderAndShadow: yes\nWrapStyle: 2\n\n"
    "[Aegisub Project Garbage]\nVideo File: test-source.mp4\n\n[V4+ Styles]\n"
    "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
    "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, "
    "MarginL, MarginR, MarginV, Encoding\n"
    "Style: Han,思源宋体 CN,52,&H00FFFFFF,&H00FF0000,&H00111820,&H001F2022,0,0,0,0,104,95,2,0,1,1,0,2,48,32,28,1\n"
    "Style: Nihon,Source Han Serif JP,46,&H00FFFFFF,&H00FF0000,&H00111820,&H001F2022,0,0,0,0,100,100,0,0,1,1,0,8,16,16,35,1\n"
    "Style: Sign,Arial,25,&H00FFFFFF,&H000000FF,&H00111820,&H00000000,0,0,0,0,100,100,0,0,1,1,0,7,12,12,12,1\n\n"
    "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
)
EVENTS = (
    r"Dialogue: 1,0:00:00.20,0:00:02.40,Han,CN,25,19,0,lyrics,{\k40}中、{\kf40}あ{\K30}A1{\ko60}天!"
    "\n"
    r"Dialogue: 2,0:00:02.09,0:00:04.40,Nihon,JP,0,0,0,lyrics,{\an8\pos(430,42)\fs40\fsp3}此十永必回春桜、B2?"
    "\n"
    r"Dialogue: 0,0:00:00.00,0:00:04.50,Sign,,0,0,0,,Test 01"
    "\n"
    r"Comment: 0,0:00:01.00,0:00:03.00,Nihon,,0,0,0,annotation,{\move(0,0,100,100)}段落\Nメモ"
    "\n"
)
ROLES = {"Han": "cn", "Nihon": "jp", "Sign": "static"}
SAKURA = {"strokes": [[[1]], [[2]], [[3]], [[4]], [[9]], [[10]], [[11]], [[7], [8]], [[6]], [[5]]],
          "reroute": []}
SETTINGS = {"styles": {"Han": {"fontsize": 57, "primarycolour": "&H0000FF00", "marginv": 34}},
            "config": {"gold": {"color": "&H004080FF"}}}


def ffmpeg(output, *args):
    subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", *args], cwd=output, check=True, timeout=120)


def raw_frame(folder, ass, time, fonts=""):
    command = ["ffmpeg", "-v", "error", "-copyts", "-ss", str(time), "-i", "test-source.mp4",
               "-map", "0:v:0", "-vf", f"ass={ass}{fonts}", "-frames:v", "1", "-threads:v", "1",
               "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"]
    return np.frombuffer(subprocess.check_output(command, cwd=folder, timeout=25), dtype=np.uint8).reshape(480, 854, 3)


def source_han_comparison(output, work, source, video, samples):
    from fontTools.ttLib import TTFont

    asset_dir = HERE.parent / "assets/fonts"
    paths = {style: asset_dir / f"SourceHanSerif{region}-Bold.otf"
             for style, region in (("Han", "CN"), ("Nihon", "JP"))}
    if not all(path.is_file() for path in paths.values()):
        return None
    with staging(work) as folder:
        for path in (video, output / compose.DRAW):
            shutil.copyfile(path, folder / path.name)
        direct = document(source.read_bytes())
        for name, path in paths.items():
            with TTFont(path, lazy=True) as face:
                row = direct.styles[name]
                row.update(fontname=face["name"].getDebugName(1), bold="-1")
            row.update({k: style_value(k, v) for k, v in SETTINGS["styles"].get(name, {}).items()})
            direct.lines[direct.style_lines[name]] = direct.serialize("Style", direct.style_fields, row)
        for event in direct.events:
            if event.kind == "dialogue":
                values = event.values | {"text": KARAOKE.sub("", event.values["text"])}
                direct.lines[event.line_index] = direct.serialize("Dialogue", direct.event_fields, values)
        compose.write(folder / "font-direct.ass", direct.lines)
        fonts = stage_fonts(folder, tuple(paths.values()))
        return {str(time): float(np.any(raw_frame(folder, compose.DRAW, time, fonts)[region] !=
                                        raw_frame(folder, "font-direct.ass", time, fonts)[region], axis=2).mean())
                for time, region in samples}


def exercise(output, work, *, online):
    output.mkdir(parents=True, exist_ok=True)
    source = output / "test-source.ass"
    if not source.exists():
        source.write_bytes((STYLE_HEADER + EVENTS).encode("utf-8-sig"))
    assert source.read_bytes() == (STYLE_HEADER + EVENTS).encode("utf-8-sig"), "Existing fixture differs"
    video = output / "test-source.mp4"
    ffmpeg(output, "-f", "lavfi", "-i", "color=c=0x202830:s=854x480:r=30:d=4.5",
           "-c:v", "libx264", "-pix_fmt", "yuv420p", video.name)
    source_hash = sha256(source.read_bytes()).hexdigest()
    video_hash = sha256(video.read_bytes()).hexdigest()
    studio = work / "studio"
    baseline = None
    durations = {}
    started = perf_counter()

    with create_server(baseline, 0, work=studio) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        client = Client(server)
        try:
            imported = client.json("/api/import", {"name": source.name, "ass": b64encode(source.read_bytes()).decode(),
                                                   "directory": str(output)})
            id = imported["id"]
            project = "/projects/" + id
            folder = studio / "projects" / id
            assert (folder / "input.ass").read_bytes() == source.read_bytes()
            if not online:
                fixture = compose.read(HERE / "tests/fixtures/kage-general.json")
                for name, entry in fixture.items():
                    atomic_json(folder / "glyphs/cache" / (name + ".json"), entry)
            saved = client.json(project + "/api/project", {"roles": ROLES, "animateComments": True})
            assert saved["video"] == str(video)
            state = client.json(project + "/api/source")
            assert len(state["events"]) == 4 and state["timingCounts"] == {"karaoke": 1, "equal": 3}
            assert state["events"][-1]["warnings"] == ["多行 / 换行", "不支持的标签 \\move"]
            assert len([e for e in state["events"] if e["row"]]) == 2
            pending = client.json(project + "/api/preparation")
            assert {g["char"] for g in pending if not g["ready"]} == set("此十永必回春桜")
            assert any(g["char"] == "あ" and g["variant"] == "kana" for g in pending)
            durations["import"] = round(perf_counter() - started, 3)

            started = perf_counter()
            fetched = client.job(project + "/api/fetch", {})
            status = {g["char"]: g for g in fetched}
            assert all(status[c]["status"] == "auto" for c in "此十永必回春"), status
            assert status["桜"]["status"] == "repair", status["桜"]
            graphs = {c: compose.read(folder / "glyphs/graphs/default" / f"u{ord(c):04x}.json") for c in "春桜"}
            assert all(len(g["entries"]) >= 3 for g in graphs.values())
            durations["fetch"] = round(perf_counter() - started, 3)

            started = perf_counter()
            glyph = client.json(project + "/api/glyph?" + urlencode(dict(char="桜", variant="default")))
            assert glyph["status"] == "repair" and len(glyph["units"]) == 11 and glyph["referencePaths"]
            payload = {"char": "桜", "variant": "default", "ops": SAKURA}
            assert client.json(project + "/api/gates", payload)["passed"]
            repair = client.job(project + "/api/save", payload | {"revision": glyph["savedAt"]})
            assert repair["affected"] and repair["url"]
            edited = client.json(project + "/api/project", {"settings": SETTINGS})
            assert edited["settings"] == SETTINGS
            durations["repair_and_style"] = round(perf_counter() - started, 3)

            started = perf_counter()
            preview = client.json(project + "/api/preview", {"start": .3, "end": 4.3})
            assert preview["frames"] == 120 and preview["drop"] == 0
            still = client.json(project + "/api/preview", {"start": 1.95, "still": True})
            from PIL import Image
            pixels = np.array(Image.open(BytesIO(client.get(still["url"]))).convert("RGB"), dtype=np.int32)
            assert ((pixels[..., 1] > 120) & (pixels[..., 1] > pixels[..., 0] * 2)).sum() > 50
            durations["preview"] = round(perf_counter() - started, 3)

            started = perf_counter()
            exported = client.job(project + "/api/export", {})
            (output / compose.DRAW).write_bytes(client.get(exported["url"]))
            export_folder = folder / exported["url"].split("/")[-3] / exported["url"].split("/")[-2]
            shutil.copyfile(export_folder / compose.REF, output / "reference.ass")
            timeline = compose.read(export_folder / "frames/timeline.json")
            atomic_json(output / "timeline.json", timeline)
            result = document((output / compose.DRAW).read_bytes())
            original = document(source.read_bytes())
            original_text = [event.values["text"] for event in original.events]
            assert [e.values["text"] for e in result.events[:4]] == original_text
            assert result.lines[result.events[2].line_index] == original.lines[original.events[2].line_index]
            assert [e.kind for e in result.events[:4]] == ["comment", "comment", "dialogue", "comment"]
            text = [e.values["text"] for e in result.events if e.values["effect"].startswith("hw-text:")]
            assert any("\u3001" in t for t in text) and any(t.endswith("1") for t in text) and any(t.endswith("2") for t in text)
            windows = [[g["char"], g["window"]] for g in timeline["rows"][0]["chars"]]
            assert windows == [["中", [20, 40]], ["あ", [60, 100]], ["A", [100, 115]],
                               ["天", [130, 160]], ["!", [160, 190]]], windows
            assert [(g["char"], g["window"]) for g in timeline["rows"][1]["chars"][-2:]] == [
                ("B", [377, 398]), ("?", [419, 440])]
            assert [r["equal"] for r in timeline["rows"]] == [False, True]
            durations["export"] = round(perf_counter() - started, 3)

            started = perf_counter()
            cli_work = work / "cli"
            shutil.copytree(folder / "glyphs", cli_work / "glyphs")
            shutil.copyfile(folder / "manual.json", cli_work / "manual.json")
            cli_config = work / "cli.json"
            atomic_json(cli_config, {"roles": ROLES, "settings": SETTINGS, "animateComments": True})
            cli_output = work / "cli-output"
            subprocess.run([sys.executable, "-B", "-X", "utf8", str(HERE / "assemble.py"), str(source),
                            "--config", str(cli_config), "--work", str(cli_work), "--output", str(cli_output)],
                           check=True, timeout=120)
            assert (cli_output / compose.DRAW).read_bytes() == (output / compose.DRAW).read_bytes()
            durations["cli"] = round(perf_counter() - started, 3)

            started = perf_counter()
            burned = client.job(project + "/api/burn", {"preset": "ultrafast", "crf": 18})
            assert burned["frame"] == 135 and burned["drop"] == burned["dup"] == 0
            assert client.get(burned["assUrl"]) == (output / compose.DRAW).read_bytes()
            burned_name = unquote(burned["url"].rsplit("/", 1)[-1])
            shutil.copyfile(folder / "output" / burned_name, output / burned_name)
            src_pts, _ = movie_frames(video)
            new_pts, _ = movie_frames(output / burned_name)
            assert np.array_equal(src_pts, new_pts)
            durations["burn"] = round(perf_counter() - started, 3)

            online_metrics = {c: sorted(name for name, item in graph["entries"].items()
                              if (folder / "glyphs/cache" / f"{name}.json").is_file() and item.get("httpStatus") == 200)
                              for c, graph in graphs.items()}
            assert "u6625" in online_metrics["春"] and "u685c-j" in online_metrics["桜"]
        finally:
            server.shutdown()
            thread.join()

    with create_server(None, 0, work=studio) as restarted:
        thread = Thread(target=restarted.serve_forever, daemon=True)
        thread.start()
        try:
            client = Client(restarted)
            assert any(p["id"] == id for p in client.json("/api/projects")["projects"])
            saved = client.json(project + "/api/source")["project"]
            assert saved["roles"] == ROLES and saved["settings"] == SETTINGS
            assert all(g["ready"] for g in client.json(project + "/api/preparation"))
            assert client.json(project + "/api/glyph?" + urlencode(dict(variant="default", char="桜")))["status"] == "manual"
            assert client.get(exported["url"]) == (output / compose.DRAW).read_bytes()
        finally:
            restarted.shutdown()
            thread.join()

    assert sha256(source.read_bytes()).hexdigest() == source_hash
    assert sha256(video.read_bytes()).hexdigest() == video_hash
    final_diffs = {}
    final_samples = ((2.35, slice(240, None)), (4.35, slice(0, 240)))
    for time, region in final_samples:
        a, b = (raw_frame(output, name, time)[region] for name in (compose.DRAW, "reference.ass"))
        assert np.any(np.ptp(a, axis=(0, 1)) > 30), "Expected subtitle ink in the sampled row"
        final_diffs[str(time)] = float(np.any(a != b, axis=2).mean())
    assert max(final_diffs.values()) < .01, final_diffs
    font_diffs = source_han_comparison(output, work, source, video, final_samples)
    glyph_audit = [g for row in timeline["rows"] for g in row["chars"] if "bodyArea" in g]
    assert all(min(np.diff(g["bodyArea"]), default=0) >= -1e-9 and g["bodyArea"][-1] == 1 for g in glyph_audit)
    ffmpeg(output, "-i", video.name, "-filter_complex",
           "[0:v]split[a][b];[a]ass=effect_bilingual.ass[top];[b]ass=reference.ass[bottom];"
           "[top][bottom]vstack=inputs=2", "-an", "-c:v", "libx264", "-preset", "ultrafast", "comparison.mp4")
    report = dict(seconds=durations, fetchMode="GlyphWiki HTTPS" if online else "recorded API responses",
                  components=online_metrics, sourceSha256=source_hash, videoSha256=video_hash,
                  styles=ROLES, frames=burned["frame"], drop=burned["drop"], dup=burned["dup"],
                  effectBytes=(output / compose.DRAW).stat().st_size, finalPixelDifference=final_diffs,
                  sourceHanPixelDifference=font_diffs,
                  maxRawRetreat=max(g["maxRawRetreat"] for g in glyph_audit),
                  maxFrameGain=max(g["maxFrameGain"] for g in glyph_audit),
                  maxLastFrameGain=max(g["lastFrameGain"] for g in glyph_audit),
                  maxGoldRatio=max(g["maxGoldRatio"] for g in glyph_audit),
                  maxFrontEdge=max(g["maxFrontEdge"] for g in glyph_audit))
    atomic_json(output / "验收.json", report)
    print(json.dumps(report, indent=2, ensure_ascii=False), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--online", action="store_true")
    args = parser.parse_args()
    root = HERE / ".studio"
    root.mkdir(exist_ok=True)
    with staging(root) as folder:
        output = (args.output or folder / "report").resolve()
        if (output / "验收.json").exists():
            parser.error("Choose a new output directory")
        exercise(output, folder, online=args.online)


if __name__ == "__main__":
    main()
