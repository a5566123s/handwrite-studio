"""Assemble a bilingual ASS from a role map, a glyph library, and Studio settings."""

import argparse
from pathlib import Path
import shutil

from runtime import LIBRARY


def main():
    from general import GeneralPipeline, document
    from pipeline import compose, SECTIONS
    from prepare_glyphs import atomic_json
    from projects import project_options, validate_settings
    from runtime import staging
    from burn import check_output

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--work", type=Path, help="Reusable project work directory, defaults to OUTPUT/.studio")
    parser.add_argument("--library", type=Path, default=LIBRARY, help="Directory containing index.json")
    parser.add_argument("--config", type=Path, help="JSON with roles, glyphSources, animateComments, video and settings")
    parser.add_argument("--writing-duration-ms", type=int, help="Fixed writing duration per animated character (general source projects)")
    parser.add_argument("--gold", action=argparse.BooleanOptionalAction,
                        help="Enable or disable the moving gold highlight (default: on)")
    parser.add_argument("--outline-gradient", action=argparse.BooleanOptionalAction,
                        help="White lyrics with per-character outlines and blur3 (general source projects)")
    parser.add_argument("--fetch", action="store_true", help="Allow missing KAGE data to be fetched from GlyphWiki")
    parser.add_argument("--prepare-only", action="store_true", help="Write glyph report without generating ASS")
    parser.add_argument("--node", default="node")
    args = parser.parse_args()
    try:
        source = args.source.resolve()
        if source.suffix.lower() != ".ass":
            raise ValueError("请输入 .ass 文件")
        raw = source.read_bytes()
        doc = document(raw)
        payload = compose.read(args.config) if args.config else {}
        if set(payload) <= set(compose.DEFAULT) and payload:
            for key in payload.keys() - set(SECTIONS):
                if payload[key] != compose.DEFAULT[key]:
                    raise ValueError(f"不支持更改 {key}，请使用 Studio settings")
            payload = {"settings": {"config": {k: payload[k] for k in payload if k in SECTIONS}}}
        defaults = dict(roles={}, animateComments=False)
        if "roles" not in payload:
            raise ValueError("请在 --config 中指定样式角色 roles")
        options = project_options(doc, payload, defaults, source.parent)
        work = (args.work or args.output / ".studio").resolve()
        library = args.library.resolve()
        pipeline = GeneralPipeline(source, work, video=options["video"], roles=options["roles"],
                                   comments=options["animateComments"], fonts=options["fonts"],
                                   glyph_sources=options["glyphSources"],
                                   node=args.node, library_root=library)
        settings = payload.get("settings", {})
        if args.writing_duration_ms is not None:
            settings = dict(settings, writingDurationMs=args.writing_duration_ms)
        if args.gold is not None:
            settings = dict(settings, goldEnabled=args.gold)
        if args.outline_gradient is not None:
            settings = dict(settings, outlineGradient=args.outline_gradient)
        with staging(work) as stage:
            settings = validate_settings(settings, doc.styles, options["roles"], stage / "config.json")
        progress = lambda message: print(message, flush=True)
        report = pipeline.fetch(progress, network=args.fetch, settings=settings)
        atomic_json(args.output / "glyphs.json", report)
        blocked = [g for g in report if not g["ready"]]
        if blocked:
            lines = [f"{g['char']} {g['variant']} · {g['status']} · {' / '.join(g['errors'])}" for g in blocked]
            raise ValueError("字形待处理\n" + "\n".join(lines))
        if not args.prepare_only:
            exported = pipeline.export(settings)
            generated = pipeline.work / exported["url"].lstrip("/")
            for name in (compose.DRAW, compose.REF, "frames/timeline.json", "frames/style.json", "source.ass"):
                incoming = generated.parent / name
                if incoming.is_file():
                    target = args.output / name
                    check_output(target, source)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(incoming, target)
            print(args.output / compose.DRAW)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
