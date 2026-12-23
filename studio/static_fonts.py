"""Resolve rendered text to the bundled, licensed font faces."""

from functools import lru_cache
import re
import unicodedata

from fontTools.ttLib import TTFont

from glyph_sources import ANIMCJK, GOTHIC, MINCHO, NOTO
from runtime import HERE

FONT_DIR = HERE.parent / "assets/fonts"
FONTS = {
    MINCHO: {"cn": "SourceHanSerifCN-Bold.otf", "jp": "SourceHanSerifJP-Bold.otf"},
    GOTHIC: {"cn": "NotoSansCJKsc-Regular.otf", "jp": "NotoSansCJKjp-Regular.otf"},
    ANIMCJK: {"cn": "LXGWWenKaiGBLite-Regular.ttf", "jp": "KleeOne-Regular.ttf"},
}
FONTS[NOTO] = FONTS[GOTHIC]
FONT_TAG = re.compile(r"\\fn[^\\})]*", re.IGNORECASE)
STYLE_RESET = re.compile(r"\\r([^\\})]*)", re.IGNORECASE)
OVERRIDE = re.compile(r"\{[^}]*\}")
DRAW_MODE = re.compile(r"\\p(\d+)(?=\\|\}|\s)", re.IGNORECASE)


@lru_cache(maxsize=len(FONTS) * 2)
def font_face(filename):
    path = FONT_DIR / filename
    with TTFont(path, lazy=True) as face:
        hmtx = face["hmtx"].metrics
        em = face["head"].unitsPerEm
        widths = {code: hmtx[glyph][0] / em for code, glyph in face.getBestCmap().items()}
        names = {n.toUnicode().casefold() for n in face["name"].names if n.nameID in (1, 16)}
        return path, face["name"].getDebugName(1), names, widths


def strip_font_tags(text):
    return OVERRIDE.sub(lambda block: FONT_TAG.sub("", block[0]), text)


def keep_character(char):
    return unicodedata.category(char) not in ("Cc", "Cf") and char not in ("\ufe0e", "\ufe0f")


def retained_text(text, style, styles):
    active_style, drawing, end = style, False, 0
    for block in OVERRIDE.finditer(text):
        if not drawing:
            yield active_style, text[end:block.start()]
        for action in re.finditer(f"({STYLE_RESET.pattern})|({DRAW_MODE.pattern})", block[0], re.IGNORECASE):
            if action[2] is not None:
                requested = action[2].strip()
                active_style = requested if requested in styles else style
                drawing = False
            else:
                drawing = int(action[4]) > 0
        end = block.end()
    if not drawing:
        yield active_style, text[end:]


def normalize_static(text):
    return re.sub(r"\\[Nn]", "", text).replace(r"\h", "\u00a0")


def strip_font_attachments(lines):
    keep = True
    result = []
    for line in lines:
        if line.lstrip().startswith("["):
            keep = line.strip().casefold() != "[fonts]"
        if keep:
            result.append(line)
    return result


def resolve_face(source, region, fontname, characters):
    preferred = FONTS[source][region]
    candidates = dict.fromkeys([preferred, FONTS[GOTHIC][region]])
    for path, family, aliases, widths in map(font_face, candidates):
        if characters <= widths.keys():
            return path, fontname if fontname.strip().casefold() in aliases else family, widths
    missing = "".join(chr(code) for code in sorted(characters - widths.keys()))
    raise ValueError(f"开源静态字体缺字 {missing}（{family}）")
