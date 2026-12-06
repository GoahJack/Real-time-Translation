"""对打包出的 exe 做冒烟验证（不依赖虚拟机、不依赖真实 Key）。

    .venv\\Scripts\\python.exe packaging\\verify_exe.py [--exe path\\to\\TimelyTranslation.exe]

验证项：
1. 冻结后的 OCR 能加载自带 onnx 模型并读出真实截图里的字
2. 冻结后的流式翻译能连到 OpenAI 兼容接口（本地假服务）并拿到中文
3. ping 子命令可用
4. GUI 能启动、出现「屏幕实时翻译」窗口、无 error.log

结果写到 artifacts/exe_result.json，最后打印 EXE VERIFY PASS/FAIL。
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ARTIFACTS = ROOT / "artifacts"
WORK = ARTIFACTS / "exe-test"
SHOT = ARTIFACTS / "real_screen_shot.png"

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

OCR_ANCHORS = ["设置", "电源", "对话", "新会话", "任务"]
TRANSLATE_SRC = "The module is not installed in this virtual environment."
TRANSLATE_ANCHOR = "虚拟环境"
WINDOW_TITLE = "屏幕实时翻译"


def find_exe(explicit: str = "") -> Path:
    if explicit:
        path = Path(explicit).resolve()
        if path.is_file():
            return path
        raise SystemExit(f"指定的 exe 不存在：{path}")
    candidates = [
        ROOT / "dist" / "TimelyTranslation" / "TimelyTranslation.exe",
        ROOT / "dist" / "TimelyTranslation.exe",
    ]
    for path in candidates:
        if path.is_file():
            return path
    raise SystemExit("找不到 exe，先运行 packaging\\build_exe.ps1")


def run_cli(exe: Path, args: list[str], env: dict, timeout: int = 240) -> tuple[int, str]:
    cmd = [str(exe), "--cli", *args]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            env=env,
            cwd=str(ROOT),
        )
    except subprocess.TimeoutExpired:
        return 124, "<timeout>"
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def _window_pid(hwnd: int) -> int:
    import ctypes
    from ctypes import wintypes

    pid = wintypes.DWORD()
    ctypes.windll.user32.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(pid))
    return int(pid.value)


def windows_with_title(title: str) -> list[tuple[int, int]]:
    """返回 [(hwnd, pid)]，标题精确匹配。"""
    from app.winutil import enum_visible_windows

    found: list[tuple[int, int]] = []
    for hwnd, text in enum_visible_windows():
        if text == title:
            found.append((hwnd, _window_pid(hwnd)))
    return found


def wait_for_window(
    title: str, timeout: float = 45.0, exclude_pids: set[int] | None = None
) -> tuple[float, int] | tuple[None, int]:
    """按标题精确匹配（子串会撞上带同一句话的浏览器窗口），并排除启动前就存在的实例。

    单文件 exe 的窗口属于 bootloader 解压出来的子进程，因此不能只比较自身 pid，
    只能排除「启动之前就已经在跑的窗口」。
    """
    started = time.time()
    exclude = exclude_pids or set()
    while time.time() - started < timeout:
        for hwnd, pid in windows_with_title(title):
            if pid not in exclude:
                return round(time.time() - started, 1), pid
        time.sleep(0.4)
    return None, 0


def kill_tree(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    subprocess.run(
        ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
        capture_output=True,
        text=True,
    )


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", default="")
    parser.add_argument("--keep", action="store_true", help="保留 exe-test 目录里的中间文件")
    args = parser.parse_args(argv)

    exe = find_exe(args.exe)
    # 本脚本不加载 Qt，先自己声明 DPI 感知，GetWindowRect 才会返回物理像素（与 mss 一致）
    from app.winutil import enable_dpi_awareness

    enable_dpi_awareness()
    if WORK.exists():
        shutil.rmtree(WORK)
    WORK.mkdir(parents=True, exist_ok=True)
    config_dir = WORK / "config"
    config_dir.mkdir(parents=True, exist_ok=True)

    from demo.fake_api import FakeApi

    api = FakeApi(port=0)
    api.start()
    base_url = api.base_url
    print(f"exe        : {exe}")
    print(f"fake api   : {base_url}")

    config = {
        "api": {"base_url": base_url, "model": "fake-translator", "timeout_s": 15},
        "capture": {"mode": "region", "region": [60, 60, 700, 500], "interval_ms": 60000},
        "ui": {"pos": [900, 80], "size": [520, 340]},
        "onboarding_done": True,
    }
    (config_dir / "config.json").write_text(
        json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    env = dict(os.environ)
    env["TT_CONFIG_DIR"] = str(config_dir)
    env["DEEPSEEK_API_KEY"] = "fake-key-for-smoke-test"
    env["PYTHONIOENCODING"] = "utf-8"
    env.pop("QT_QPA_PLATFORM", None)

    result: dict = {
        "exe": str(exe),
        "exe_size_mb": round(exe.stat().st_size / (1024 * 1024), 1),
    }

    # 1) 冻结版 OCR
    ocr_out = WORK / "ocr.txt"
    code, raw = run_cli(exe, ["ocr", "--image", str(SHOT), "--out", str(ocr_out)], env)
    ocr_text = ocr_out.read_text(encoding="utf-8") if ocr_out.exists() else ""
    ocr_lines = [ln for ln in ocr_text.splitlines() if ln.strip()]
    hits = [anchor for anchor in OCR_ANCHORS if anchor in ocr_text]
    result["ocr"] = {
        "exit": code,
        "lines": len(ocr_lines),
        "anchors": hits,
        "raw_tail": raw.strip()[-200:],
        "sample": ocr_lines[:5],
    }
    print(f"ocr        : exit={code} lines={len(ocr_lines)} anchors={hits}")
    ocr_ok = code == 0 and len(ocr_lines) >= 3 and bool(hits)

    # 2) 冻结版流式翻译（en->zh，指向本地假服务）
    tr_out = WORK / "translate.txt"
    code2, raw2 = run_cli(
        exe,
        ["translate", "--text", TRANSLATE_SRC, "--dir", "en2zh", "--out", str(tr_out)],
        env,
    )
    tr_text = tr_out.read_text(encoding="utf-8").strip() if tr_out.exists() else ""
    result["translate"] = {
        "exit": code2,
        "text": tr_text,
        "anchor_hit": TRANSLATE_ANCHOR in tr_text,
        "raw_tail": raw2.strip()[-200:],
    }
    print(f"translate  : exit={code2} text={tr_text!r}")
    tr_ok = code2 == 0 and bool(tr_text) and TRANSLATE_ANCHOR in tr_text

    # 3) ping
    ping_out = WORK / "ping.txt"
    code3, raw3 = run_cli(exe, ["ping", "--out", str(ping_out)], env)
    ping_text = ping_out.read_text(encoding="utf-8").strip() if ping_out.exists() else ""
    result["ping"] = {"exit": code3, "text": ping_text, "raw_tail": raw3.strip()[-200:]}
    print(f"ping       : exit={code3} text={ping_text!r}")
    ping_ok = code3 == 0 and "连接正常" in ping_text

    # 4) GUI 启动（排除用户自己已经在跑的实例，否则会误认成我们的窗口）
    preexisting = windows_with_title(WINDOW_TITLE)
    preexisting_pids = {pid for _hwnd, pid in preexisting}
    if preexisting_pids:
        print(f"warning    : 检测到已在运行的实例 pid={sorted(preexisting_pids)}，本次启动不接管它们")

    gui_proc = subprocess.Popen(
        [str(exe)],
        env=env,
        cwd=str(ROOT),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    window_after, window_pid = wait_for_window(
        WINDOW_TITLE, timeout=60.0, exclude_pids=preexisting_pids
    )
    time.sleep(2.0)
    alive = gui_proc.poll() is None
    time.sleep(5.0)  # 让首帧 OCR/翻译跑起来，界面状态不该还停在「已停止」
    error_log = config_dir / "error.log"
    error_text = error_log.read_text(encoding="utf-8", errors="replace") if error_log.exists() else ""

    shot_path = ARTIFACTS / "exe_gui.png"
    overlay_text = ""
    if window_after is not None:
        try:
            from app.capture import RegionCapturer
            from app.ocr import create_engine
            from app.winutil import window_rect
            from PIL import Image

            hwnd = None
            for handle, pid in windows_with_title(WINDOW_TITLE):
                if pid == window_pid:
                    hwnd = handle
                    break
            if hwnd is not None:
                region = window_rect(hwnd)
                frame = RegionCapturer(region).grab()
                Image.fromarray(frame[:, :, 2::-1]).save(shot_path)
                engine, _note = create_engine("rapid", 2.0, 0.5)
                ocr_res = engine.recognize(frame)
                overlay_text = "\n".join(ocr_res.lines)
        except Exception as exc:  # noqa: BLE001
            overlay_text = f"<screenshot failed: {exc}>"

    result["gui"] = {
        "window_after_s": window_after,
        "window_pid": window_pid,
        "launcher_pid": gui_proc.pid,
        "preexisting_pids": sorted(preexisting_pids),
        "alive": alive,
        "error_log": error_text.strip()[-800:],
        "screenshot": str(shot_path.relative_to(ROOT)) if shot_path.exists() else "",
        "overlay_text": overlay_text.strip()[:600],
        "overlay_title_hit": "实时翻译" in overlay_text,
        "state_stopped": ("已停止" in overlay_text) or ("未配置" in overlay_text),
    }
    title_hit = "实时翻译" in overlay_text
    stopped = ("已停止" in overlay_text) or ("未配置" in overlay_text)
    print(
        f"gui        : window={window_after}s pid={window_pid} "
        f"alive={alive} error_log={bool(error_text)} shot={shot_path.exists()} "
        f"title_ocr={title_hit} stopped={stopped}"
    )
    kill_tree(gui_proc)
    try:
        gui_proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        pass
    gui_ok = bool(
        window_after is not None and alive and not error_text and title_hit and not stopped
    )

    api.stop()

    result["ok"] = bool(ocr_ok and tr_ok and ping_ok and gui_ok)
    result["checks"] = {
        "ocr": ocr_ok,
        "translate": tr_ok,
        "ping": ping_ok,
        "gui": gui_ok,
    }
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    (ARTIFACTS / "exe_result.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    if not args.keep:
        shutil.rmtree(WORK, ignore_errors=True)

    print()
    print("EXE VERIFY PASS" if result["ok"] else "EXE VERIFY FAIL")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
