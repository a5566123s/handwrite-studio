"""Fail early on incomplete installations."""
from pathlib import Path
import json
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "studio"))
import runtime
import fontTools, numpy, PIL, scipy, shapely
from static_fonts import FONTS, font_face
from glyphs import GlyphLibrary, frozen_checks

def check():
    if not __debug__:
        raise SystemExit("Do not disable geometry checks with -O.")
    for mod in (fontTools, numpy, PIL, scipy, shapely):
        print(mod.__name__, mod.__version__)
    for tool in ("ffmpeg", "ffprobe"):
        print(subprocess.check_output([tool, "-version"]).decode(errors="replace").splitlines()[0])
    for option, feature in [("-filters", " ass "), ("-encoders", " libx264 ")]:
        if feature not in subprocess.check_output(["ffmpeg", "-hide_banner", option]).decode(errors="replace"):
            raise SystemExit("Missing FFmpeg support for" + feature)
    subprocess.run(["node", "--input-type=module", "-e",
                    "import {Kage} from '@kurgm/kage-engine';new Kage();console.log(process.version)"], cwd=ROOT, check=True)
    package = json.loads((ROOT / "node_modules/@kurgm/kage-engine/package.json").read_bytes())
    assert package["version"] == "0.7.0"
    for family in FONTS.values():
        for name in family.values():
            font_face(name)
    for folder, char in (("svgsZhHans", "此"), ("svgsJa", "十"), ("svgsJaKana", "あ")):
        if not (ROOT / "assets/animcjk" / folder / f"{ord(char)}.svg").is_file():
            raise SystemExit(f"Missing AnimCJK folder: {folder}")
    frozen_checks()
    library = GlyphLibrary()
    assert not library.missing
    print("OK", {k:len(v) for k,v in library.entries.items()})

if __name__ == "__main__":
    check()
