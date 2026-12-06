"""Windows 自带 OCR（winsdk，实验性后端）。需 pip install winsdk。

优势：零模型下载、速度极快。限制：需要系统装有对应语言的 OCR 组件，
中文版 Windows 常见情况是只有 zh-Hans；英文识别质量不如 RapidOCR。
"""

from __future__ import annotations

import asyncio
import threading

import numpy as np

from .base import OcrEngine, OcrResult, assemble_lines, preprocess

try:  # pragma: no cover - 取决于是否安装 winsdk
    from winsdk.windows.globalization import Language
    from winsdk.windows.graphics.imaging import BitmapDecoder, SoftwareBitmap, BitmapPixelFormat
    from winsdk.windows.media.ocr import OcrEngine as WinOcrEngine
    from winsdk.windows.storage.streams import DataWriter, InMemoryRandomAccessStream

    _AVAILABLE = True
except Exception:  # noqa: BLE001
    _AVAILABLE = False


def available() -> bool:
    return _AVAILABLE


class WindowsOcrEngine(OcrEngine):
    name = "windows"

    def __init__(self, scale: float = 2.0, min_score: float = 0.5, lang: str = "en-US") -> None:
        if not _AVAILABLE:
            raise RuntimeError("未安装 winsdk，Windows OCR 后端不可用")
        self.scale = float(scale)
        self.min_score = float(min_score)
        self.lang = lang
        self._engine = None
        self._loop = None
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ #
    def _ensure(self):
        if self._engine is not None:
            return self._engine
        engine = None
        try:
            language = Language(self.lang)
            if WinOcrEngine.is_language_supported(language):
                engine = WinOcrEngine.try_create_from_language(language)
        except Exception:  # noqa: BLE001
            engine = None
        if engine is None:
            engine = WinOcrEngine.try_create_from_user_profile_languages()
        if engine is None:
            raise RuntimeError("系统没有可用的 OCR 语言组件")
        self._engine = engine
        return engine

    def _run_async(self, coro):
        loop = asyncio.new_event_loop()
        try:
            return loop.run_until_complete(coro)
        finally:
            loop.close()

    # ------------------------------------------------------------------ #
    def recognize(self, frame_bgra: np.ndarray) -> OcrResult:
        engine = self._ensure()
        image = preprocess(frame_bgra, self.scale)
        with self._lock:
            result = self._run_async(self._recognize_async(engine, image))
        items: list[dict] = []
        if result is None:
            return OcrResult()
        for line in result.lines:
            text = line.text
            if not text:
                continue
            rect = line.words[0].bounding_rect if line.words else None
            y0 = float(rect.y) if rect else 0.0
            x0 = float(rect.x) if rect else 0.0
            h = float(rect.height) if rect else 10.0
            items.append(
                {
                    "text": text,
                    "score": 1.0,
                    "x0": x0,
                    "x1": x0 + 1,
                    "y0": y0,
                    "y1": y0 + max(1.0, h),
                }
            )
        return assemble_lines(items, 0.0)

    async def _recognize_async(self, engine, image_rgb: np.ndarray):
        height, width = image_rgb.shape[:2]
        bgra = np.dstack([image_rgb[:, :, 2], image_rgb[:, :, 1], image_rgb[:, :, 0],
                          np.full((height, width), 255, dtype=np.uint8)])
        stream = InMemoryRandomAccessStream()
        writer = DataWriter(stream)
        writer.write_bytes(bgra.tobytes())
        await writer.store_async()
        writer.detach_stream()
        stream.seek(0)
        decoder = await BitmapDecoder.create_async(stream)
        bitmap = await decoder.get_software_bitmap_async(BitmapPixelFormat.BGRA8)
        return await engine.recognize_async(bitmap)
