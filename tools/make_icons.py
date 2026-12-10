#!/usr/bin/env python3
"""Vygeneruje PWA ikony (PNG 192 a 512 px) z rovnakého dizajnu ako icon.svg.

GitHub MCP nevie pushnúť binárne súbory, preto PNG ikony NIE SÚ
v repozitári — sú build artefakt. Pred prvým nasadením / inštaláciou
na plochu spusti z koreňa repozitára:

    python3 tools/make_icons.py

Vyžaduje Pillow (je v requirements? nie — nainštaluj: pip install Pillow).
Ikony sa uložia do web/public/icon-192.png a icon-512.png
a sú v .gitignore.
"""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "web" / "public"
FONT_PATH = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"


def make_icon(size):
    img = Image.new("RGB", (size, size), (11, 18, 32))
    draw = ImageDraw.Draw(img)
    margin = size // 8
    draw.ellipse([margin, margin, size - margin, size - margin], fill=(56, 189, 248))
    try:
        font = ImageFont.truetype(FONT_PATH, size // 2)
    except Exception:
        font = ImageFont.load_default()
    draw.text((size // 2, size // 2), "B", fill=(11, 18, 32), font=font, anchor="mm")
    path = OUT / f"icon-{size}.png"
    img.save(path)
    return path


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for size in (192, 512):
        print("Vytváram:", make_icon(size))


if __name__ == "__main__":
    main()
