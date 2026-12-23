"""Render the README animation from the bilingual example with libass."""
from pathlib import Path
import subprocess
from run_demo import ROOT, demo

def main():
    folder = ROOT / "output/bilingual"
    demo("bilingual", folder)
    target = ROOT / "docs/preview.gif"
    target.parent.mkdir(exist_ok=True)
    graph = ("ass=effect_bilingual.ass,split[top][bottom];"
             "[top]crop=960:200:374:32[t];[bottom]crop=960:200:374:738[b];"
             "[t][b]vstack,scale=720:300:flags=lanczos,split[x][y];"
             "[x]palettegen=stats_mode=diff[p];[y][p]paletteuse=dither=none")
    subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-f", "lavfi", "-i",
                    "color=c=0x102136:s=1708x960:r=24000/1001:d=5", "-filter_complex", graph,
                    "-loop", "0", str(target)], cwd=folder, check=True)

if __name__ == "__main__":
    main()
