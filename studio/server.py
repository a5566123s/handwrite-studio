"""Local HTTP entry point for Handwrite Studio."""

import argparse
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Event, Lock
from urllib.parse import parse_qs, quote, unquote, urlsplit
from uuid import uuid4
import json
import mimetypes
import re
import subprocess
import traceback

from burn import BurnCancelled, DEFAULT_CRF, DEFAULT_PRESET, PRESETS, check_cancel, validate_encoding
from runtime import HERE
from video_picker import pick_video


class Jobs:
    def __init__(self):
        self.worker = ThreadPoolExecutor(max_workers=1)
        self.encoder = ThreadPoolExecutor(max_workers=1)
        self.lock = Lock()
        self.jobs = {}
        self.cancellations = {}
        self.logs = {}

    def submit(self, task, cancellable=False):
        key = uuid4().hex
        cancel = Event()
        with self.lock:
            self.jobs[key] = {"state": "queued", "message": "等待生成", "cancellable": cancellable}
            if cancellable:
                self.cancellations[key] = cancel
                self.logs[key] = deque(maxlen=120)
            if len(self.jobs) > 64:
                old = next((k for k, j in self.jobs.items() if j["state"] in ("done", "failed", "cancelled")), None)
                if old:
                    self.jobs.pop(old)
                    self.cancellations.pop(old, None)
                    self.logs.pop(old, None)

        def update(message, state="running", **extra):
            with self.lock:
                self.jobs[key].update(state=state, message=message, **extra)

        def log(line):
            with self.lock:
                self.logs[key].append(line[-2000:])

        def run():
            try:
                check_cancel(cancel)
                update("准备生成")
                result = task(update, cancel, log) if cancellable else task(update)
                update("生成完成", "done", result=result)
            except BurnCancelled as exc:
                update(str(exc), "cancelled")
            except Exception as exc:
                message = error_message(exc)
                if not isinstance(exc, (ValueError, OSError, subprocess.SubprocessError)):
                    traceback.print_exc()
                if cancellable:
                    log(message)
                update(message, "failed")

        (self.encoder if cancellable else self.worker).submit(run)
        return {"job": key}

    def get(self, key):
        with self.lock:
            result = self.jobs[key].copy()
            if key in self.logs:
                result["logs"] = list(self.logs[key])
                result["cancelRequested"] = self.cancellations[key].is_set()
            return result

    def cancel(self, key):
        with self.lock:
            if key not in self.cancellations:
                raise ValueError("此任务无法取消")
            job = self.jobs[key]
            if job["state"] in ("queued", "running"):
                self.cancellations[key].set()
                if job["state"] == "queued":
                    job.update(state="cancelled", message="压制已取消")

    def close(self):
        with self.lock:
            for event in self.cancellations.values():
                event.set()
        self.encoder.shutdown(cancel_futures=True)
        self.worker.shutdown(cancel_futures=True)


def error_message(exc):
    if isinstance(exc, subprocess.CalledProcessError) and exc.stderr:
        msg = exc.stderr.decode("utf8", errors="replace") if isinstance(exc.stderr, bytes) else exc.stderr
        return msg.strip()[-1800:]
    return str(exc) or type(exc).__name__


def create_server(default_pipeline, port, *, work=None, node="node"):
    from pipeline import GEOMETRY_LOCK, gothic_parameters, staging, style_configuration
    from glyphs import gates
    from glyph_sources import GOTHIC, MINCHO
    from projects import MAX_SOURCE_BYTES, Projects

    projects = Projects(work or (default_pipeline.work if default_pipeline else HERE / ".studio"),
                        default_pipeline.node if default_pipeline else node)

    jobs = Jobs()
    picker_lock = Lock()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            if args and "/api/job?" in str(args[0]):
                return
            super().log_message(fmt, *args)

        def trusted_host(self):
            port = self.server.server_port
            return self.headers.get("Host") in {f"127.0.0.1:{port}", f"localhost:{port}"}

        def project_route(self, path):
            match = re.fullmatch(r"/projects/([a-f0-9]{32})(/.*)", path)
            return (match[1], match[2]) if match else (None, path)

        def project_pipeline(self, id):
            pipeline = projects.pipeline(id) if id else default_pipeline
            if pipeline is None:
                raise ValueError("请先导入 ASS")
            return pipeline

        def json(self, payload, status=200):
            raw = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(raw)

        def file(self, path, download=False):
            length = path.stat().st_size
            start, end = 0, length - 1
            requested = self.headers.get("Range")
            if requested:
                match = re.fullmatch(r"bytes=(\d*)-(\d*)", requested)
                if match and match[1]:
                    start = int(match[1])
                    end = min(end, int(match[2])) if match[2] else end
                elif match and match[2]:
                    start = max(0, length-int(match[2]))
                else:
                    start = length
                if not 0 <= start <= end:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{length}")
                    self.end_headers()
                    return
            self.send_response(206 if requested else 200)
            mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            if path.suffix in (".js", ".css", ".html"):
                mime += "; charset=utf-8"
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(end-start+1))
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "private, max-age=31536000, immutable" if path.parent.name == "media" else "no-cache")
            if requested:
                self.send_header("Content-Range", f"bytes {start}-{end}/{length}")
            if download:
                self.send_header("Content-Disposition", "attachment; filename*=UTF-8''" + quote(path.name))
            if path.suffix == ".html":
                self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self'; "
                                 "object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
            self.end_headers()
            if self.command == "HEAD":
                return
            with path.open("rb") as file:
                file.seek(start)
                remaining = end-start+1
                while remaining:
                    data = file.read(min(remaining, 128*1024))
                    self.wfile.write(data)
                    remaining -= len(data)

        def do_HEAD(self):
            self.do_GET()

        def do_GET(self):
            if not self.trusted_host():
                self.json({"error": "请从本机地址访问 Studio"}, 403)
                return
            url = urlsplit(self.path)
            query = parse_qs(url.query)
            id, route = self.project_route(url.path)
            try:
                if route in ("/", "/index.html", "/app.js", "/style.css") and not id:
                    self.file(HERE / "web" / (route[1:] or "index.html"))
                elif route == "/favicon.ico":
                    self.send_response(204)
                    self.end_headers()
                elif route == "/api/projects":
                    self.json({"projects": projects.listing(), "hasDefault": default_pipeline is not None, "videoPicker": True})
                elif route == "/api/job":
                    self.json(jobs.get(query["id"][0]))
                else:
                    self.get_project(self.project_pipeline(id), id, route, query)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                return
            except (KeyError, FileNotFoundError) as exc:
                self.json({"error": error_message(exc)}, 404)
            except (ValueError, TypeError) as exc:
                self.json({"error": error_message(exc)}, 400)
            except Exception as exc:
                traceback.print_exc()
                self.json({"error": error_message(exc)}, 500)

        def get_project(self, pipeline, id, route, query):
            if route == "/api/source":
                meta = projects.metadata(id) if id else None
                self.json(dict(pipeline.source_state(), project=meta, burnDefaults={
                    "crf": DEFAULT_CRF, "preset": DEFAULT_PRESET, "presets": PRESETS,
                }))
            elif route == "/api/library":
                manual = pipeline.snapshot()
                if not id:
                    self.json(pipeline.library.listing(manual))
                    return
                settings = projects.metadata(id)["settings"]
                data = pipeline.library.listing(pipeline.manual_for(MINCHO, settings, manual))
                if GOTHIC in {pipeline.source_for(name) for name in pipeline.roles}:
                    gothic = pipeline.library_for(GOTHIC, settings)
                    data["glyphs"].extend(gothic.listing(pipeline.manual_for(GOTHIC, settings, manual))["glyphs"])
                self.json(data)
            elif route == "/api/preparation" and id:
                self.json(pipeline.preparation(projects.metadata(id)["settings"]))
            elif route == "/api/glyph":
                variant, char = query["variant"][0], query["char"][0]
                source = query.get("source", [MINCHO])[0]
                library, manual = self.glyph_editor(pipeline, id, source, projects.metadata(id)["settings"] if id else {})
                result = library.view(variant, char, manual)
                result["affected"] = pipeline.affected(variant, char, source) if id else pipeline.affected(variant, char)
                result["glyphSource"] = source
                self.json(result)
            elif re.fullmatch(r"/media/[a-f0-9]{64}\.(mp4|png)", route):
                self.file(pipeline.media / route.rsplit("/", 1)[-1])
            elif re.fullmatch(r"/exports/[a-f0-9]{64}/(effect_bilingual|source)\.ass", route):
                self.file(pipeline.exports.joinpath(*route.split("/")[2:]), download=True)
            elif route.startswith("/output/"):
                name = unquote(route.removeprefix("/output/"))
                target = pipeline.output / name
                if not re.fullmatch(r"[^/\\]+_hardsub\.(mp4|ass)", name) or target.resolve().parent != pipeline.output.resolve():
                    raise FileNotFoundError("输出文件不存在")
                self.file(target, download=target.suffix == ".ass")
            else:
                self.json({"error": "文件不存在"}, 404)

        def do_POST(self):
            if not self.trusted_host() or self.headers.get("Origin", f"http://{self.headers['Host']}") != f"http://{self.headers['Host']}":
                self.json({"error": "请求必须来自 Studio 页面"}, 403)
                return
            if self.headers.get_content_type() != "application/json":
                self.json({"error": "需要 JSON 请求"}, 415)
                return
            try:
                id, route = self.project_route(urlsplit(self.path).path)
                size = int(self.headers.get("Content-Length", 0))
                limit = MAX_SOURCE_BYTES * 4 // 3 + 4096 if route == "/api/import" and not id else 128*1024
                if not 0 < size <= limit:
                    self.json({"error": "请求体大小无效"}, 413)
                    return
                data = json.loads(self.rfile.read(size))
                if not isinstance(data, dict):
                    raise ValueError("需要 JSON 对象")
                if route == "/api/import" and not id:
                    self.json(projects.import_source(data), 201)
                    return
                if route == "/api/pick-video" and not id:
                    if self.headers.get("Origin") != f"http://{self.headers['Host']}":
                        self.json({"error": "请在 Studio 网页中选择视频文件"}, 403)
                        return
                    if not picker_lock.acquire(blocking=False):
                        self.json({"error": "文件选择器已打开，请先完成或取消选择"}, 409)
                        return
                    try:
                        self.json({"path": pick_video(data.get("initial", ""))})
                    finally:
                        picker_lock.release()
                    return
                if route == "/api/burn/cancel":
                    key = data["job"]
                    jobs.cancel(key)
                    self.json(jobs.get(key))
                    return
                pipeline = self.project_pipeline(id)
                settings = data.get("settings", projects.metadata(id)["settings"] if id else {})
                if route == "/api/project" and id:
                    self.json(projects.update(id, data))
                elif route == "/api/fetch" and id:
                    network = data.get("network", True)
                    only = data.get("source")
                    if type(network) is not bool or only not in (None, MINCHO, GOTHIC):
                        raise ValueError("字库联网选项需要布尔值")
                    self.json(jobs.submit(lambda progress: pipeline.fetch(progress, network=network,
                                                                         settings=settings, only=only)), 202)
                elif route == "/api/preview":
                    start = float(data["start"])
                    self.json(pipeline.preview(settings, start, float(data.get("end", start)),
                                               size=data.get("size", 540), still=data.get("still", False)))
                elif route == "/api/export":
                    self.json(jobs.submit(lambda progress: pipeline.export(settings, progress=progress)), 202)
                elif route == "/api/burn":
                    crf, preset = data.get("crf", DEFAULT_CRF), data.get("preset", DEFAULT_PRESET)
                    validate_encoding(crf, preset)
                    video = data.get("video")
                    if video is not None and not isinstance(video, str):
                        raise ValueError("源视频需要本机文件路径")
                    manual = pipeline.snapshot()
                    self.json(jobs.submit(lambda update, cancel, log: pipeline.burn_full(
                        settings, video.strip() if video else None, manual, crf, preset, cancel, update, log),
                        cancellable=True), 202)
                elif route in ("/api/gates", "/api/save"):
                    variant, char, ops = data["variant"], data["char"], data["ops"]
                    source = data.get("glyphSource", MINCHO)
                    library, _ = self.glyph_editor(pipeline, id, source, settings)
                    report, glyph = gates(library, variant, char, ops, regional_ink=source == GOTHIC)
                    if route == "/api/gates" or not report["passed"]:
                        self.json(report, 200 if route == "/api/gates" else 422)
                    else:
                        self.json(jobs.submit(lambda progress: self.save(
                            pipeline, id, source, variant, char, ops, glyph, data.get("revision"), settings, progress)), 202)
                else:
                    self.json({"error": "接口不存在"}, 404)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                return
            except (KeyError, ValueError, TypeError, OSError, subprocess.SubprocessError) as exc:
                self.json({"error": error_message(exc)}, 400)
            except Exception as exc:
                traceback.print_exc()
                self.json({"error": error_message(exc)}, 500)

        @staticmethod
        def glyph_editor(pipeline, id, source, settings):
            manual = pipeline.snapshot()
            if id:
                return pipeline.library_for(source, settings), pipeline.manual_for(source, settings, manual)
            if source != MINCHO:
                raise ValueError("冻结项目仅提供 KAGE 明朝字形编辑")
            return pipeline.library, manual

        @staticmethod
        def save(pipeline, id, source, variant, char, ops, glyph, revision, settings, progress):
            with pipeline.lock:
                manual = pipeline.snapshot()
                key = variant, char
                width = None
                if source == GOTHIC:
                    width = gothic_parameters(settings.get("config", {}))["kWidth"]
                    key = (source, width, *key)
                if revision != manual.get(key, {}).get("savedAt"):
                    raise ValueError("此字已有新版本，请重新加载字形")
                saved_at = datetime.now(timezone.utc).isoformat()
                manual[key] = dict(variant=variant, char=char, source="manual",
                                   savedAt=saved_at, ops=ops, glyph=glyph)
                if source == GOTHIC:
                    manual[key].update(glyphSource=source, width=width)
                result = {}
                if id:
                    with staging(pipeline.work) as stage, GEOMETRY_LOCK:
                        config = style_configuration(settings.get("config", {}), stage / "config.json")
                        pipeline.check_glyph(variant, char, glyph, config, source)
                    if all(item["ready"] for item in pipeline.preparation(settings, manual)):
                        result = pipeline.export(settings, manual, progress)
                else:
                    result = pipeline.export(settings, manual, progress)
                pipeline.commit(manual)
                identity = (variant, char, source) if id else (variant, char)
                return dict(result, savedAt=saved_at, affected=pipeline.affected(*identity),
                            inkTime=pipeline.first_ink_time(*identity))

    class StudioServer(ThreadingHTTPServer):
        def server_close(self):
            jobs.close()
            super().server_close()

    return StudioServer(("127.0.0.1", port), Handler)


def main():
    from glyphs import frozen_checks

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--node", default="node", help="Local Node executable for native KAGE width changes")
    parser.add_argument("--work", type=Path, default=HERE / ".studio", help="Studio project directory")
    args = parser.parse_args()
    frozen_checks()
    with create_server(None, args.port, work=args.work, node=args.node) as server:
        print(f"Handwrite Studio · http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
