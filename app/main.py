"""程序入口：组装悬浮条、托盘、热键、流水线。"""

from __future__ import annotations

import gc
import sys
import time
import traceback

from PySide6.QtCore import QCoreApplication, QEvent, QTimer, Qt
from PySide6.QtWidgets import QApplication, QMessageBox

from . import __version__
from .config import config_dir, get, get_api_key, load, save_partial, set_
from .hotkeys import HotkeyManager
from .pipeline import Pipeline
from .ui.overlay import Overlay
from .ui.preview import CapturePreviewDialog
from .ui.region_picker import RegionPicker
from .ui.settings import SettingsDialog
from .ui.tray import Tray, app_icon
from .ui.theme import theme_name


# 默认热键被其它程序占用时的备用组合（同一动作的第二选择）
HOTKEY_FALLBACK = {
    "region": "Ctrl+Alt+Shift+R",
    "pause": "Ctrl+Alt+Shift+P",
    "focus": "Ctrl+Alt+Shift+T",
    "toggle": "Ctrl+Alt+Shift+H",
}


def _write_error_log(exc_info=None) -> None:
    """把崩溃栈写到配置目录，pythonw 启动时也能事后排查。"""
    try:
        path = config_dir() / "error.log"
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(f"\n===== {time.strftime('%Y-%m-%d %H:%M:%S')} =====\n")
            handle.write("".join(traceback.format_exception(*(exc_info or sys.exc_info()))))
    except Exception:  # noqa: BLE001
        pass


def _install_excepthook() -> None:
    def hook(exc_type, exc, tb):
        _write_error_log((exc_type, exc, tb))
        sys.__excepthook__(exc_type, exc, tb)

    sys.excepthook = hook


class App:
    def __init__(self, argv=None) -> None:
        # DPI：Qt6 默认把进程设成 PER_MONITOR_AWARE_V2，这里不要再抢先设置，
        # 否则 Qt 会打印 "SetProcessDpiAwarenessContext() failed"。
        self.qt = QApplication(argv or sys.argv)
        self.qt.setQuitOnLastWindowClosed(False)
        self.qt.setApplicationName("Timely Translation")

        self.cfg = load()
        self.pipeline = Pipeline(self.cfg)
        self.overlay = Overlay(self.pipeline, self.cfg)
        self.picker = RegionPicker()
        self.tray = Tray(self.overlay, self.pipeline)
        self.hotkeys = HotkeyManager()
        self.settings_dialog: SettingsDialog | None = None
        self.preview_dialog: CapturePreviewDialog | None = None
        self._apply_theme()

        self._wire()
        self.overlay.show()
        if self.tray.isSystemTrayAvailable():
            self.tray.show()

        if sys.platform == "win32":
            self._install_hotkeys()
        QTimer.singleShot(300, self._bootstrap)

    # ------------------------------------------------------------------ #
    def _wire(self) -> None:
        self.overlay.settings_requested.connect(self.open_settings)
        self.overlay.region_requested.connect(self.start_region_pick)
        self.overlay.quit_requested.connect(self.quit)
        self.overlay.preview_requested.connect(self.open_preview)
        self.picker.region_selected.connect(self.on_region_selected)
        self.picker.selection_cancelled.connect(self._cancel_region_pick)
        self.pipeline.state_changed.connect(self._on_state)

    def _bootstrap(self) -> None:
        has_region = self.pipeline.has_source
        has_key = bool(get_api_key(self.cfg))
        if not has_region:
            return  # first launch stays in the workspace rather than taking over the screen
        elif not has_key:
            return
        else:
            self.pipeline.start()

    def _on_state(self, state: str, message: str) -> None:
        self.tray.sync_pause_text(self.pipeline.paused)

    # ------------------------------------------------------------------ #
    def open_settings(self) -> None:
        if self.settings_dialog is not None:
            self.settings_dialog.raise_()
            self.settings_dialog.activateWindow()
            return
        dialog = SettingsDialog(self.cfg, None)
        dialog.config_changed.connect(self.on_config_changed)
        dialog.region_requested.connect(self._pick_from_settings)
        dialog.preview_requested.connect(self.open_preview)
        self.settings_dialog = dialog
        dialog.finished.connect(self._settings_closed)
        dialog.exec()

    def _settings_closed(self, _result: int) -> None:
        self.settings_dialog = None

    def _pick_from_settings(self) -> None:
        if self.settings_dialog is not None:
            self.settings_dialog.hide()
        self.start_region_pick()

    def start_region_pick(self) -> None:
        self._resume_after_pick = not self.pipeline.paused
        self.pipeline.set_paused(True)
        self.overlay.capture_outline.suspend_for_picker(True)
        self.overlay.hide()
        QTimer.singleShot(120, self.picker.start)

    def _cancel_region_pick(self) -> None:
        self.overlay.capture_outline.suspend_for_picker(False)
        self.overlay.show()
        if self.settings_dialog is not None:
            self.settings_dialog.show()
        if getattr(self, "_resume_after_pick", False):
            self.pipeline.start()

    def on_region_selected(self, region: list) -> None:
        set_(self.cfg, "capture.region", list(region))
        set_(self.cfg, "capture.mode", "region")  # 手动框选即以区域为准
        set_(self.cfg, "onboarding_done", True)
        try:
            # 只写回本次改动的键，避免把内存里的旧 api 配置覆盖到磁盘
            save_partial(self.cfg, "capture.region", "capture.mode", "onboarding_done")
        except Exception:  # noqa: BLE001
            pass
        self.pipeline.apply_config(self.cfg)
        self.pipeline.reset_view()
        self.overlay.apply_config(self.cfg)
        self.overlay.capture_outline.suspend_for_picker(False)
        self.overlay.show()
        if self.settings_dialog is not None:
            self.settings_dialog.set_region(list(region))
            self.settings_dialog.show()
        self._restart_if_ready(start_paused=True)

    def on_config_changed(self, cfg: dict) -> None:
        was_unconfigured = not (self.pipeline.has_source and get_api_key(self.cfg))
        hotkeys_changed = cfg.get("hotkeys") != self.cfg.get("hotkeys")
        self.cfg = cfg
        self.pipeline.apply_config(cfg)
        if hotkeys_changed and sys.platform == "win32":
            self.hotkeys.unregister_all()
            self.hotkeys.last_errors.clear()
            self._install_hotkeys()
        self.overlay.apply_config(cfg)
        self._apply_theme()
        try:
            self.overlay.set_click_through(bool(get(cfg, "ui.click_through", False)))
        except Exception:  # noqa: BLE001
            pass
        self._restart_if_ready(start_paused=was_unconfigured)

    def _restart_if_ready(self, *, start_paused: bool = False) -> None:
        if not self.pipeline.has_source:
            return
        if not bool(get_api_key(self.cfg)):
            self.overlay.banner.setVisible(True)
            return
        self.overlay.banner.setVisible(False)
        if start_paused or not self.pipeline.paused:
            self.pipeline.start()

    def _apply_theme(self) -> None:
        name = theme_name(get(self.cfg, "ui.theme"))
        self.qt.setWindowIcon(app_icon(name))
        self.tray.set_theme(name)
        self.picker.theme = name
        if self.preview_dialog is not None:
            self.preview_dialog.set_theme(name)

    def open_preview(self) -> None:
        if self.preview_dialog is not None:
            self.preview_dialog.raise_()
            return
        dialog = CapturePreviewDialog(self.pipeline, None)
        dialog.set_theme(theme_name(get(self.cfg, "ui.theme")))
        self.preview_dialog = dialog
        dialog.finished.connect(self._preview_closed)
        dialog.show()

    def _preview_closed(self, _result: int) -> None:
        self.preview_dialog = None

    # ------------------------------------------------------------------ #
    def _install_hotkeys(self) -> None:
        hk = self.hotkeys
        wanted = [
            ("region", "region", "Ctrl+Alt+R", self.start_region_pick),
            ("pause", "pause", "Ctrl+Alt+P", self._hotkey_pause),
            ("focus", "focus_input", "Ctrl+Alt+T", self._hotkey_focus),
            ("toggle", "toggle", "Ctrl+Alt+H", self._hotkey_toggle),
        ]
        problems: list[str] = []
        for name, cfg_key, default, callback in wanted:
            spec = str(get(self.cfg, f"hotkeys.{cfg_key}", default) or default)
            if hk.register(name, spec, callback):
                continue
            fallback = HOTKEY_FALLBACK.get(cfg_key)
            # 只有仍在使用默认热键时才自动换备用，用户自己改过的不擅自替换
            if spec == default and fallback and hk.register(name, fallback, callback):
                problems.append(f"{spec} 被占用，已改用 {fallback}")
                continue
            problems.append(f"{spec} 注册失败（{hk.last_errors[-1] if hk.last_errors else '未知原因'}）")
        if problems:
            text = "热键：" + "；".join(problems)
            print(f"[hotkey] {text}", file=sys.stderr)
            try:
                self.pipeline.notice.emit("⌨ " + text)
            except Exception:  # noqa: BLE001
                pass

    def _hotkey_pause(self) -> None:
        paused = self.pipeline.toggle_pause()
        self.tray.sync_pause_text(paused)
        self.overlay.btn_pause.setText("继续" if paused else "暂停")

    def _hotkey_focus(self) -> None:
        self.overlay.focus_input()

    def _hotkey_toggle(self) -> None:
        self.tray._toggle_window()

    # ------------------------------------------------------------------ #
    def shutdown(self) -> None:
        """显式销毁 Qt 对象：否则解释器退出时才析构，偶发 0xC0000005/快速失败。"""
        if getattr(self, "_shutdown_done", False):
            return
        self._shutdown_done = True
        try:
            self.pipeline.stop()
        except Exception:  # noqa: BLE001
            pass
        try:
            self.hotkeys.close()
        except Exception:  # noqa: BLE001
            pass
        try:
            self.tray.hide()
        except Exception:  # noqa: BLE001
            pass

        widgets = [self.settings_dialog, self.preview_dialog, self.picker, self.overlay]
        self.settings_dialog = None
        self.preview_dialog = None
        for widget in widgets:
            if widget is None:
                continue
            try:
                widget.close()
                widget.deleteLater()
            except Exception:  # noqa: BLE001
                pass
        try:
            self.tray.deleteLater()
            self.pipeline.deleteLater()
        except Exception:  # noqa: BLE001
            pass

        try:
            self.qt.processEvents()
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
            self.qt.processEvents()
        except Exception:  # noqa: BLE001
            pass
        gc.collect()

    def quit(self) -> None:
        self.shutdown()
        self.qt.quit()

    def run(self) -> int:
        try:
            return self.qt.exec()
        finally:
            self.shutdown()


def main(argv=None) -> int:
    _install_excepthook()
    try:
        app = App(argv)
    except Exception:  # noqa: BLE001
        _write_error_log()
        traceback.print_exc()
        return 1
    return app.run()


if __name__ == "__main__":
    raise SystemExit(main())
