"""Run a headless Chrome/Edge smoke test in a temporary local project."""
from acceptance import HERE, staging, create_server
import subprocess
import sys
from threading import Thread

def main():
    root = HERE / ".studio"
    root.mkdir(exist_ok=True)
    with staging(root) as work, create_server(None, 0, work=work) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            subprocess.run(["node", str(HERE / "tests/browser_smoke.mjs"),
                            f"http://127.0.0.1:{server.server_port}", sys.argv[1],
                            str(HERE.parent / "examples/bilingual/input.ass"), *sys.argv[2:]], check=True, timeout=150)
        finally:
            server.shutdown()
            thread.join()

if __name__ == "__main__":
    main()
