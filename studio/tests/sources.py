"""Exercise all three sources, compare the historical synthetic sample, audit every frame."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
from acceptance import HERE, np, compose, staging
from general import GeneralPipeline
from burn import stage_fonts

GOLDEN = "274b704ec55847b8170350d644ed1a6d099bf4ec3a5b87de3b2e2218dab0bdde"


def frames(path, fonts):
    video = "color=c=0x102136:s=960x540:r=24000/1001:d=5"
    process = subprocess.Popen(["ffmpeg", "-v", "error", "-nostdin", "-f", "lavfi", "-i", video,
                                "-vf", f"ass={path.name}{fonts}", "-pix_fmt", "rgb24", "-f", "rawvideo", "-"],
                               cwd=path.parent, stdout=subprocess.PIPE)
    with process:
        while data := process.stdout.read(960 * 540 * 3):
            assert len(data) == 960 * 540 * 3
            yield sha256(data).digest()
    assert process.returncode == 0


def main():
    root = HERE / ".studio"
    root.mkdir(exist_ok=True)
    with staging(root) as work:
        source = Path(__file__).parent / "fixtures/sources.ass"
        choices = {"default": "mincho", "styles": {"JP": "gothic", "Kai": "animcjk",
                                                    "Sign": "animcjk", "GothicCN": "gothic"}}
        project = GeneralPipeline(source, work, roles={"CN": "cn", "JP": "jp", "Kai": "jp", "Sign": "static"},
                                  glyph_sources=choices)
        prepared = project.fetch(print, network=False)
        assert all(item["ready"] for item in prepared), prepared
        def export(settings):
            return work / project.export(settings)["url"].lstrip("/")
        path = export({})
        digest = sha256(path.read_bytes()).hexdigest()
        print("Sample SHA256", digest, path.stat().st_size, flush=True)
        fonts = stage_fonts(path.parent, project.font_paths())
        reference = path.parent / compose.REF
        ref = list(frames(reference, stage_fonts(reference.parent, project.font_paths())))
        raw = list(frames(path, fonts))
        assert len(raw) == len(ref) == 120 and raw[108:] == ref[108:]
        strict = export({"compact": True})
        assert raw == list(frames(strict, stage_fonts(strict.parent, project.font_paths())))
        chars = [c for row in compose.read(path.parent / "frames/timeline.json")["rows"] for c in row["chars"]]
        for c in chars:
            assert min(np.diff(c["bodyArea"]), default=0) >= -1e-9 and c["bodyArea"][-1] == 1
            assert c["maxGoldRatio"] < 1
        metrics = {key:max(c[key] for c in chars) for key in
                   ("maxRawRetreat","maxFrontEdge","maxGoldRatio","maxFrameGain")}
        metrics["goldWidthP10P90"] = {k: np.percentile([w for c in chars if c["glyphSource"] == k
                                                       for w in c["goldWidth"]], [10, 90]).tolist()
                                      for k in ("mincho","gothic","animcjk")}
        print(json.dumps(metrics))
        assert digest == GOLDEN, digest
        print("PASS: 120/120 mask-verified frames identical, 12/12 final frames identical")

if __name__ == "__main__":
    main()
