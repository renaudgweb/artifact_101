#!/usr/bin/env python3
"""
Compare plusieurs valeurs d'énergie thermique sur le GT01.

catprinter envoie 0xffff par défaut en supposant que c'est le maximum. Si le
firmware traite cette valeur autrement — saturation, repli sur un défaut bas —
une valeur intermédiaire imprimerait plus noir. Chaque ticket porte son réglage
en gros, il suffit de les comparer à la sortie.

    python energy_test.py -d <MAC>            # les quatre valeurs
    python energy_test.py -d <MAC> -e ffff    # un seul ticket temoin
"""
import argparse
import os

from PIL import Image, ImageDraw, ImageFont

import printer

WIDTH = 384
MARGIN = 20
FONT_DIR = "/usr/share/fonts/truetype/liberation"

ENERGIES = [0x2000, 0x6000, 0xA000, 0xFFFF]


def _font(weight, size):
    return ImageFont.truetype(
        os.path.join(FONT_DIR, f"LiberationSans-{weight}.ttf"), size)


def build(energy, path):
    img = Image.new("L", (WIDTH, 220), 255)
    d = ImageDraw.Draw(img)
    y = 12

    d.text((MARGIN, y), f"ENERGIE {energy:#06x}", font=_font("Bold", 22), fill=0)
    y += 34

    # pavé plein : si celui-ci sort gris, le problème n'est pas la densité
    d.rectangle([MARGIN, y, MARGIN + 300, y + 24], fill=0)
    y += 34

    d.text((MARGIN, y), "17 Regular — the quick brown fox",
           font=_font("Regular", 17), fill=0)
    y += 26
    d.text((MARGIN, y), "17 Bold — the quick brown fox",
           font=_font("Bold", 17), fill=0)
    y += 30

    card = img.crop((0, 0, WIDTH, y + 10))
    card = card.point(lambda p: 0 if p < 205 else 255, mode="1")
    card.save(path)
    return path


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("-d", "--device", default="GT01")
    ap.add_argument("-c", "--chunk-delay", type=float,
                    default=printer.DEFAULT_CHUNK_DELAY)
    ap.add_argument("-e", "--energy", type=lambda h: int(h, 16), action="append",
                    help="energie en hexa ; repetable. Par defaut les quatre "
                         "valeurs sont comparees. Une seule suffit comme "
                         "temoin apres une recharge.")
    args = ap.parse_args()

    for energy in (args.energy or ENERGIES):
        path = build(energy, f"energy_{energy:04x}.png")
        print(f"\n=== {energy:#06x} ===")
        printer.print_image(path, device=args.device,
                            chunk_delay=args.chunk_delay, energy=energy)


if __name__ == "__main__":
    main()
