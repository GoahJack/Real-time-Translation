"""抓屏与帧统计（真实屏幕，不需要虚拟机）。"""

from __future__ import annotations

import numpy as np
import pytest

from app.capture import (
    CaptureError,
    RegionCapturer,
    frame_stats,
    is_black,
    normalize_region,
    signature,
    signature_diff,
)


def test_normalize_region_rounds():
    assert normalize_region((1.4, 2.6, 10.2, 20.9)) == (1, 3, 10, 21)


def test_normalize_region_rejects_bad_values():
    with pytest.raises(CaptureError):
        normalize_region((0, 0, 0, 10))
    with pytest.raises(CaptureError):
        normalize_region(("a", 0, 10, 10))


def test_signature_shape_and_scale():
    frame = np.zeros((64, 32, 4), dtype=np.uint8)
    sig = signature(frame)
    assert sig.shape == (16, 16)
    assert sig.max() == 0


def test_signature_diff_detects_change():
    a = signature(np.zeros((32, 32, 4), dtype=np.uint8))
    b = signature(np.full((32, 32, 4), 255, dtype=np.uint8))
    assert signature_diff(a, a) == 0.0
    assert signature_diff(a, b) > 0.9
    assert signature_diff(a, None) == 1.0


def test_is_black():
    black = np.zeros((32, 32, 4), dtype=np.uint8)
    noisy = np.random.default_rng(0).integers(0, 255, (32, 32, 4), dtype=np.uint8)
    assert is_black(black)
    assert not is_black(noisy)


def test_frame_stats_reports_min_max_mean():
    frame = np.zeros((10, 10, 4), dtype=np.uint8)
    stats = frame_stats(frame)
    assert stats["mean"] == 0.0
    assert stats["shape"] == [10, 10, 4]


def test_grab_real_screen_region():
    try:
        frame = RegionCapturer([120, 120, 240, 120]).grab()
    except CaptureError as exc:  # 锁屏 / 无桌面时跳过
        pytest.skip(f"当前会话无法抓屏：{exc}")
    assert frame.shape[0] == 120 and frame.shape[1] == 240
    assert frame.shape[2] >= 3

def test_capturer_uses_provider_each_grab(monkeypatch):
    import mss

    class StubMSS:
        def grab(self, r):
            return np.zeros((r["height"], r["width"], 4), dtype=np.uint8)

        def close(self):
            pass

    monkeypatch.setattr(mss, "MSS", StubMSS, raising=False)
    calls = []

    def provider():
        calls.append(1)
        return (10, 10, 48, 32)

    cap = RegionCapturer(provider=provider)
    frame = cap.grab()
    assert len(calls) == 1
    assert frame.shape[0] == 32 and frame.shape[1] == 48


def test_capturer_provider_error_becomes_capture_error():
    def provider():
        raise LookupError("no such window")

    with pytest.raises(CaptureError, match="定位窗口失败"):
        RegionCapturer(provider=provider).grab()


def test_capturer_requires_region_or_provider():
    with pytest.raises(CaptureError):
        RegionCapturer()
