#!/usr/bin/env python3
"""
Mire de calibration pour l'Epson TM-T88III.

Le rendu à l'écran ne dit rien de l'encrage : cette mire met sur un seul ticket
de quoi choisir corps, graisse et épaisseur de trait en jugeant sur papier.
  1. des pavés de remplissage à densité croissante
  2. des traits de 1 à 4 px
  3. le même texte en Regular et Bold, de 17 à 26 px (23 = corps des fiches)
  4. une ligne courte et une ligne pleine largeur, à corps égal

    python calibration.py --print
"""
import argparse
import os
import sys

from PIL import Image, ImageDraw, ImageFont

import printer

WIDTH = 512
MARGIN = 20
FONT_DIR = "/usr/share/fonts/truetype/liberation"
SAMPLE = "Handgloves 123 — the quick brown fox"

# Bayer 4x4 : ordre de dispersion classique, 16 niveaux
_BAYER = [
    [0, 8, 2, 10],
    [12, 4, 14, 6],
    [3, 11, 1, 9],
    [15, 7, 13, 5],
]


def _font(weight, size):
    return ImageFont.truetype(
        os.path.join(FONT_DIR, f"LiberationSans-{weight}.ttf"), size)


def build(path="calibration.png"):
    img = Image.new("L", (WIDTH, 1500), 255)
    d = ImageDraw.Draw(img)
    small = _font("Regular", 13)
    y = 14

    def label(text):
        nonlocal y
        d.text((MARGIN, y), text, font=small, fill=0)
        y += 18

    label("1. PAVES — densite par rangee")
    for pct in (12, 25, 50, 75, 100):
        # trame de Bayer 4x4 : un seuil par position donne le taux exact
        block = Image.new("1", (200, 26), 1)
        bd = ImageDraw.Draw(block)
        threshold = pct * 16 / 100.0
        for by in range(26):
            for bx in range(200):
                if _BAYER[by % 4][bx % 4] < threshold:
                    bd.point((bx, by), fill=0)
        img.paste(block.convert("L"), (MARGIN, y))
        d.text((MARGIN + 210, y + 5), f"{pct} %", font=small, fill=0)
        y += 30
    y += 8

    label("2. TRAITS — epaisseur")
    for w in (1, 2, 3, 4):
        d.line([(MARGIN, y + 6), (MARGIN + 200, y + 6)], fill=0, width=w)
        d.text((MARGIN + 210, y), f"{w} px", font=small, fill=0)
        y += 20
    y += 8

    label("3. TEXTE — corps et graisse")
    for weight in ("Regular", "Bold"):
        for size in (17, 20, 23, 26):
            f = _font(weight, size)
            d.text((MARGIN, y), f"{size} {weight[:3]} {SAMPLE}", font=f, fill=0)
            y += size + 7
        y += 6

    label("4. LIGNE COURTE vs PLEINE LARGEUR (23 px)")
    f = _font("Regular", 23)
    d.text((MARGIN, y), "ligne courte.", font=f, fill=0)
    y += 32
    d.text((MARGIN, y), "ligne pleine largeur qui va jusqu'au bord droit ok",
           font=f, fill=0)
    y += 45

    card = img.crop((0, 0, WIDTH, y + 30))
    card = card.point(lambda p: 0 if p < 205 else 255, mode="1")
    card.save(path)
    return path


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("-p", "--print", dest="do_print", action="store_true")
    ap.add_argument("-d", "--device", default=printer.DEFAULT_DEVICE,
                    help="port série de l'imprimante (défaut : %(default)s)")
    ap.add_argument("-b", "--baud", type=int, default=printer.DEFAULT_BAUD,
                    help="vitesse du port série (défaut : %(default)s)")
    args = ap.parse_args()

    path = build()
    print(f"Mire generee : {path}")
    if args.do_print:
        try:
            printer.print_image(path, device=args.device, baud=args.baud)
        except printer.ErreurImprimante as exc:
            sys.exit(f"Impression échouée : {exc}")


if __name__ == "__main__":
    main()
