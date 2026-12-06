"""打包入口：GUI 默认，`--cli` 走命令行（用于自动化自检）。

PyInstaller 的 windowed 程序没有控制台，`sys.stdout` 可能是 None，
这里兜底成 devnull，避免 CLI 子命令 print 时崩掉。
"""

from __future__ import annotations

import io
import os
import sys


def _ensure_streams() -> None:
    if sys.stdout is None:
        sys.stdout = io.StringIO()
    if sys.stderr is None:
        sys.stderr = io.StringIO()


def main(argv=None) -> int:
    _ensure_streams()
    args = list(sys.argv[1:] if argv is None else argv)

    if args and args[0] in ("-V", "--version"):
        from app import __version__

        print(f"Timely Translation {__version__}")
        return 0
    if args and args[0] == "--cli":
        from app.cli import main as cli_main

        return cli_main(args[1:])
    if args and args[0] in ("-h", "--help"):
        print(
            "Timely Translation\n"
            "  (不带参数)            启动悬浮窗\n"
            "  --cli <cmd> [opts]    命令行：capture / ocr / translate / ping / gui\n"
            "  --version             版本号\n"
        )
        return 0

    from app.main import main as gui_main

    return gui_main([])


if __name__ == "__main__":
    raise SystemExit(main())
