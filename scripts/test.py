"""Run the release tests from the project virtual environment."""
from pathlib import Path
import argparse
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--online", action="store_true", help="Also request the live GlyphWiki fixtures")
    parser.add_argument("--browser", help="Chrome or Edge executable to exercise the web interface")
    args = parser.parse_args()
    python = [sys.executable, "-B", "-X", "utf8"]
    subprocess.run([*python, "scripts/check_environment.py"], cwd=ROOT, check=True)
    for script in ("web/app.js", "export_native.mjs", "export_units.mjs", "tests/browser_smoke.mjs"):
        subprocess.run(["node", "--check", "studio/" + script], cwd=ROOT, check=True)
    tests = [(name,) for name in ("duration_acceptance", "paired_acceptance", "gradient_acceptance",
                                   "sources", "noto_source", "latin_source", "general_acceptance", "burn_acceptance", "library_check")]
    if args.online:
        tests.append(("general_acceptance", "--online"))
    if args.browser:
        tests.extend([("browser", args.browser), ("browser", args.browser, "--noto")])
    for name, *extra in tests:
        print("Running", name, flush=True)
        subprocess.run([*python, f"studio/tests/{name}.py", *extra], cwd=ROOT, check=True)
    print("PASS", len(tests), "suites")


if __name__ == "__main__":
    main()
