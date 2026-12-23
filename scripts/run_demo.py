"""Render the public examples using only local resources."""
import argparse
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = {"basic": 5.25, "bilingual": 5.25, "overlapping": 3}


def demo(name, destination):
    folder = ROOT / "examples" / name
    subprocess.run([sys.executable, "-B", "-X", "utf8", "studio/assemble.py", str(folder / "input.ass"),
                    "--config", str(folder / "config.json"), "--output", str(destination)], cwd=ROOT, check=True)
    subprocess.run(["ffmpeg", "-hide_banner", "-v", "error", "-nostdin", "-y", "-f", "lavfi", "-i",
                    f"color=c=0x102136:s=854x480:r=24000/1001:d={EXAMPLES[name]}", "-vf",
                    "ass=effect_bilingual.ass", "-an", "-c:v", "libx264", "-crf", "15",
                    "-pix_fmt", "yuv420p", "-movflags", "+faststart", "preview.mp4"], cwd=destination, check=True)
    print(destination / "preview.mp4", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("example", choices=[*EXAMPLES, "all"], default="all", nargs="?")
    parser.add_argument("--output", type=Path, default=ROOT / "output")
    args = parser.parse_args()
    for name in EXAMPLES if args.example == "all" else [args.example]:
        demo(name, args.output.resolve() / name)


if __name__ == "__main__":
    main()
