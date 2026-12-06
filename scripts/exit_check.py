"""启动真实 App（悬浮条 + 托盘 + 热键 + 流水线）再正常退出，验证退出路径不崩。

    .venv\\Scripts\\python.exe scripts\\exit_check.py

用临时配置目录，不碰用户真实配置；刷新间隔设成 60s，1.5s 内不会触发 OCR。
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

TMP = Path(tempfile.mkdtemp(prefix="tt-exit-"))
os.environ["TT_CONFIG_DIR"] = str(TMP)
os.environ["DEEPSEEK_API_KEY"] = "demo-key-for-exit-check"
(TMP / "config.json").write_text(
    json.dumps(
        {
            "capture": {"mode": "region", "region": [40, 40, 640, 480], "interval_ms": 60000},
            "ui": {"pos": [80, 80], "size": [520, 320]},
            "onboarding_done": True,
        },
        ensure_ascii=False,
    ),
    encoding="utf-8",
)

from PySide6.QtCore import QEventLoop, QTimer  # noqa: E402

from app.main import App  # noqa: E402


def wait(ms: int) -> None:
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def main() -> int:
    app = App([])
    wait(900)
    shown = app.overlay.isVisible()
    state = app.pipeline._state
    hotkey_errors = list(app.hotkeys.last_errors)
    settings_open = app.settings_dialog is not None
    QTimer.singleShot(100, app.quit)
    code = app.run()
    print(
        f"overlay_visible={shown} state={state} settings_open={settings_open} "
        f"hotkey_errors={hotkey_errors} quit_code={code}"
    )
    ok = shown and code == 0 and not settings_open and state in ("monitoring", "working")
    print("EXIT_CHECK", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
