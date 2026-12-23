"""Exercise the full Studio burn, standalone CLI, and exact media timing."""

from fractions import Fraction
from hashlib import file_digest, sha256
from pathlib import Path
from threading import Thread
from time import monotonic, sleep
from urllib.parse import unquote
import argparse
import json
import shutil
import subprocess
import sys

from acceptance import HERE, np, staging
from burn import burn, BurnCancelled, verify_display_frames, probe_video
from mp4_timing import apply_video_edit
from threading import Event
def ffprobe(path, *args):
    return json.loads(subprocess.check_output(
        ["ffprobe", "-v", "error", *args, "-of", "json", str(path)], timeout=120))


def digest(path):
    with path.open("rb") as file:
        return file_digest(file, "sha256").hexdigest()


def stream_timing(stream):
    time_base = Fraction(stream["time_base"])
    return tuple(int(stream[key]) * time_base for key in ("start_pts", "duration_ts"))


def frame_pts(path, clock):
    frames = ffprobe(path, "-select_streams", "V:0", "-show_frames",
                     "-show_entries", "frame=best_effort_timestamp")["frames"]
    return [int(frame["best_effort_timestamp"]) * clock for frame in frames]


def audio_packets(path):
    return ffprobe(path, "-select_streams", "a", "-show_packets", "-show_data_hash", "SHA256", "-show_entries",
                   "packet=stream_index,pts,dts,duration,data_hash").get("packets", [])


def timing(source, output):
    entries = ("stream=codec_type,codec_name,pix_fmt,width,height,r_frame_rate,avg_frame_rate,nb_frames,"
               "time_base,start_pts,duration_ts,sample_rate,channels:format=duration,start_time")
    original, encoded = [ffprobe(p, "-show_entries", entries) for p in (source, output)]
    assert original["format"] == encoded["format"], (original["format"], encoded["format"])
    inp, out = ([s for s in data["streams"] if s["codec_type"] == "video"][0] for data in (original, encoded))
    keys = ("width", "height", "avg_frame_rate", "r_frame_rate", "nb_frames")
    assert [inp[k] for k in keys] == [out[k] for k in keys], (inp, out)
    assert out["codec_name"] == "h264" and out["pix_fmt"] == "yuv420p"
    assert stream_timing(inp) == stream_timing(out), (inp, out)
    pts = frame_pts(source, Fraction(inp["time_base"]))
    assert pts == frame_pts(output, Fraction(out["time_base"])) and len(pts) == int(inp["nb_frames"])
    a_in, a_out = [[s for s in data["streams"] if s["codec_type"] == "audio"] for data in (original, encoded)]
    assert a_in == a_out, (a_in, a_out)
    a_packets = audio_packets(source)
    assert a_packets == audio_packets(output)
    assert all("data_hash" in p for p in a_packets), "Audio copy comparison requires packet hashes"
    assert not any(s["codec_type"] == "subtitle" for s in encoded["streams"])
    return inp, pts, len(a_packets)


def sample_frames(video, folder, size, indices, subtitle=False):
    select = "+".join(rf"eq(n\,{index})" for index in indices)
    filters = ("ass=reference.ass," if subtitle else "") + "select=" + select
    raw = subprocess.check_output(["ffmpeg", "-v", "error", "-nostdin", "-copyts", "-i", str(video),
        "-map", "0:V:0", "-vf", filters, "-frames:v", str(len(indices)), "-an", "-fps_mode", "passthrough",
        "-threads:v", "1", "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1"], cwd=folder, timeout=90)
    width, height = size
    return np.frombuffer(raw, dtype=np.uint8).reshape((-1, height, width, 3)).astype(np.int16)


def burn_pixels(video, output, ass, folder, stream, pts):
    # Inspect the overlap of the two tracks and later writing samples.
    times = (Fraction("1.70"), Fraction("3.30"), Fraction("4.80"))
    indices = [max(n for n, p in enumerate(pts) if p <= time) for time in times]
    shutil.copyfile(ass, folder / "reference.ass")
    size = (stream["width"], stream["height"])
    expected = sample_frames(video, folder, size, indices, subtitle=True)
    actual = sample_frames(output, folder, size, indices)
    clean = sample_frames(video, folder, size, indices)
    mask = np.max(np.abs(expected-clean), axis=3) > 45
    assert np.all(mask.sum(axis=(1, 2)) > 500), mask.sum(axis=(1, 2))
    assert mask[0, :stream["height"]//4].sum() > 500 and mask[0, -stream["height"]//4:].sum() > 500
    errors = [float(np.abs(a-e)[m].mean()) for a, e, m in zip(actual, expected, mask, strict=True)]
    assert max(errors) < 5, errors
    assert np.abs(actual-clean)[mask].mean() > 40
    return errors

def alternate_video(folder):
    name = folder / "路径 测试"
    name.mkdir()
    video, ass, output = (name / f for f in ("无音轨.mp4", "独立 字幕.ass", "压制.mp4"))
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=30:duration=3",
                    "-c:v", "libx264", "-preset", "ultrafast", "-an", str(video)], check=True)
    ass.write_text("""[Script Info]
ScriptType: v4.00+
PlayResX: 1280
PlayResY: 720
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Arial,64,&H00FFFFFF,&H000000FF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,4,0,2,16,16,36,1
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:00.20,0:00:02.40,Default,,0,0,0,,Independent ASS
""", encoding="utf8")
    inputs = digest(video), digest(ass)
    cmd = [sys.executable, "-B", "-X", "utf8", str(HERE / "burn.py"),
           "--ass", str(ass), "--video", str(video), "--output", str(output), "--crf", "19", "--preset", "veryfast"]
    result = subprocess.run(cmd, capture_output=True, text=True, encoding="utf8", timeout=60)
    assert result.returncode == 0, result.stderr
    stream, pts, audio_count = timing(video, output)
    assert stream["width"] == 1280 and stream["height"] == 720 and stream["avg_frame_rate"] == "30/1"
    assert len(pts) == 90 and audio_count == 0
    assert (digest(video), digest(ass)) == inputs

    # A shorter MP4 edit keeps the last three samples in the container only.
    edited = name / "edited.mp4"
    shutil.copyfile(video, edited)
    apply_video_edit(edited, Fraction(29, 10), Fraction(3))
    original, totals = probe_video(edited)
    assert totals["totalFrames"] == 90
    result = burn(ass, edited, output, preset="veryfast")
    assert result["frame"] == 87 and result["drop"] == result["dup"] == 0
    assert frame_pts(edited, Fraction(original["time_base"])) == pts[:87]
    assert frame_pts(output, Fraction(probe_video(output)[0]["time_base"])) == pts[:87]
    try:
        verify_display_frames(video, output, original, 87, Event(), print)
    except ValueError as exc:
        assert "90" in str(exc) and "87" in str(exc)
    else:
        raise AssertionError("Real frame loss must fail")
    print("PASS: edited MP4 90 stored / 87 visible and real frame loss rejected")


def main():
    root = HERE / ".studio"
    root.mkdir(exist_ok=True)
    with staging(root) as folder:
        alternate_video(folder)
        sample = HERE.parent / "examples/bilingual"
        subprocess.run([sys.executable, "-B", str(HERE / "assemble.py"), str(sample / "input.ass"),
                        "--config", str(sample / "config.json"), "--output", str(folder)], check=True)
        video, output = folder / "source.mp4", folder / "burned.mp4"
        ass = folder / "effect_bilingual.ass"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=0x102136:s=854x480:r=30:d=5",
                        "-f", "lavfi", "-i", "sine=frequency=440:duration=5", "-c:v", "libx264",
                        "-c:a", "aac", str(video)], check=True)
        burn(ass, video, output)
        stream, pts, count = timing(video, output)
        assert count and len(pts) == 150
        errors = burn_pixels(video, output, ass, folder, stream, pts)
        previous = digest(output)
        stop = Event()
        stop.set()
        try:
            burn(ass, video, output, cancel=stop)
        except BurnCancelled:
            pass
        else:
            raise AssertionError("Cancellation was ignored")
        assert previous == digest(output)
        print("PASS: 90 silent + 150 audio frames, PTS, cancellation, audio packets", count, "MAE", errors)

if __name__ == "__main__":
    main()
