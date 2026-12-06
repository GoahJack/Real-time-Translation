"""Benchmark first text, completion and peak RSS on a reproducible offline workload.

Run each size in a new process, with psutil installed for portable RSS reporting.
A deterministic synthetic screenshot replaces OS capture; OCR and the app's Qt
pipeline are real. The translation server is a loopback SSE fixture, not a live API.
"""
from __future__ import annotations

import argparse
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from PySide6.QtWidgets import QApplication

from app.config import load, set_
from app.pipeline import Pipeline


class FixedSSE(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length", "0")))
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.end_headers()
        try:
            time.sleep(.12)
            for n in range(18):
                chunk = json.dumps({"choices": [{"delta": {"content": f"模拟译文第 {n+1} 段。"}}]},
                                   ensure_ascii=False)
                self.wfile.write(f"data: {chunk}\n\n".encode())
                self.wfile.flush()
                time.sleep(.02)
            self.wfile.write(b"data: [DONE]\n\n")
        except (BrokenPipeError, ConnectionResetError):
            pass


def make_frame(width, height, variant):
    font_candidates = [
        Path("C:/Windows/Fonts/segoeui.ttf"),
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
    ]
    font = ImageFont.truetype(str(next((p for p in font_candidates if p.exists()), "DejaVuSans.ttf")), 19)
    with Image.new("RGB", (width, height), (25, 27, 32)) as im:
        d = ImageDraw.Draw(im)
        phrases = [
            "Please check the logs before restarting the server.",
            "The build failed because the input file was missing.",
            "Open the project settings and verify the working directory.",
            "The test now passes. Review the differences before merging.",
            "Save a copy of the results for the next review.",
        ]
        expected = []
        for i, y in enumerate(range(20, height - 25, 44)):
            if i % 4 == 3:
                continue
            text = f"{variant + i + 10}. {phrases[(i + variant) % len(phrases)]}"
            expected.append(text)
            d.text((24, y), text, font=font, fill=(238, 240, 240))
        out = np.zeros((height, width, 4), dtype=np.uint8)
        out[:, :, :3] = np.asarray(im)[:, :, ::-1]
        out[:, :, 3] = 255
    return out, expected


def run(width, height, frames, scale):
    import psutil
    process = psutil.Process()
    server = ThreadingHTTPServer(("127.0.0.1", 0), FixedSSE)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    qapp = QApplication([])
    cfg = load()
    for key, value in {
        "capture.region": [0, 0, width, height],
        "capture.interval_ms": 60000,
        "ocr.engine": "rapid",
        "ocr.scale": scale,
        "ocr.threads": 2,
        "api.base_url": f"http://127.0.0.1:{server.server_port}/v1",
        "api.api_key_enc": "local-fixture",
        "api.model": "fake-translator",
    }.items():
        set_(cfg, key, value)
    pipe = Pipeline(cfg)

    class Screen:
        frame = None

        def grab(self):
            return self.frame

        def close(self):
            pass

    screen = Screen()
    pipe._make_capturer = lambda _spec: screen
    first = None
    completed = None

    def on_rows(rows):
        nonlocal first
        if first is None and any(item["dst"] for item in rows):
            first = time.perf_counter()

    def on_done(_stats):
        nonlocal completed
        if pipe.buffer.last_dst():
            completed = time.perf_counter()

    pipe.rows_updated.connect(on_rows)
    pipe.stats_changed.connect(on_done)
    baseline = process.memory_info().rss
    samples = []
    try:
        for n in range(frames):
            screen.frame, expected = make_frame(width, height, n)
            pipe.reset_view()
            first = completed = None
            begin = time.perf_counter()
            if n == 0:
                pipe.start()
            else:
                pipe._capture_requested.set()
            while completed is None and time.perf_counter() - begin < 60:
                qapp.processEvents()
                time.sleep(.002)
            qapp.processEvents()
            if first is None or completed is None:
                raise RuntimeError("Benchmark did not receive a translation")
            recognized = "\n".join(row["src"] for row in pipe.buffer.snapshot())
            matches = sum(text.casefold() in recognized.casefold() for text in expected)
            samples.append({
                "first_ms": round((first - begin) * 1000),
                "complete_ms": round((completed - begin) * 1000),
                "ocr_ms": pipe.stats["ocr_ms"],
                "exact_fixture_lines": matches,
                "fixture_lines": len(expected),
                "recognized_lines": len(recognized.splitlines()),
            })
        try:
            import resource
            peak_bytes = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
            if sys.platform != "darwin":
                peak_bytes *= 1024
        except ImportError:
            peak_bytes = process.memory_info().peak_wset
        print(json.dumps(dict(size=f"{width}x{height}", baseline_mib=round(baseline / 2**20, 1),
                              peak_mib=round(peak_bytes / 2**20, 1), samples=samples),
                         ensure_ascii=False))
    finally:
        pipe.stop()
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--width", type=int, default=1920)
    parser.add_argument("--height", type=int, default=1080)
    parser.add_argument("--frames", type=int, default=3)
    parser.add_argument("--scale", type=float, default=2.0)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="tt-bench-") as temp:
        os.environ["TT_CONFIG_DIR"] = temp
        run(args.width, args.height, args.frames, args.scale)
