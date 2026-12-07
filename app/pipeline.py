"""Bounded capture, OCR and translation; only committed translations advance the cursor."""

from __future__ import annotations

import queue
import threading
import time
from contextlib import suppress

from PySide6.QtCore import QObject, QTimer, Signal

from .capture import CaptureError, RegionCapturer, signature, signature_diff
from .config import get, get_api_key
from .ocr import create_engine
from .paragraphs import indexed_units, marker_payload, pair_translation, plain_translation
from .reading_order import viewport_order
from .textdiff import SegmentBuffer, known_line_indices, normalize_ocr_lines, plan_update
from .translate import ApiSettings, AuthError, Cancelled, PermanentError, TranslateError, Translator
from .winutil import window_region

STATE_IDLE = "idle"
STATE_MONITORING = "monitoring"
STATE_WORKING = "working"
STATE_PAUSED = "paused"
STATE_ERROR = "error"
STATE_NOKEY = "nokey"
SCROLLBACK_ROWS = 48


def _threads_value(raw) -> int:
    return 2 if raw is None else max(0, int(raw))


class Pipeline(QObject):
    state_changed = Signal(str, str)
    rows_updated = Signal(list)
    notice = Signal(str)
    input_result = Signal(str, str)
    stats_changed = Signal(dict)

    def __init__(self, cfg: dict, parent=None) -> None:
        super().__init__(parent)
        self.buffer = SegmentBuffer()
        # Viewport diff offsets are local to the current screen. Past screens
        # belong to scrollback, not to the buffer used for incremental diffs.
        self._scrollback: list[dict] = []
        self.stats = dict.fromkeys(("frames", "ocr_calls", "translate_calls", "cache_hits",
                                    "skipped", "ocr_ms", "translate_ms", "capture_ms",
                                    "replaced"), 0)
        self._lock = threading.RLock()
        self._inbox = queue.Queue(maxsize=1)
        self._capture_requested = threading.Event()
        self._stop_flag = threading.Event()
        self._workers = []
        self._generation = 0
        self._last_lines = []
        self._last_sig = None
        self._paused = True
        self._state = STATE_IDLE
        self._capture_spec = None
        self._engine_cfg = None
        self._engine = None
        self._loaded_engine_spec = None
        self._ocr_lock = threading.Lock()
        self._engine_note = ""
        self._retry_at = 0.0
        self._auth_failed = False
        self._input_active = False
        self._translator = Translator(self._api_settings(cfg))
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._capture_requested.set)
        self.apply_config(cfg)

    @staticmethod
    def _api_settings(cfg):
        settings = ApiSettings.from_config(cfg)
        settings.api_key = get_api_key(cfg)
        return settings

    @property
    def has_source(self):
        return self._capture_spec is not None

    @property
    def paused(self):
        return self._paused

    @property
    def state(self):
        return self._state

    def _set_state(self, state, message=""):
        self._state = state
        self.state_changed.emit(state, message)

    def _invalidate(self):
        self._generation += 1
        self._last_sig = None
        self._retry_at = 0.0
        self._offer(None)

    def apply_config(self, cfg):
        title = str(get(cfg, "capture.window_title", "") or "").strip()
        region = get(cfg, "capture.region")
        if get(cfg, "capture.mode") == "window":
            source = ("window", title) if title else None
        else:
            source = ("region", tuple(region)) if region else None
        engine_spec = (str(get(cfg, "ocr.engine", "auto")),
                       float(get(cfg, "ocr.scale", 2.0)),
                       float(get(cfg, "ocr.min_score", 0.5)),
                       _threads_value(get(cfg, "ocr.threads", 2)))
        api = self._api_settings(cfg)
        with self._lock:
            changed = (source != self._capture_spec or engine_spec != self._engine_cfg
                       or api != self._translator.settings)
            self.cfg = cfg
            self._capture_spec, self._engine_cfg = source, engine_spec
            self._threshold = float(get(cfg, "capture.diff_threshold", 0.004))
            self._translator.update_settings(api)
            if changed:
                self._auth_failed = False
                self.reset_view()
                if not self._paused:
                    self._capture_requested.set()
        self._timer.setInterval(max(500, int(get(cfg, "capture.interval_ms", 2000))))

    def reload_api(self):
        self.apply_config(self.cfg)

    def start(self):
        if self._stop_flag.is_set() or not self.has_source:
            return
        if not self._translator.has_key():
            self._set_state(STATE_NOKEY, "请配置翻译服务")
            return
        if self._auth_failed:
            self.notice.emit("请在设置中检查 API Key，或修改服务地址、模型后重试。")
            return
        if not self._workers:
            for name, target in (("capture", self._capture_loop), ("translation", self._work_loop)):
                worker = threading.Thread(target=target, name=f"tt-{name}", daemon=True)
                self._workers.append(worker)
                worker.start()
        if not self._paused:
            return
        self._paused = False
        self._timer.start()
        self._set_state(STATE_MONITORING, "等待屏幕变化")
        self._capture_requested.set()

    def stop(self):
        with self._lock:
            if self._stop_flag.is_set():
                return
            self._stop_flag.set()
            self._paused = True
            self._invalidate()
            self._set_state(STATE_IDLE, "已停止")
        self._timer.stop()
        self._capture_requested.set()
        # The HTTP worker may still be waiting on a read timeout; stale callbacks
        # are gated by the generation and must never touch destroyed Qt objects.
        for worker in self._workers:
            worker.join(timeout=0.15)

    def set_paused(self, paused):
        if paused:
            self._timer.stop()
            with self._lock:
                self._paused = True
                self._invalidate()
                self.rows_updated.emit(self._display_snapshot())
                self._set_state(STATE_PAUSED, "捕获已暂停")
        else:
            self.start()

    def toggle_pause(self):
        self.set_paused(not self._paused)
        return self._paused

    def reset_view(self):
        with self._lock:
            self._invalidate()
            self.buffer.reset()
            self._scrollback.clear()
            self._last_lines = []
            self.rows_updated.emit([])

    def _display_snapshot(self):
        return [dict(row) for row in self._scrollback] + self.buffer.snapshot()

    def _remember_previous_view(self, replacement: SegmentBuffer) -> None:
        # OCR can revisit a previous viewport as the terminal scrolls. Keep
        # the newest copy of exact repeated batches; don't guess partial matches.
        already_visible = {row["src"] for row in replacement.rows}
        history = []
        for row in reversed(self._scrollback + self.buffer.rows):
            if row["src"] not in already_visible and row.get("dst"):
                history.append(row)
                already_visible.add(row["src"])
                if len(history) == SCROLLBACK_ROWS:
                    break
        self._scrollback = list(reversed(history))

    def _valid(self, generation):
        return generation == self._generation and not self._paused and not self._stop_flag.is_set()

    def _offer(self, item):
        with suppress(queue.Empty):
            self._inbox.get_nowait()
        self._inbox.put_nowait(item)

    @staticmethod
    def _make_capturer(spec):
        if spec is None:
            raise CaptureError("尚未选择捕获来源")
        mode, value = spec
        if mode == "window":
            return RegionCapturer(provider=lambda: window_region(value))
        return RegionCapturer(value)

    def _capture_loop(self):
        cap = None
        bound_spec = None
        message = ""
        blank = 0
        try:
            while not self._stop_flag.is_set():
                frame = None
                self._capture_requested.wait()
                self._capture_requested.clear()
                with self._lock:
                    generation, spec = self._generation, self._capture_spec
                    if not self._valid(generation) or self._auth_failed or not spec:
                        continue
                    if time.monotonic() < self._retry_at:
                        continue
                try:
                    if bound_spec != spec:
                        if cap is not None:
                            cap.close()
                        cap = self._make_capturer(spec)
                        bound_spec, blank, message = spec, 0, ""
                    t = time.perf_counter()
                    frame = cap.grab()
                    sig = signature(frame)
                    ms = round((time.perf_counter() - t) * 1000)
                except Exception as exc:
                    info = f"抓屏失败：{exc}"
                    with self._lock:
                        if self._valid(generation) and message != info:
                            self.notice.emit(info)
                    message = info
                    continue
                with self._lock:
                    if not self._valid(generation):
                        continue
                    self.stats["frames"] += 1
                    self.stats["capture_ms"] = ms
                    if float(sig.std()) < 0.6:
                        blank += 1
                        self.stats["skipped"] += 1
                        if blank == 3:
                            message = "捕获区没有可识别的画面。请检查区域或窗口是否被遮挡。"
                            self.notice.emit(message)
                        continue
                    if message:
                        self.notice.emit("")
                        message = ""
                    blank = 0
                    distance = signature_diff(sig, self._last_sig)
                    local_change = (float(abs(sig - self._last_sig).max()) / 255
                                    if self._last_sig is not None else 1)
                    if distance <= self._threshold and local_change <= max(0.04, self._threshold * 10):
                        self.stats["skipped"] += 1
                        continue
                    self._last_sig = sig
                    self.stats["replaced"] += int(self._inbox.full())
                    self._offer((generation, frame, self._engine_cfg))
        finally:
            if cap is not None:
                cap.close()

    def _work_loop(self):
        while not self._stop_flag.is_set():
            item = self._inbox.get()
            if item is None:
                continue
            generation, frame, engine_spec = item
            try:
                with self._lock:
                    if not self._valid(generation) or self._auth_failed:
                        continue
                    if time.monotonic() < self._retry_at:
                        self._last_sig = None
                        continue
                    self._set_state(STATE_WORKING, "正在识别")
                self._process(generation, frame, engine_spec)
            except Cancelled:
                continue
            except Exception as exc:
                with self._lock:
                    if not self._valid(generation):
                        continue
                    self._auth_failed = isinstance(exc, (AuthError, PermanentError))
                    self._last_sig = None  # unchanged failed frame may be retried
                    self._retry_at = time.monotonic() + 3
                    self.rows_updated.emit(self._display_snapshot())
                    self.notice.emit(str(exc))
                    self._set_state(STATE_ERROR, "请检查服务设置" if self._auth_failed else "稍后自动重试")
            finally:
                frame = item = None

    def _recognize(self, frame, engine_spec):
        with self._ocr_lock:
            if self._engine is None or self._loaded_engine_spec != engine_spec:
                # Drop the old model first so replacing settings never holds two model sets.
                self._engine = None
                self._engine, self._engine_note = create_engine(*engine_spec)
                self._loaded_engine_spec = engine_spec
            result = self._engine.recognize(frame)
            return normalize_ocr_lines(result.lines, result.break_before)

    def _process(self, generation, frame, engine_spec):
        t = time.perf_counter()
        lines = self._recognize(frame, engine_spec)
        with self._lock:
            if not self._valid(generation):
                return
            self.stats["ocr_calls"] += 1
            self.stats["ocr_ms"] = round((time.perf_counter() - t) * 1000)
            plan = plan_update(self._last_lines, lines)
            if plan.mode == "none":
                self._idle()
                return
            committed = self._display_snapshot()
            changed = lines[plan.start:]
            known = known_line_indices(changed, committed, allow_clipped=True)
            if len(known) == len(changed):
                # Scrolling back must not replace the active cursor or produce
                # another card. Keep the most recently translated view intact.
                self.notice.emit("")
                self._idle()
                return
            staged = SegmentBuffer(self.buffer.max_rows)
            staged.rows = self.buffer.snapshot()
            start = plan.start
            mode = plan.mode
            if mode == "tail" and known:
                # A scrolling frame with only one or two changed lines can
                # look like a tail revision. Don't erase the readable batch
                # or resend its unchanged prefix in this mixed case.
                mode = "reset"
            if mode == "reset":
                staged.reset()
            elif mode == "tail":
                start = staged.truncate_at(plan.start)
            pending_lines = lines[start:]
            line_count = len(pending_lines)
            positions = viewport_order(lines, committed)
            offsets = range(start, len(lines))
            if known:
                fresh = [i for i in range(len(pending_lines)) if i not in known]
                pending_lines = [
                    ("\n" if j and i != fresh[j-1] + 1 else "") + pending_lines[i]
                    for j, i in enumerate(fresh)
                ]
                offsets = [start + index for index in fresh]
                start += fresh[0]
                line_count = fresh[-1] - fresh[0] + 1
            grouped = indexed_units(pending_lines) if get(self.cfg, "ui.paragraph_cards", True) else []
            units = [text for text, _ in grouped]
            tagged_text = marker_payload(units) if len(units) > 1 else ""
            tagged = bool(tagged_text)
            request_text = tagged_text or "\n".join(pending_lines)
            idx = staged.add(start, pending_lines, count=line_count)
            order = tuple(positions[i] for i in offsets)
            staged.rows[idx].update(ocr_lines=tuple(pending_lines), line_order=order,
                                    reading_order=order[0])
            backfill = any(row.get("line_order", order)[-1] > order[0] for row in committed)
            if not committed:
                self.rows_updated.emit([dict(staged.rows[idx], pending=True)])
            self._set_state(STATE_WORKING, "正在翻译")
        last_emit = 0.0
        streamed = ""

        def delta(text):
            nonlocal last_emit, streamed
            with self._lock:
                if not self._valid(generation):
                    return
                if tagged:
                    streamed += text
                else:
                    staged.append_dst(idx, text)
                now = time.monotonic()
                if now - last_emit >= 0.08:
                    if tagged:
                        staged.set_dst(idx, plain_translation(streamed, streaming=True))
                    last_emit = now
                    pending = staged.rows[idx]
                    # Replacement text can overlap an already readable card.
                    # Keep that card intact until the new version is complete.
                    # On an append/reset, start showing new text only once it arrives.
                    if pending["dst"].strip() and not backfill and (not committed or mode != "tail"):
                        self.rows_updated.emit(committed + [dict(pending, pending=True)])

        t = time.perf_counter()
        out = self._translator.translate(request_text, "en2zh_cards" if tagged else "en2zh",
                                         on_delta=delta, should_cancel=lambda: not self._valid(generation))
        cards = pair_translation(units, out) if tagged else ()
        if tagged:
            out = "\n\n".join(dst for _, dst in cards) if cards else plain_translation(out)
        if not out.strip():
            raise TranslateError("服务返回空译文")
        with self._lock:
            if not self._valid(generation):
                return
            staged.set_dst(idx, out, cards=cards)
            if cards:
                staged.rows[idx]["card_order"] = tuple(order[i] for _, i in grouped)
            if mode == "reset":
                self._remember_previous_view(staged)
            self.buffer = staged
            self._last_lines = lines
            self.stats["translate_calls"] += 1
            self.stats["translate_ms"] = round((time.perf_counter() - t) * 1000)
            self.notice.emit("")
            self.rows_updated.emit(self._display_snapshot())
            self._idle()

    def _idle(self):
        self._set_state(STATE_MONITORING, "等待屏幕变化")
        self.stats["cache_hits"] = self._translator.cache_hits
        self.stats_changed.emit({**self.stats, "requests": self._translator.request_count,
                                 "rows": len(self.buffer), "engine": self._engine_note})

    def submit_input(self, text):
        text = (text or "").strip()
        if not text:
            return
        if not self._translator.has_key():
            self.input_result.emit("", "尚未配置 API Key")
            return
        with self._lock:
            if self._input_active or self._stop_flag.is_set():
                return
            self._input_active = True

        def run():
            output, error = "", ""
            try:
                output = self._translator.translate(text, "zh2en",
                                                   should_cancel=self._stop_flag.is_set)
                if not output.strip():
                    error = "服务返回空译文"
            except Exception as exc:
                error = str(exc)
            with self._lock:
                self._input_active = False
                if not self._stop_flag.is_set():
                    self.input_result.emit(output, error)

        threading.Thread(target=run, name="tt-compose", daemon=True).start()

    def capture_preview(self):
        cap = self._make_capturer(self._capture_spec)
        try:
            return cap.grab()
        finally:
            cap.close()

    def ocr_preview(self, frame):
        spec = self._engine_cfg
        if spec[0].lower() in ("windows", "win"):
            # Keep the optional WinRT engine on the thread that creates it.
            engine, _ = create_engine(*spec)
            return normalize_ocr_lines(engine.recognize(frame).lines)
        return self._recognize(frame, spec)

    def ping_api(self):
        try:
            cost = self._translator.ping()
            return True, f"连接正常（{cost * 1000:.0f} ms）"
        except Exception as exc:
            return False, str(exc)
