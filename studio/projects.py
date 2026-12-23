
import base64
import binascii
from pathlib import Path
from threading import RLock
from uuid import uuid4

from general import GeneralPipeline, ROLES, document, gold_enabled, outline_gradient_enabled, writing_duration
from pipeline import compose, style_configuration, style_value, EDITABLE
from glyph_sources import MINCHO, source_selection
from prepare_glyphs import atomic_json
from runtime import staging

MAX_SOURCE_BYTES = 12 * 1024 * 1024


def local_file(value, directory=None):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("请填写本机路径")
    path = Path(value.strip().strip('"')).expanduser()
    if not path.is_absolute():
        if directory is None:
            raise ValueError("上传方式需要填写 ASS 原目录，或指定视频的绝对路径")
        path = directory / path
    return path.resolve()


def video_from(doc, directory, override=None):
    if override:
        return local_file(override, directory)
    # Aegisub writes Video File in Project Garbage while other tools put it in Script Info.
    for line in doc.lines:
        field, colon, value = line.partition(":")
        if colon and field.strip().casefold() == "video file":
            video = value.strip().strip('"')
            if video and not video.startswith("?"):
                path = Path(video).expanduser()
                if directory or path.is_absolute():
                    return local_file(video, directory)
    return None


def validate_settings(settings, styles, roles, temp):
    allowed = {"styles", "config", "mode", "compact", "writingDurationMs", "outlineGradient", "goldEnabled"}
    if not isinstance(settings, dict) or set(settings) - allowed:
        raise ValueError("无效样式配置")
    gold_enabled(settings)
    outline_gradient_enabled(settings)
    writing_duration(settings)
    if not isinstance(settings.get("compact", False), bool) and settings.get("compact") not in ("light", "fast", "paired"):
        raise ValueError("compact 必须是布尔值、light、fast 或 paired")
    for name, changes in settings.get("styles", {}).items():
        if not changes:
            continue
        if name not in styles or roles.get(name) not in ("cn", "jp") or set(changes) - set(EDITABLE):
            raise ValueError(f"不支持编辑样式 {name} 或其中的字段")
        for key, value in changes.items():
            style_value(key, value)
    style_configuration(settings.get("config", {}), temp)
    mode = settings.get("mode", "source")
    if mode != "source":
        raise ValueError("未知导出模式")
    return settings


def project_options(doc, options, before, directory):
    roles = options.get("roles", before.get("roles", {}))
    if not isinstance(roles, dict) or set(roles) - set(doc.styles) or any(v not in ROLES for v in roles.values()):
        raise ValueError("样式角色需要是 cn、jp 或 static")
    comments = options.get("animateComments", before.get("animateComments", False))
    if type(comments) is not bool:
        raise ValueError("Comment 动画选项需要布尔值")
    fonts = options.get("fonts", before.get("fonts", {}))
    if not isinstance(fonts, dict) or set(fonts) - set(doc.styles):
        raise ValueError("字体路径需要按样式指定")
    video_override = options.get("video", before.get("videoOverride", ""))
    if not isinstance(video_override, str):
        raise ValueError("视频路径需要是字符串")
    video = video_from(doc, directory, video_override)
    glyph_sources = source_selection(options.get("glyphSources", before.get("glyphSources", {})), doc.styles)
    return dict(roles={name: roles.get(name, "static") for name in doc.styles}, animateComments=comments,
                fonts=fonts, glyphSources=glyph_sources, videoOverride=video_override, video=str(video) if video else None)


class Projects:
    def __init__(self, studio, node="node"):
        self.root = Path(studio) / "projects"
        self.node = node
        self.lock = RLock()
        self.instances = {}

    def listing(self):
        with self.lock:
            projects = [compose.read(path) for path in self.root.glob("*/project.json")]
        return sorted(({"id": p["id"], "name": p["name"]} for p in projects),
                      key=lambda p: (p["name"].casefold(), p["id"]))

    def metadata(self, id):
        return compose.read(self.root / id / "project.json")

    def pipeline(self, id):
        with self.lock:
            if id not in self.instances:
                self.instances[id] = self.open(self.metadata(id))
            return self.instances[id]

    def open(self, meta, previous=None):
        id = meta["id"]
        folder = self.root / id
        path = folder / "input.ass"
        project = GeneralPipeline(path, folder, video=meta["video"], node=self.node, roles=meta["roles"],
                                  comments=meta["animateComments"], fonts=meta["fonts"],
                                  glyph_sources=meta.get("glyphSources"),
                                  asset_root=meta["sourceDirectory"], url_prefix=f"/projects/{id}",
                                  )
        if previous is not None:
            project.lock = previous.lock
            project.manual_lock = previous.manual_lock
            project.preview_locks = previous.preview_locks
        return project

    def import_source(self, payload):
        original = payload.get("path")
        uploaded = payload.get("ass")
        if bool(original) == bool(uploaded):
            raise ValueError("请选择上传 ASS 或填写本机 ASS 路径")
        if original:
            path = local_file(original, Path.cwd())
            if path.suffix.lower() != ".ass":
                raise ValueError("请输入 ASS 文件路径")
            raw, name, directory = path.read_bytes(), path.name, path.parent
        else:
            try:
                raw = base64.b64decode(uploaded, validate=True)
            except (binascii.Error, TypeError) as exc:
                raise ValueError("上传内容不是有效的 ASS 文件") from exc
            name = Path(payload.get("name", "uploaded.ass")).name
            origin = payload.get("directory")
            directory = local_file(origin) if origin else None
        if uploaded and (len(raw) > MAX_SOURCE_BYTES or Path(name).suffix.lower() != ".ass"):
            raise ValueError("请选择 12 MiB 以内的 ASS 文件")
        doc = document(raw)
        options = project_options(doc, payload, dict(roles={}, animateComments=False), directory)
        id = uuid4().hex
        meta = dict(id=id, name=name, originalPath=str(path) if original else None,
                    sourceDirectory=str(directory) if directory else None, settings={},
                    **options)
        self.root.mkdir(parents=True, exist_ok=True)
        with self.lock, staging(self.root) as stage:
            folder = stage / id
            folder.mkdir()
            (folder / "input.ass").write_bytes(raw)
            atomic_json(folder / "project.json", meta)
            folder.rename(self.root / id)
        return meta

    def update(self, id, payload):
        with self.lock:
            before = self.metadata(id)
            project = self.pipeline(id)
            directory = Path(before["sourceDirectory"]) if before["sourceDirectory"] else None
            options = project_options(project.doc, payload, before, directory)
            settings = payload.get("settings", before["settings"])
            if not isinstance(settings, dict):
                raise ValueError("无效样式配置")
            if "settings" not in payload:
                settings = settings | {"styles": {k: v for k, v in settings.get("styles", {}).items()
                                                 if options["roles"].get(k) != "static"}}
            with staging(project.work) as stage:
                settings = validate_settings(settings, project.doc.styles, options["roles"], stage / "config.json")
            meta = before | options | {"settings": settings}
            if meta != before:
                atomic_json(project.work / "project.json", meta)
                if any(before.get(key) != value for key, value in options.items()):
                    self.instances[id] = self.open(meta, project)
            return meta
