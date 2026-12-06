"""屏幕抓取：mss 区域捕获 + 帧变化检测 + 黑帧检测。"""

from __future__ import annotations

import numpy as np


class CaptureError(RuntimeError):
    pass


def normalize_region(region) -> tuple[int, int, int, int]:
    try:
        x, y, w, h = (int(round(float(v))) for v in region)
    except Exception as exc:  # noqa: BLE001
        raise CaptureError(f"非法区域：{region!r}") from exc
    if w <= 0 or h <= 0:
        raise CaptureError(f"区域尺寸非法：{region!r}")
    return x, y, w, h


class RegionCapturer:
    """在创建它的线程里懒加载 mss 实例（mss 对象不跨线程复用）。

    传入 region 则固定区域；传入 provider 则每次抓屏前调用它取区域
    （用于"跟随窗口"模式，窗口移动后自动跟着走）。
    """

    def __init__(self, region=None, provider=None) -> None:
        self.region = normalize_region(region) if region is not None else None
        self.provider = provider
        self._sct = None
        if self.region is None and provider is None:
            raise CaptureError("没有可用的捕获区域")

    def set_region(self, region) -> None:
        self.region = normalize_region(region)

    def grab(self) -> np.ndarray:
        if self._sct is None:
            try:
                import mss  # 延迟导入，便于无依赖环境下做纯逻辑测试
            except ImportError as exc:
                raise CaptureError("缺少 mss，请先运行安装脚本") from exc
            factory = getattr(mss, "MSS", None) or mss.mss
            self._sct = factory()
        region = self.region
        if self.provider is not None:
            try:
                region = normalize_region(self.provider())
            except CaptureError:
                raise
            except Exception as exc:  # noqa: BLE001
                raise CaptureError(f"定位窗口失败：{exc}") from exc
        if region is None:
            raise CaptureError("没有可用的捕获区域")
        x, y, w, h = region
        try:
            shot = self._sct.grab({"left": x, "top": y, "width": w, "height": h})
        except Exception as exc:  # noqa: BLE001
            raise CaptureError(f"抓屏失败：{exc}") from exc
        frame = np.asarray(shot)
        if frame.ndim != 3 or frame.shape[2] < 3:
            raise CaptureError("抓屏返回格式异常")
        return frame


def signature(frame: np.ndarray, size: int = 16) -> np.ndarray:
    """把帧压成 size×size 灰度缩略图，用于快速比较变化。"""
    if frame is None or frame.size == 0:
        return np.zeros((size, size), dtype=np.float32)
    h, w = frame.shape[:2]
    if h < size or w < size:
        return np.zeros((size, size), dtype=np.float32)
    ys = np.linspace(0, h, size + 1).astype(int)
    xs = np.linspace(0, w, size + 1).astype(int)
    gray = frame[..., :3].astype(np.float32).mean(axis=2)
    out = np.zeros((size, size), dtype=np.float32)
    for i in range(size):
        y0, y1 = ys[i], max(ys[i] + 1, ys[i + 1])
        for j in range(size):
            x0, x1 = xs[j], max(xs[j] + 1, xs[j + 1])
            block = gray[y0:y1, x0:x1]
            if block.size:
                out[i, j] = float(block.mean())
    return out


def signature_diff(a: np.ndarray, b: np.ndarray) -> float:
    if a is None or b is None or a.shape != b.shape:
        return 1.0
    return float(np.abs(a - b).mean() / 255.0)


def is_black(frame: np.ndarray, threshold: float = 1.0) -> bool:
    """方差接近 0 = 全黑/全色块，通常意味着抓到了受保护窗口。"""
    if frame is None or frame.size == 0:
        return True
    gray = frame[..., :3].astype(np.float32).mean(axis=2)
    return float(gray.std()) < threshold


def frame_stats(frame: np.ndarray) -> dict:
    gray = frame[..., :3].astype(np.float32).mean(axis=2)
    return {
        "mean": round(float(gray.mean()), 2),
        "std": round(float(gray.std()), 2),
        "shape": list(frame.shape),
    }
