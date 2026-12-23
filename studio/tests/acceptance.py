"""Run the Studio HTTP, frozen-geometry, libass pixel and timing acceptance checks."""

from collections import Counter
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from threading import Thread
from time import monotonic, sleep
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from runtime import HERE
import numpy as np
from PIL import Image
from pipeline import Pipeline, compose, staging
from server import create_server


class Client:
    def __init__(self, server):
        self.base = f"http://127.0.0.1:{server.server_port}"

    def get(self, path, headers=None):
        with urlopen(Request(self.base + path, headers=headers or {}), timeout=150) as response:
            return response.read()

    def json(self, path, payload=None):
        if payload is None:
            return json.loads(self.get(path))
        raw = json.dumps(payload, ensure_ascii=False).encode()
        request = Request(self.base + path, data=raw, headers={"Content-Type": "application/json"})
        try:
            with urlopen(request, timeout=150) as response:
                return json.load(response)
        except HTTPError as exc:
            raise AssertionError((path, exc.code, json.load(exc))) from exc

    def job(self, path, payload):
        key = self.json(path, payload)["job"]
        deadline = monotonic() + 300
        while monotonic() < deadline:
            job = self.json("/api/job?id=" + key)
            if job["state"] == "done":
                return job["result"]
            assert job["state"] != "failed", job["message"]
            sleep(.2)
        raise AssertionError(f"Job timed out: {path}")


def movie_frames(path):
    probe = subprocess.check_output(["ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_entries", "frame=best_effort_timestamp_time:stream=codec_name,width,height",
        "-of", "json", str(path)], timeout=120)
    payload = json.loads(probe)
    stream = payload["streams"][0]
    return np.array([float(f["best_effort_timestamp_time"]) for f in payload["frames"]]), stream
