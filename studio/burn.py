"""Burn a local ASS into an MP4, retaining video timestamps and copying audio."""

import argparse
from fractions import Fraction
import json
from math import lcm
from pathlib import Path
import shutil
import subprocess
import sys
from threading import Event, Thread
from time import monotonic

from runtime import staging
from mp4_timing import apply_video_edit, extend_decode_tail

DEFAULT_CRF = 16
DEFAULT_PRESET = "medium"
PRESETS = ("ultrafast", "superfast", "veryfast", "faster", "fast", "medium", "slow", "slower", "veryslow", "placebo")


class BurnCancelled(Exception):
    pass


def check_cancel(cancel):
    if cancel.is_set():
        raise BurnCancelled("压制已取消")


def validate_encoding(crf, preset):
    if type(crf) is not int or not 0 <= crf <= 51:
        raise ValueError("CRF 必须是 0–51 的整数")
    if preset not in PRESETS:
        raise ValueError("无效的 libx264 preset")


def check_output(output, *inputs):
    output = Path(output)
    if any(output.resolve() == path.resolve() or
           output.exists() and path.exists() and output.samefile(path) for path in inputs):
        raise ValueError("输出路径与输入文件相同")


def probe_video(video):
    command = ["ffprobe", "-v", "error", "-protocol_whitelist", "file", "-select_streams", "V:0",
               "-show_entries", "stream=nb_frames,time_base,start_pts,duration_ts,duration:format=duration",
               "-of", "json", str(video)]
    result = subprocess.run(command, capture_output=True, text=True, encoding="utf8", errors="replace", timeout=30)
    if result.returncode:
        raise ValueError(result.stderr.strip() or "ffprobe 无法读取输入视频")
    probe = json.loads(result.stdout)
    if not probe.get("streams"):
        raise ValueError("输入文件没有视频轨")
    stream = probe["streams"][0]
    frames = stream.get("nb_frames", "")
    duration = probe.get("format", {}).get("duration", stream.get("duration", "N/A"))
    return stream, {
        "totalFrames": int(frames) if frames.isdigit() else None,
        "duration": float(duration) if duration != "N/A" else None,
    }


def movie_clock(video, video_scale):
    # MP4 edits use the movie clock, including the trim on copied AAC packets.
    # Represent audio samples as well as video ticks without rounding when possible.
    command = ["ffprobe", "-v", "error", "-protocol_whitelist", "file", "-select_streams", "a",
               "-show_entries", "stream=sample_rate", "-of", "json", str(video)]
    probe = json.loads(subprocess.check_output(command, timeout=30))
    scale = video_scale
    for rate in [1000, *(int(s.get("sample_rate", 0)) for s in probe.get("streams", []))]:
        candidate = lcm(scale, rate)
        if 0 < candidate <= 2**31 - 1:
            scale = candidate
    return scale


def stream_time(stream, field):
    return int(stream[field]) * Fraction(stream["time_base"]) if field in stream else None


def verify_duration(path, original, log):
    encoded, totals = probe_video(path)
    expected = stream_time(original, "duration_ts")
    actual = stream_time(encoded, "duration_ts")
    if expected is not None and actual is not None and actual != expected:
        # Encoded samples may extend slightly past the source's MP4 edit.
        # Correct the edit rather than altering the last frame or its duration.
        log(f"校正 MP4 视频轨播放时长 {float(actual):.6f}s → {float(expected):.6f}s")
        apply_video_edit(path, expected, actual)
        encoded, totals = probe_video(path)
        if (stream_time(encoded, "duration_ts") == actual and actual < expected
                and extend_decode_tail(path, actual, expected)):
            log("已校正视频解码时间表的末尾时长")
            encoded, totals = probe_video(path)
            totals["checkPTS"] = True
        if stream_time(encoded, "duration_ts") != expected:
            raise ValueError("无法保留输入视频轨的时长")
    if "start_pts" in original and stream_time(encoded, "start_pts") != stream_time(original, "start_pts"):
        raise ValueError("输出视频的起始 PTS 与输入不同")
    return totals


def decoded_pts(path, cancel):
    """Probe displayed frames only. MP4 edit lists can exclude stored samples."""
    command = ["ffprobe", "-v", "error", "-protocol_whitelist", "file", "-select_streams", "V:0",
               "-threads", "8", "-show_entries", "frame=best_effort_timestamp", "-of", "default=noprint_wrappers=1", str(path)]
    times = []
    with subprocess.Popen(command, stdout=subprocess.PIPE, text=True, encoding="utf8", errors="replace") as proc:
        try:
            for line in proc.stdout:
                check_cancel(cancel)
                if line.startswith("best_effort_timestamp="):
                    times.append(int(line.partition("=")[2]))
            if proc.wait() or not times:
                raise ValueError("无法读取视频的实际显示帧时间戳")
        finally:
            if proc.poll() is None:
                proc.kill()
    return times


def verify_display_frames(video, encoded, original, frame_count, cancel, log):
    source = decoded_pts(video, cancel)
    if len(source) != frame_count:
        raise ValueError(f"压制帧数不符：输入实际显示 {len(source)} 帧，编码 {frame_count} 帧")
    output = decoded_pts(encoded, cancel)
    scale = Fraction(original["time_base"]) / Fraction(probe_video(encoded)[0]["time_base"])
    if len(output) != frame_count or any(a * scale.numerator != b * scale.denominator
                                         for a, b in zip(source, output)):
        raise ValueError("压制后实际显示帧数或逐帧时间戳与输入不同")
    log(f"输入标记 {original.get('nb_frames')} 帧，实际显示 {frame_count} 帧，输出逐帧时间戳一致")


def run_encoder(command, folder, cancel, progress, log):
    latest = {}
    with subprocess.Popen(command, cwd=folder, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          text=True, encoding="utf8", errors="replace") as process:
        def read_progress():
            block = {}
            for line in process.stdout:
                name, _, value = line.rstrip().partition("=")
                block[name] = value.strip()
                if name == "progress":
                    latest.update(frame=int(block.get("frame", "0")), seconds=max(0, int(
                        block["out_time_us"]) / 1_000_000) if block.get("out_time_us", "N/A") != "N/A" else 0,
                        drop=int(block.get("drop_frames", "0")), dup=int(block.get("dup_frames", "0")))
                    progress(dict(latest))
                    block.clear()

        def read_log():
            for line in process.stderr:
                if line.strip():
                    log(line.rstrip())

        readers = [Thread(target=read, daemon=True) for read in (read_progress, read_log)]
        for reader in readers:
            reader.start()
        try:
            while process.poll() is None:
                if cancel.wait(.1):
                    raise BurnCancelled("压制已取消")
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
            for reader in readers:
                reader.join()
        check_cancel(cancel)
        if process.returncode:
            raise ValueError(f"ffmpeg 压制失败（退出码 {process.returncode}），请查看日志")
    return latest


def stage_fonts(folder, fonts):
    if not fonts:
        return ""
    directory = folder / "fonts"
    directory.mkdir()
    for index, path in enumerate(fonts):
        shutil.copyfile(path, directory / f"{index}{path.suffix.lower()}")
    return ":fontsdir=fonts"


def burn(ass, video, output, *, crf=DEFAULT_CRF, preset=DEFAULT_PRESET, cancel=None, fonts=(),
         progress=lambda _: None, log=lambda _: None):
    """Encode to a temporary MP4 and publish only a completed encode."""
    validate_encoding(crf, preset)
    cancel = cancel or Event()
    check_cancel(cancel)
    ass, video, output = (Path(p).absolute() for p in (ass, video, output))
    check_output(output, ass, video)
    for path in (ass, video):
        if not path.is_file():
            raise ValueError(f"输入文件不存在：{path}")
    if output.suffix.lower() != ".mp4":
        raise ValueError("输出文件需要使用 .mp4 扩展名")
    original, totals = probe_video(video)
    timescale = Fraction(original["time_base"]).denominator
    movie_timescale = movie_clock(video, timescale)
    check_cancel(cancel)
    output.parent.mkdir(parents=True, exist_ok=True)
    progress(dict(totals, frame=0, seconds=0))
    started = monotonic()
    with staging(output.parent) as folder:
        # The filter parser only sees an ASCII relative filename; cwd and -i are OS paths.
        shutil.copyfile(ass, folder / "burn.ass")
        fonts_arg = stage_fonts(folder, fonts)
        command = ["ffmpeg", "-hide_banner", "-nostdin", "-nostats", "-stats_period", "0.5",
                   "-progress", "pipe:1", "-xerror", "-copyts", "-noautorotate", "-protocol_whitelist", "file",
                   "-i", str(video), "-map", "0:V:0", "-map", "0:a?", "-vf", "ass=burn.ass" + fonts_arg,
                   "-c:v", "libx264", "-crf", str(crf), "-preset", preset, "-pix_fmt", "yuv420p",
                   "-c:a", "copy", "-fps_mode:v", "passthrough", "-enc_time_base:v", "demux",
                   "-video_track_timescale", str(timescale), "-avoid_negative_ts", "disabled",
                   "-movie_timescale", str(movie_timescale), "-movflags", "+faststart", "encoded.mp4"]
        result = run_encoder(command, folder, cancel, lambda stats: progress(dict(totals, **stats)), log)
        if not result.get("frame") or result["drop"] or result["dup"]:
            raise ValueError(f"压制异常：编码 {result.get('frame', 0)} 帧，丢帧 {result.get('drop')}，重复 {result.get('dup')}")
        check_cancel(cancel)
        encoded = folder / "encoded.mp4"
        output_totals = verify_duration(encoded, original, log)
        if (output_totals.get("checkPTS") or totals["totalFrames"] not in (None, result["frame"])
                or output_totals["totalFrames"] not in (None, result["frame"])):
            log("正在逐帧核对实际播放时间戳")
            verify_display_frames(video, encoded, original, result["frame"], cancel, log)
            totals["totalFrames"] = result["frame"]
        result["seconds"] = output_totals["duration"] or result["seconds"]
        progress(dict(totals, **result))
        check_cancel(cancel)
        check_output(output, ass, video)
        encoded.replace(output)
    return dict(result, bytes=output.stat().st_size, elapsed=round(monotonic()-started, 3))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ass", type=Path, required=True)
    parser.add_argument("--video", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--crf", type=int, default=DEFAULT_CRF)
    parser.add_argument("--preset", choices=PRESETS, default=DEFAULT_PRESET)
    args = parser.parse_args()
    try:
        result = burn(args.ass, args.video, args.output, crf=args.crf, preset=args.preset,
                      progress=lambda p: print(f"{p['frame']}/{p['totalFrames'] or '?'} frames · {p['seconds']:.2f}s",
                                               flush=True),
                      log=lambda line: print(line, file=sys.stderr))
    except KeyboardInterrupt:
        parser.exit(130, "压制已取消\n")
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        parser.exit(1, f"{exc}\n")
    print(f"{args.output} · {result['bytes']:,} bytes · {result['elapsed']:.2f}s")


if __name__ == "__main__":
    main()
