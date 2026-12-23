"""ASS field and static override parsing for the bilingual drawing output."""

from collections import Counter
from dataclasses import dataclass, replace
from math import isfinite
import re

STYLE_FIELDS = """Name Fontname Fontsize PrimaryColour SecondaryColour OutlineColour BackColour Bold Italic
Underline StrikeOut ScaleX ScaleY Spacing Angle BorderStyle Outline Shadow Alignment MarginL MarginR MarginV Encoding""".lower().split()
EVENT_FIELDS = "layer start end style name marginl marginr marginv effect text".split()
BLOCK = re.compile(r"\{([^}]*)\}")
TAG = re.compile(r"\\([1-4]?[a-zA-Z]+)")
NUM = re.compile(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)")


def number(raw):
    result = float(raw)
    if not isfinite(result):
        raise ValueError(raw)
    return result


def color(raw, alpha=0):
    """Read an ASS color as an (alpha, BGR) pair."""
    raw = raw.strip()
    if raw.upper().startswith("&H"):
        digits = raw[2:].rstrip("&")
        value = int(digits, 16)
        return (value >> 24 if len(digits) > 6 else alpha, value & 0xFFFFFF)
    value = int(raw) & 0xFFFFFFFF
    return (value >> 24 if value > 0xFFFFFF else alpha, value & 0xFFFFFF)


@dataclass
class Event:
    line_index: int
    kind: str
    values: dict


class Document:
    def __init__(self, text):
        self.lines = text.splitlines()
        self.styles = {}
        self.style_lines = {}
        self.events = []
        self.event_end = len(self.lines)
        self.info = {}
        section, names = "", []
        for i, line in enumerate(self.lines):
            stripped = line.strip()
            if stripped.startswith("[") and stripped.endswith("]"):
                if section == "events":
                    self.event_end = i
                section, names = stripped[1:-1].lower(), []
                continue
            prefix, colon, payload = line.partition(":")
            if not colon or prefix.lstrip().startswith(";"):
                continue
            key = prefix.strip().lower()
            if section == "script info":
                self.info[key] = payload.strip()
            elif section in ("v4+ styles", "events"):
                if key == "format":
                    names = [name.strip().lower() for name in payload.split(",")]
                    required = STYLE_FIELDS if section == "v4+ styles" else EVENT_FIELDS
                    if len(set(names)) != len(names) or not set(required) <= set(names):
                        raise ValueError(f"Invalid [{section}] Format: {line}")
                    if section == "events":
                        if names[-1] != "text":
                            raise ValueError("[Events] Format must end in Text")
                        self.event_fields = names
                    else:
                        self.style_fields = names
                elif key in ("style", "dialogue", "comment"):
                    cells = payload.lstrip().split(",", len(names)-1)
                    if not names or len(cells) != len(names):
                        raise ValueError(f"Malformed [{section}] row {i+1}")
                    values = dict(zip(names, cells))
                    if key == "style":
                        name = values["name"].strip()
                        self.styles[name] = values
                        self.style_lines[name] = i
                    else:
                        self.events.append(Event(i, key, values))
        self.width, self.height = (int(self.info[k]) for k in ("playresx", "playresy"))

    def serialize(self, kind, fields, values):
        return f"{kind}: " + ",".join(values.get(field, "") for field in fields)


@dataclass(frozen=True)
class Style:
    size: float
    spacing: float
    scale_x: float
    scale_y: float
    primary: tuple
    secondary: tuple
    outline_color: tuple
    back_color: tuple
    outline: float
    shadow: float
    bold: int
    italic: int

    @classmethod
    def from_ass(cls, row):
        return cls(*(number(row[k]) for k in ("fontsize", "spacing", "scalex", "scaley")),
                   *(color(row[k]) for k in ("primarycolour", "secondarycolour", "outlinecolour", "backcolour")),
                   *(number(row[k]) for k in ("outline", "shadow")),
                   int(row["bold"]), int(row["italic"]))


NUMERIC = {"fs": "size", "fsp": "spacing", "fscx": "scale_x", "fscy": "scale_y",
           "bord": "outline", "shad": "shadow", "b": "bold", "i": "italic"}
COLORS = {"c": "primary", "1c": "primary", "3c": "outline_color", "4c": "back_color"}


def tags(block):
    """Do not read nested tags inside an ignored \t or other parenthesized tag."""
    cursor = 0
    while match := TAG.search(block, cursor):
        name = match[1].lower()
        end = match.end()
        depth = 0
        while end < len(block):
            token = block[end]
            if token == "\\" and not depth:
                break
            if token == "(":
                depth += 1
            if token == ")":
                depth = max(0, depth-1)
            end += 1
        arg = block[match.end():end].strip()
        if name.startswith("fn"):
            name = "fn"
        elif name.startswith("r"):
            name = "r"
        yield name, arg
        cursor = end


def resolve(event, row, ignored):
    base = current = Style.from_ass(row)
    position = explicit_alignment = None
    runs, cursor = [], 0
    text = event.values["text"]

    def append(chunk):
        visible = re.sub(r"\\[hNn]", " ", chunk)
        runs.extend((char, current) for char in visible)

    for block in BLOCK.finditer(text):
        append(text[cursor:block.start()])
        cursor = block.end()
        for tag, arg in tags(block[1]):
            try:
                if tag in NUMERIC:
                    key = NUMERIC[tag]
                    value = number(arg) if arg else getattr(base, key)
                    if tag == "fs" and arg.startswith(("+", "-")):
                        value = current.size + value
                    if (tag in ("fs", "fscx", "fscy") and value <= 0
                            or tag in ("bord", "shad") and value < 0):
                        raise ValueError(arg)
                    current = replace(current, **{key: value})
                elif tag in COLORS:
                    key = COLORS[tag]
                    old_alpha = getattr(current, key)[0]
                    value = color(arg, old_alpha)[1] if arg else getattr(base, key)[1]
                    current = replace(current, **{key: (old_alpha, value)})
                elif tag == "an":
                    value = int(arg)
                    if not 1 <= value <= 9:
                        raise ValueError(arg)
                    if explicit_alignment is None:
                        explicit_alignment = value
                elif tag == "pos":
                    if not arg.startswith("(") or not arg.endswith(")"):
                        raise ValueError(arg)
                    x, y = map(number, arg[1:-1].split(","))
                    if position is None:
                        position = (x, y)
                elif tag not in ("k", "kf", "ko"):
                    ignored[tag] += 1
            except (ValueError, TypeError):
                ignored[f"{tag} (invalid)"] += 1
    append(text[cursor:])
    return runs, explicit_alignment or int(row["alignment"]), position


def origin(alignment, position, margins, resolution, size):
    col, row = (alignment-1) % 3, (alignment-1) // 3
    left, right, vertical = margins
    w, h = resolution
    width, height = size
    x, y = position or ((left, (w+left-right)/2, w-right)[col], (h-vertical, h/2, vertical)[row])
    return x-col*width/2, y+row*height/2  # left, bottom (KAGE em baseline)
