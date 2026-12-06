"""生成 exe 图标（蓝色圆角方块 + 白色「译」字），输出 packaging/app.ico。

    .venv\\Scripts\\python.exe packaging\\make_icon.py
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
OUT = HERE / "app.ico"
PREVIEW = HERE / "app_icon_preview.png"

BLUE = (47, 111, 237, 255)
FONT_CANDIDATES = [
    r"C:\Windows\Fonts\msyhbd.ttc",
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\simhei.ttf",
]


def _font(size: int) -> ImageFont.FreeTypeFont:
    for path in FONT_CANDIDATES:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size)
            except OSError:
                continue
    return ImageFont.load_default()


def render(size: int) -> Image.Image:
    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    radius = max(2, round(size * 0.22))
    draw.rounded_rectangle([0, 0, size - 1, size - 1], radius=radius, fill=BLUE)

    font = _font(max(8, round(size * 0.5)))
    draw.text(
        (size / 2, size / 2),
        "译",
        font=font,
        fill=(255, 255, 255, 255),
        anchor="mm",
    )
    return image


def main() -> int:
    sizes = [16, 24, 32, 48, 64, 128, 256]
    images = [render(size) for size in sizes]
    images[-1].save(OUT, format="ICO", sizes=[(s, s) for s in sizes])
    images[-1].save(PREVIEW, format="PNG")
    print(f"icon -> {OUT} ({OUT.stat().st_size} bytes)")
    print(f"preview -> {PREVIEW}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
