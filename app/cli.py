"""无界面命令行工具，便于脚本自检与排障。

    python -m app.cli capture --region 0,0,800,600 --out shot.png
    python -m app.cli ocr --image shot.png
    python -m app.cli translate --text "帮我看看这段代码" --dir zh2en
    python -m app.cli ping
"""

from __future__ import annotations

import argparse
import sys

import numpy as np

from .capture import RegionCapturer
from .config import get_api_key, load
from .ocr import create_engine
from .translate import ApiSettings, Translator


def _load_bgra(path: str) -> np.ndarray:
    import cv2

    image = cv2.imread(path, cv2.IMREAD_COLOR)
    if image is None:
        raise SystemExit(f"无法读取图片：{path}")
    return cv2.cvtColor(image, cv2.COLOR_BGR2BGRA)


def cmd_capture(args) -> int:
    from PIL import Image

    try:
        region = [int(v) for v in args.region.split(",")]
    except ValueError:
        raise SystemExit("--region 需要 4 个整数：x,y,w,h") from None
    frame = RegionCapturer(region).grab()
    rgb = frame[:, :, 2::-1]
    Image.fromarray(rgb).save(args.out)
    print(f"已保存 {args.out} ({frame.shape[1]}x{frame.shape[0]})")
    return 0


def cmd_ocr(args) -> int:
    frame = _load_bgra(args.image)
    engine, note = create_engine(args.engine, args.scale, args.min_score)
    result = engine.recognize(frame)
    print(f"引擎：{engine.name}（{note}），识别到 {len(result.lines)} 行")
    for line in result.lines:
        print(line)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as handle:
            handle.write("\n".join(result.lines))
    return 0


def cmd_translate(args) -> int:
    text = args.text or ""
    if args.file:
        with open(args.file, encoding="utf-8") as handle:
            text = handle.read()
    if not text.strip():
        raise SystemExit("没有要翻译的内容")
    cfg = load()
    settings = ApiSettings.from_config(cfg)
    settings.api_key = get_api_key(cfg) or ""
    if not settings.api_key:
        raise SystemExit("没有 API Key：先运行程序在设置里填写，或设置环境变量 DEEPSEEK_API_KEY")
    translator = Translator(settings)

    def on_delta(chunk: str) -> None:
        if args.stream:
            print(chunk, end="", flush=True)

    out = translator.translate(text, args.dir, on_delta=on_delta)
    if args.stream:
        print()
    if args.out:
        with open(args.out, "w", encoding="utf-8") as handle:
            handle.write(out)
    elif not args.stream:
        print(out)
    return 0


def cmd_ping(args) -> int:
    cfg = load()
    settings = ApiSettings.from_config(cfg)
    settings.api_key = get_api_key(cfg) or ""
    if not settings.api_key:
        raise SystemExit("没有 API Key")
    translator = Translator(settings)
    try:
        cost = translator.ping()
    except Exception as exc:  # noqa: BLE001
        message = f"失败：{exc}"
        if args.out:
            with open(args.out, "w", encoding="utf-8") as handle:
                handle.write(message)
        else:
            print(message)
        return 1
    message = f"连接正常，耗时 {cost * 1000:.0f} ms（{settings.endpoint()} / {settings.model}）"
    if args.out:
        with open(args.out, "w", encoding="utf-8") as handle:
            handle.write(message)
    else:
        print(message)
    return 0


def cmd_gui(args) -> int:
    from .main import main

    return main([])


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="tt", description="屏译 Timely Translation CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("capture", help="抓取指定区域并存成 PNG")
    p.add_argument("--region", required=True, help="x,y,w,h（物理像素）")
    p.add_argument("--out", default="shot.png")
    p.set_defaults(func=cmd_capture)

    p = sub.add_parser("ocr", help="对图片做 OCR")
    p.add_argument("--image", required=True)
    p.add_argument("--engine", default="auto", choices=["auto", "rapid", "windows"])
    p.add_argument("--scale", type=float, default=2.0)
    p.add_argument("--min-score", type=float, default=0.5)
    p.add_argument("--out", default="")
    p.set_defaults(func=cmd_ocr)

    p = sub.add_parser("translate", help="调用接口翻译一段文字")
    p.add_argument("--text", default="")
    p.add_argument("--file", default="")
    p.add_argument("--dir", default="zh2en", choices=["zh2en", "en2zh"])
    p.add_argument("--stream", action="store_true")
    p.add_argument("--out", default="")
    p.set_defaults(func=cmd_translate)

    p = sub.add_parser("ping", help="测试接口连通性")
    p.add_argument("--out", default="")
    p.set_defaults(func=cmd_ping)

    p = sub.add_parser("gui", help="启动图形界面")
    p.set_defaults(func=cmd_gui)
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
