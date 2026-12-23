"""Fetch exact GlyphWiki IDs and recursively cache unmodified API responses."""


from datetime import datetime, timezone
import json
from pathlib import Path
import re
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, parse_qs
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent

ENDPOINT = "https://glyphwiki.org/get_source.cgi"
KANA = ''.join(map(chr,range(0x3041,0x3100)))
ID = re.compile(r"[a-z0-9_-]+(?:@[0-9]+)?", re.ASCII)


def write_json(file, data):
    file.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def records(data):
    return [row.split(":") for row in data.rstrip("$").split("$")]


def decode(body):
    fields = parse_qs(body.strip(), keep_blank_values=True)
    data, = fields["data"]
    if data == "nodata":
        return "missing", None, []
    dependencies = set()
    for row in records(data):
        if len(row) < 7:
            raise ValueError(f"Invalid KAGE record {row}")
        int(row[0])
        if int(row[0]) == 99:
            if len(row) < 8 or not ID.fullmatch(row[7]):
                raise ValueError(f"Invalid component reference {row}")
            dependencies.add(row[7])
    return "ok", data, sorted(dependencies)


def load(glyph_id, offline, cache):
    if not ID.fullmatch(glyph_id):
        raise ValueError(glyph_id)
    path = cache / f"{glyph_id}.json"
    previous = json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
    if previous and (offline or previous["status"] in {"ok", "missing"}):
        return previous
    url = ENDPOINT + "?" + urlencode({"name": glyph_id})
    obj = dict(id=glyph_id, url=url, status="uncached", dependencies=[])
    if offline:
        return obj
    for attempt in range(3):
        try:
            request = Request(url, headers={"User-Agent": "Handwrite-Studio/0.1"})
            with urlopen(request, timeout=20) as response:
                obj.update(httpStatus=response.status, raw=response.read().decode("utf-8"))
            obj["status"], obj["data"], obj["dependencies"] = decode(obj["raw"])
            obj.pop("error", None)
            break
        except (HTTPError, URLError, TimeoutError, ValueError, KeyError) as error:
            obj.update(status="failed", error=str(error))
            if isinstance(error, HTTPError):
                obj.update(httpStatus=error.code, raw=error.read().decode("utf-8", errors="replace"))
            if attempt < 2:
                time.sleep(1 + attempt)
    obj["fetchedAtUtc"] = datetime.now(timezone.utc).isoformat()
    write_json(path, obj)
    return obj


def coverage(root, entries):
    dependencies, problems = set(), {}
    def walk(glyph_id, stack):
        if glyph_id in stack:
            problems[glyph_id] = "cycle"
            return
        if glyph_id in dependencies:
            return
        dependencies.add(glyph_id)
        item = entries[glyph_id]
        if item["status"] != "ok":
            problems[glyph_id] = item["status"]
        for child in item["dependencies"]:
            walk(child, stack | {glyph_id})
    walk(root, set())
    dependencies.remove(root)
    return sorted(dependencies), problems


def alias_target(glyph_id, entries):
    seen = set()
    while entries[glyph_id]["status"] == "ok" and glyph_id not in seen:
        seen.add(glyph_id)
        rows = records(entries[glyph_id]["data"])
        if len(rows) != 1 or rows[0][:7] != ["99", "0", "0", "0", "0", "200", "200"]:
            break
        if any(float(n) != 0 for n in rows[0][8:] if n):
            break
        glyph_id = rows[0][7]
    return glyph_id
