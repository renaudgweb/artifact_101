#!/usr/bin/env python3
"""
Génère une image de test noir et blanc adaptée à la TM-T88III
(512 points imprimables sur du papier 80 mm à 180 dpi).
"""
from PIL import Image, ImageDraw, ImageFont
from datetime import datetime

WIDTH = 512  # à ajuster si l'impression est coupée ou décalée


def build_test_card(output_path="test_card.png"):
    lines = [
        "HELLO WORLD",
        "",
        "TEST ARTIFACT #001",
        datetime.now().strftime("%Y-%m-%d %H:%M"),
        "",
        "Si tu lis ceci sur papier,",
        "le pipeline Pillow -> TM-T88III",
        "fonctionne.",
    ]

    font = ImageFont.load_default()
    line_height = 14
    height = line_height * len(lines) + 20

    img = Image.new("L", (WIDTH, height), color=255)
    draw = ImageDraw.Draw(img)

    y = 10
    for line in lines:
        draw.text((10, y), line, fill=0, font=font)
        y += line_height

    # seuillage en 1 bit pur (pas de niveaux de gris, requis pour thermique)
    img = img.point(lambda p: 0 if p < 160 else 255, mode="1")
    img.save(output_path)
    print(f"Image générée : {output_path}")


if __name__ == "__main__":
    build_test_card()