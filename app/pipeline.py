"""采集 → OCR → 行级差分 → 翻译 → UI 信号的流水线。"""

from __future__ import annotations

import queue
import threading
import time

from PySide6.QtCore import QObject, QTimer, Signal

from .capture import CaptureError, RegionCapturer, is_black, signature, signature_diff
from .config import get, get_api_key
from .ocr import create_engine
from .textdiff import SegmentBuffer, normalize_ocr_lines, plan_update
from .translate import ApiSettings, AuthError, Cancelled, TranslateError, Translator
from .winutil import window_region

STATE_IDLE = "idle"
STATE_MONITORING = "monitoring"
STATE_WORKING = "working"
STATE_PAUSED = "paused"
STATE_ERROR = "error"
STATE_NOKEY = "nokey"


class _Token:
    __slots__ = ("cancelled",)

    def __init__(self) -> None:
        self.cancelled = False


def _threads_value(raw) -> int:
    """0 是合法值（交给 onnxruntime 自己决定），不能被 `or` 吞掉。"""
    return 2 if raw is None else max(0, int(raw))


class Pipeline(QObject):
    state_changed = Signal(str, str)
    rows_updated = Signal(list)
    notice = Signal(str)
    input_result = Signal(str, str)
    stats_changed = Signal(dict)

    def __init__(self, cfg: dict, parent=None) -> None:
        super().__init__(parent)
        self.cfg = cfg
        self.buffer = SegmentBuffer()
        self.stats = {
            "frames": 0,
            "ocr_calls": 0,
            "translate_calls": 0,
            "cache_hits": 0,
            "skipped": 0,
            "ocr_ms": 0,
            "translate_ms": 0,
        }
        self._lock = threading.Lock()
        self._inbox: queue.Queue = queue.Queue(maxsize=1)
        self._worker: threading.Thread | None = None
        self._stop_flag = threading.Event()
        self._token: _Token | None = None
        self._engine = None
        self._capturer: RegionCapturer | None = None
        self._last_lines: list[str] = []
        self._last_sig = None
        self._paused = True
        self._auth_failed = False
        self._black_hits = 0
        self._empty_hits = 0
        self._state = STATE_IDLE

        self._translator = Translator(self._api_settings(cfg))
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self.apply_config(cfg)

    # ------------------------------------------------------------------ #
    def _api_settings(self, cfg: dict) -> ApiSettings:
        settings = ApiSettings.from_config(cfg)
        settings.api_key = get_api_key(cfg)
        return settings

    def apply_config(self, cfg: dict) -> None:
        self.cfg = cfg
        self._translator.update_settings(self._api_settings(cfg))
        self._threshold = float(get(cfg, "capture.diff_threshold", 0.004) or 0.004)
        self._interval = max(500, int(get(cfg, "capture.interval_ms", 2000) or 2000))
        self._timer.setInterval(self._interval)

        mode = str(get(cfg, "capture.mode", "region") or "region")
        title = str(get(cfg, "capture.window_title", "") or "").strip()
        capturer = None
        if mode == "window" and title:
            capturer = RegionCapturer(provider=lambda t=title: window_region(t))
        else:
            region = get(cfg, "capture.region")
            if region:
                try:
                    capturer = RegionCapturer(region)
                except CaptureError:
                    capturer = None
        self._capturer = capturer

        engine_cfg = (
            str(get(cfg, "ocr.engine", "auto")),
            float(get(cfg, "ocr.scale", 2.0) or 2.0),
            float(get(cfg, "ocr.min_score", 0.5) or 0.5),
            _threads_value(get(cfg, "ocr.threads", 2)),
        )
        if engine_cfg != getattr(self, "_engine_cfg", None):
            self._engine_cfg = engine_cfg
            self._engine = None  # 下次识别时重建

        if self._auth_failed and self._translator.has_key():
            self._auth_failed = False
            self.notice.emit("")

    def reload_api(self) -> None:
        self._translator.update_settings(self._api_settings(self.cfg))
        self._auth_failed = False

    # ------------------------------------------------------------------ #
    @property
    def state(self) -> str:
        return self._state

    def _set_state(self, state: str, message: str = "") -> None:
        self._state = state
        self.state_changed.emit(state, message)

    def start(self) -> None:
        if self._worker and self._worker.is_alive():
            return
        self._stop_flag.clear()
        self._worker = threading.Thread(target=self._worker_loop, name="tt-pipeline", daemon=True)
        self._worker.start()
        self._paused = False
        self._timer.start()
        self._set_state(STATE_MONITORING, "监听中")

    def stop(self) -> None:
        self._timer.stop()
        self._stop_flag.set()
        try:
            self._inbox.put_nowait(None)
        except queue.Full:
            pass
        if self._worker and self._worker.is_alive():
            self._worker.join(timeout=2.0)
        self._worker = None
        self._set_state(STATE_IDLE, "已停止")

    def set_paused(self, paused: bool) -> None:
        self._paused = paused
        if paused:
            self._timer.stop()
            self._set_state(STATE_PAUSED, "已暂停")
        elif self._capturer is not None:
            self._timer.start()
            self._set_state(STATE_MONITORING, "监听中")

    def toggle_pause(self) -> bool:
        self.set_paused(not self._paused)
        return self._paused

    @property
    def paused(self) -> bool:
        return self._paused

    def reset_view(self) -> None:
        with self._lock:
            self.buffer.reset()
            self._last_lines = []
        self._last_sig = None
        self._empty_hits = 0
        self.rows_updated.emit([])

    # ------------------------------------------------------------------ #
    def _tick(self) -> None:
        if self._paused or self._capturer is None:
            return
        if not self._translator.has_key():
            self._timer.stop()
            self._set_state(STATE_NOKEY, "未配置 API Key")
            return
        try:
            frame = self._capturer.grab()
        except CaptureError as exc:
            self.notice.emit(f"⚠ 抓屏失败：{exc}")
            return
        self.stats["frames"] += 1

        if is_black(frame):
            self._black_hits += 1
            if self._black_hits in (3, 20):
                self.notice.emit(
                    "⚠ 捕获区域全黑：该窗口可能有硬件加速保护，试试「捕获自检」或改用其它区域"
                )
            return
        self._black_hits = 0

        sig = signature(frame)
        if self._last_sig is not None and signature_diff(sig, self._last_sig) < self._threshold:
            self.stats["skipped"] += 1
            return
        self._last_sig = sig
        self._push_frame(frame)

    def _push_frame(self, frame) -> None:
        if self._token is not None:
            self._token.cancelled = True
        token = _Token()
        self._token = token
        try:
            self._inbox.put_nowait((frame, token))
        except queue.Full:
            try:
                self._inbox.get_nowait()
            except queue.Empty:
                pass
            try:
                self._inbox.put_nowait((frame, token))
            except queue.Full:
                pass

    # ------------------------------------------------------------------ #
    def _worker_loop(self) -> None:
        while not self._stop_flag.is_set():
            try:
                item = self._inbox.get(timeout=0.4)
            except queue.Empty:
                continue
            if item is None:
                break
            frame, token = item
            if token.cancelled:
                continue
            try:
                self._process(frame, token)
            except Cancelled:
                self._set_state(STATE_MONITORING, "监听中")
            except AuthError as exc:
                self._auth_failed = True
                self.notice.emit(f"⚠ {exc} — 请点「设置」填写 API Key")
                self._set_state(STATE_ERROR, "鉴权失败")
            except TranslateError as exc:
                self.notice.emit(f"⚠ 翻译失败：{exc}")
                self._set_state(STATE_MONITORING, "监听中")
            except Exception as exc:  # noqa: BLE001
                self.notice.emit(f"⚠ 处理出错：{exc}")
                self._set_state(STATE_ERROR, str(exc))

    def _ensure_engine(self):
        if self._engine is None:
            kind, scale, min_score, threads = self._engine_cfg
            self._emit_state(STATE_WORKING, "加载 OCR…")
            self._engine, note = create_engine(kind, scale, min_score, threads)
            self._engine_note = note
        return self._engine

    def _emit_state(self, state: str, message: str = "") -> None:
        self._set_state(state, message)

    def _emit_rows(self) -> None:
        with self._lock:
            snapshot = self.buffer.snapshot()
        self.rows_updated.emit(snapshot)

    def _process(self, frame, token: _Token) -> None:
        self._set_state(STATE_WORKING, "识别中…")
        engine = self._ensure_engine()
        t0 = time.perf_counter()
        result = engine.recognize(frame)
        self.stats["ocr_calls"] += 1
        self.stats["ocr_ms"] = int((time.perf_counter() - t0) * 1000)

        lines = normalize_ocr_lines(result.lines)
        if token.cancelled:
            raise Cancelled()

        if not lines:
            self._empty_hits += 1
            if self._empty_hits == 3:
                self.notice.emit("⚠ 没识别到文字：区域可能选偏了，点「选择区域」重选")
            self._set_state(STATE_MONITORING, "监听中")
            self._emit_stats()
            return
        self._empty_hits = 0

        plan = plan_update(self._last_lines, lines)
        if plan.mode == "none":
            self._set_state(STATE_MONITORING, "监听中")
            self._emit_stats()
            return

        with self._lock:
            if plan.mode == "reset":
                self.buffer.reset()
                start = 0
            else:
                start = plan.start
                if plan.mode == "tail":
                    start = self.buffer.truncate_at(plan.start)
            new_lines = lines[start:]
            if not new_lines:
                self._last_lines = lines
                self._set_state(STATE_MONITORING, "监听中")
                return
            idx = self.buffer.add(start, new_lines)
            self._last_lines = lines
        self._emit_rows()

        text = "\n".join(new_lines)
        self._set_state(STATE_WORKING, "翻译中…")
        t1 = time.perf_counter()
        last_emit = [0.0]

        def on_delta(delta: str) -> None:
            with self._lock:
                self.buffer.append_dst(idx, delta)
            now = time.perf_counter()
            if now - last_emit[0] > 0.08:
                last_emit[0] = now
                self._emit_rows()

        translated = self._translator.translate(
            text, "en2zh", on_delta=on_delta, should_cancel=lambda: token.cancelled
        )
        self.stats["translate_calls"] += 1
        self.stats["translate_ms"] = int((time.perf_counter() - t1) * 1000)
        self.stats["cache_hits"] = self._translator.cache_hits
        with self._lock:
            self.buffer.set_dst(idx, translated)
        self._emit_rows()
        self._set_state(STATE_MONITORING, "监听中")
        self._emit_stats()

    def _emit_stats(self) -> None:
        payload = dict(self.stats)
        payload["requests"] = self._translator.request_count
        payload["rows"] = len(self.buffer)
        payload["engine"] = getattr(self, "_engine_note", "")
        self.stats_changed.emit(payload)

    # ------------------------------------------------------------------ #
    def submit_input(self, text: str) -> None:
        text = (text or "").strip()
        if not text:
            return
        if not self._translator.has_key():
            self.input_result.emit("", "尚未配置 API Key")
            return

        def run() -> None:
            try:
                out = self._translator.translate(text, "zh2en")
                self.input_result.emit(out, "")
            except Exception as exc:  # noqa: BLE001
                self.input_result.emit("", str(exc))

        threading.Thread(target=run, name="tt-input", daemon=True).start()

    def capture_preview(self):
        if self._capturer is None:
            raise CaptureError("尚未选择区域")
        return self._capturer.grab()

    def ocr_preview(self, frame) -> list[str]:
        engine = self._ensure_engine()
        return normalize_ocr_lines(engine.recognize(frame).lines)

    def ping_api(self) -> tuple[bool, str]:
        try:
            cost = self._translator.ping()
            return True, f"连接正常（{cost * 1000:.0f} ms）"
        except AuthError as exc:
            return False, str(exc)
        except Exception as exc:  # noqa: BLE001
            return False, str(exc)
