# -*- coding: utf-8 -*-
"""Generate the application icon (assets/app.ico and assets/app.png)."""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

BASE = 512
BG = (27, 20, 16, 255)
GOLD = (224, 167, 94, 255)
OUTER = (104, 72, 42, 255)


def fill_round_rect(draw: ImageDraw.ImageDraw, box, radius: int, fill) -> None:
    """Pillow 7.x lacks rounded_rectangle; compose it from rectangles and pieslices."""
    x0, y0, x1, y1 = box
    draw.rectangle([x0 + radius, y0, x1 - radius, y1], fill=fill)
    draw.rectangle([x0, y0 + radius, x1, y1 - radius], fill=fill)
    draw.pieslice([x0, y0, x0 + 2 * radius, y0 + 2 * radius], 180, 270, fill=fill)
    draw.pieslice([x1 - 2 * radius, y0, x1, y0 + 2 * radius], 270, 360, fill=fill)
    draw.pieslice([x0, y1 - 2 * radius, x0 + 2 * radius, y1], 90, 180, fill=fill)
    draw.pieslice([x1 - 2 * radius, y1 - 2 * radius, x1, y1], 0, 90, fill=fill)


def build_master() -> Image.Image:
    img = Image.new("RGBA", (BASE, BASE), (0, 0, 0, 0))
    bg = Image.new("RGBA", (BASE, BASE), (0, 0, 0, 0))
    d = ImageDraw.Draw(bg)
    fill_round_rect(d, [24, 24, BASE - 24, BASE - 24], 112, OUTER)
    fill_round_rect(d, [30, 30, BASE - 30, BASE - 30], 106, BG)

    glow = Image.new("RGBA", (BASE, BASE), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse([96, 80, 416, 400], fill=(217, 160, 91, 70))
    glow = glow.filter(ImageFilter.GaussianBlur(48))
    mask = Image.new("L", (BASE, BASE), 0)
    fill_round_rect(ImageDraw.Draw(mask), [30, 30, BASE - 30, BASE - 30], 106, 255)
    bg.alpha_composite(Image.composite(glow, Image.new("RGBA", (BASE, BASE), (0, 0, 0, 0)), mask))

    d = ImageDraw.Draw(bg)
    star = [(256, 78), (292, 220), (434, 256), (292, 292), (256, 434), (220, 292), (78, 256), (220, 220)]
    d.polygon(star, fill=GOLD)
    d.ellipse([228, 228, 284, 284], fill=(27, 20, 16, 255))
    d.ellipse([249, 249, 263, 263], fill=GOLD)

    spark = [(356, 116), (364, 140), (388, 148), (364, 156), (356, 180), (348, 156), (324, 148), (348, 140)]
    d.polygon(spark, fill=(240, 196, 130, 235))
    d.ellipse([436, 424, 444, 432], fill=(224, 167, 94, 220))
    img.alpha_composite(bg)
    return img


def main() -> None:
    out_dir = Path(__file__).resolve().parent.parent / "assets"
    out_dir.mkdir(parents=True, exist_ok=True)
    master = build_master()
    master.resize((256, 256), Image.LANCZOS).save(out_dir / "app.png")
    sizes = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
    master.save(out_dir / "app.ico", format="ICO", sizes=sizes)
    print(f"icon written: {out_dir / 'app.ico'}")


if __name__ == "__main__":
    main()
