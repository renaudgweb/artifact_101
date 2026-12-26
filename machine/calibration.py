#!/usr/bin/env python3
"""
Mire de calibration pour l'Epson TM-T88III.

Le rendu à l'écran ne dit rien de la chauffe : cette mire met sur un seul ticket
de quoi choisir corps et épaisseur de trait en jugeant sur papier.
  1. des pavés de plus en plus denses
  2. des traits de 1 à 4 points
  3 et 4. les deux voix des fiches, du plus petit corps au plus grand

    python -m machine.calibration --imprimer
"""
import sys

from PIL import Image, ImageDraw

from machine import console, field_note, printer

WIDTH = field_note.PRINT_WIDTH
MARGIN = 20
SAMPLE = "Voix ambiguë d’un cœur au zéphyr"       # tous les pièges d'une police

# Bayer 4x4 : ordre de dispersion classique, 16 niveaux
_BAYER = [
    [0, 8, 2, 10],
    [12, 4, 14, 6],
    [3, 11, 1, 9],
    [15, 7, 13, 5],
]


def build(path="calibration.png"):
    img = Image.new("L", (WIDTH, 1500), 255)
    d = ImageDraw.Draw(img)
    small = field_note._dream(18)
    y = 14

    def label(text):
        nonlocal y
        d.text((MARGIN, y), text, font=small, fill=0)
        y += 28

    label("1. Densité des pavés")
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
        d.text((MARGIN + 210, y), f"{pct} %", font=small, fill=0)
        y += 30
    y += 8

    label("2. Épaisseur des traits")
    for w in (1, 2, 3, 4):
        d.line([(MARGIN, y + 14), (MARGIN + 200, y + 14)], fill=0, width=w)
        d.text((MARGIN + 210, y), f"{w} point{'s' * (w > 1)}", font=small, fill=0)
        y += 26
    y += 8

    for name, voice in (("3. La voix qui rêve", field_note._dream),
                        ("4. La voix qui dit vrai", field_note._true)):
        label(name)
        for size in (18, 20, 24, 28, 46):
            text = f"{size}  {SAMPLE[:12 if size > 30 else None]}"
            d.text((MARGIN, y), text, font=voice(size), fill=0)
            y += int(size * 1.4)
        y += 14

    card = img.crop((0, 0, WIDTH, y + 30))
    card = card.point(lambda p: 0 if p < field_note.THRESHOLD else 255, mode="1")
    card.save(path)
    return path


def main():
    ap = console.parser(__doc__)
    ap.add_argument("-p", "--imprimer", action="store_true", help="imprimer la mire")
    printer.add_port(ap)
    args = ap.parse_args()

    path = build()
    print(f"Mire composée : {path}")
    if args.imprimer:
        try:
            printer.print_image(path, device=args.port, baud=args.vitesse)
        except printer.ErreurImprimante as exc:
            sys.exit(f"Impression échouée : {exc}")


if __name__ == "__main__":
    console.run(main)
