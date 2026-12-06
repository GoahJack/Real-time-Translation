"""Compare v1 and v2 frame-gating CPU time on identical synthetic input."""
from __future__ import annotations

import statistics
import sys
import time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np
from app.capture import signature


def old_gate(frame, size=16):
    black = frame[..., :3].astype(np.float32).mean(axis=2).std() < 1.0
    if black:
        return
    h, w = frame.shape[:2]
    ys = np.linspace(0, h, size + 1).astype(int)
    xs = np.linspace(0, w, size + 1).astype(int)
    gray = frame[..., :3].astype(np.float32).mean(axis=2)
    out = np.zeros((size, size), dtype=np.float32)
    for i in range(size):
        for j in range(size):
            out[i, j] = gray[ys[i]:ys[i+1], xs[j]:xs[j+1]].mean()
    return out


def new_gate(frame):
    sig = signature(frame)
    return sig if float(sig.std()) >= 0.6 else None


def elapsed(fn, frame):
    for _ in range(5):
        fn(frame)
    samples = []
    for _ in range(40):
        begin = time.perf_counter()
        fn(frame)
        samples.append((time.perf_counter() - begin) * 1000)
    return statistics.median(samples)


if __name__ == "__main__":
    rng = np.random.default_rng(20261206)
    for w, h in ((640, 360), (1280, 720), (1920, 1080)):
        frame = rng.integers(0, 256, (h, w, 4), dtype=np.uint8)
        old, new = elapsed(old_gate, frame), elapsed(new_gate, frame)
        print(f"{w}×{h}: v1 {old:.2f} ms | v2 {new:.2f} ms | {old/new:.1f}×")
