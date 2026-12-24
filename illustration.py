#!/usr/bin/env python3
"""
La plante qui envahit la fiche.

Elle ne tient plus dans une vignette : elle sort de la coupe, en bas, et monte
le long de la bande d'autant plus haut que la machine s'est tue longtemps. Elle
passe derrière les textes, et ne fleurit qu'arrivée en haut.

Rend un masque, pas une image : `field_note.py` l'inverse avec ce qu'il y a
dessous, si bien qu'un même trait sort noir sur le papier et blanc sur un mur.
"""
import math
import random
from itertools import groupby

from PIL import Image, ImageDraw, ImageFilter

INK = 255


def _qbez(p0, p1, p2, steps=28):
    """Points d'une bézier quadratique."""
    pts = []
    for i in range(steps + 1):
        t = i / steps
        u = 1 - t
        x = u * u * p0[0] + 2 * u * t * p1[0] + t * t * p2[0]
        y = u * u * p0[1] + 2 * u * t * p1[1] + t * t * p2[1]
        pts.append((x, y))
    return pts


def _leaf_shape(base, angle, length, bend):
    """Nervure courbe et les deux bords d'une feuille, en trois listes de points."""
    a = math.radians(angle)
    tip = (base[0] + length * math.cos(a), base[1] + length * math.sin(a))
    # le point de contrôle s'écarte de la corde : la feuille retombe
    ctrl = ((base[0] + tip[0]) / 2 - bend * length * math.sin(a),
            (base[1] + tip[1]) / 2 + bend * length * math.cos(a))
    rib = _qbez(base, ctrl, tip)
    left, right = [], []
    for i, (x, y) in enumerate(rib):
        (x0, y0), (x1, y1) = rib[max(i - 1, 0)], rib[min(i + 1, len(rib) - 1)]
        n = math.hypot(x1 - x0, y1 - y0) or 1
        w = 0.20 * length * math.sin(math.pi * (i / (len(rib) - 1)) ** 0.8)
        nx, ny = -(y1 - y0) / n * w, (x1 - x0) / n * w
        left.append((x + nx, y + ny))
        right.append((x - nx, y - ny))
    return rib, left, right


def _draw_leaf(d, shape, dark_side):
    """Moitié pleine, moitié ouverte et nervurée : le volume d'une gravure."""
    rib, left, right = shape
    dark, light = (left, right) if dark_side > 0 else (right, left)
    d.polygon(rib + dark[::-1], fill=INK)
    d.line(light, fill=INK, width=3, joint="curve")
    d.line(rib, fill=INK, width=3)
    last = len(rib) - 1
    for i in range(4, last - 5, 5):
        d.line([rib[i], light[i + 4]], fill=INK, width=3)


def _draw_flower(d, x, y, r, rnd, busy):
    """L'œil : iris, hachures radiales, et les pétales que rien ne gêne."""
    for i in range(9):
        a = i * 40 + rnd.uniform(-9, 9)
        rad = math.radians(a)
        base = (x + r * 1.05 * math.cos(rad), y + r * 1.05 * math.sin(rad))
        shape = _leaf_shape(base, a, r * rnd.uniform(0.9, 1.5),
                            rnd.uniform(-0.12, 0.12))
        if not busy(point for line in shape for point in line):
            _draw_leaf(d, shape, 1)
    d.ellipse((x - r, y - r, x + r, y + r), fill=0, outline=INK, width=4)
    for i in range(26):
        a = math.radians(i * 360 / 26)
        d.line([(x + r * 0.62 * math.cos(a), y + r * 0.62 * math.sin(a)),
                (x + r * math.cos(a), y + r * math.sin(a))], fill=INK, width=3)
    d.ellipse((x - r * 0.62, y - r * 0.62, x + r * 0.62, y + r * 0.62),
              outline=INK, width=3)
    d.ellipse((x - r * 0.3, y - r * 0.3, x + r * 0.3, y + r * 0.3), fill=INK)


def _climb(taken, top, rnd, step=16):
    """La tige : l'abscisse à chaque hauteur.

    Elle cherche son chemin entre les textes, comme une grimpante, et ne passe
    derrière l'un d'eux que s'il barre toute la bande. C'est le chemin le moins
    gêné du bas jusqu'à `top`, calculé rangée par rangée puis assoupli.
    """
    cols, first, rows = taken.width // step, top // step, taken.height // step
    bother = taken.resize((cols, rows), Image.Resampling.BOX)
    trail, reach = [], [0] * cols
    for row in range(first, rows):
        best = [min((reach[c + d] + d * d, c + d) for d in (-2, -1, 0, 1, 2)
                    if 0 <= c + d < cols) for c in range(cols)]
        trail.append([came for _, came in best])
        reach = [cost + bother.getpixel((c, row)) / 6 + 4 * rnd.random()
                 + 6 * (c in (0, cols - 1)) for c, (cost, _) in enumerate(best)]
    col = reach.index(min(reach))
    path = []
    for came in reversed(trail):
        path.insert(0, (col + 0.5) * step)
        col = came[col]
    path = [sum(near) / len(near) for near in
            (path[max(0, i - 4):i + 5] for i in range(len(path)))]

    def stem(y):
        at = min(max(y / step - first - 0.5, 0), len(path) - 1)
        low, high = path[int(at)], path[min(int(at) + 1, len(path) - 1)]
        return low + (high - low) * (at % 1)
    return stem


def grow(size, keepout, growth, seed):
    """Masque (255 = trait) d'une plante montant du bas d'une bande `size`.

    `keepout` : masque (255) des textes, que rien ne recouvre.
    `growth`  : part de la hauteur atteinte, de 0 à 1 ; à 1 la plante fleurit.
    """
    width, height = size
    rnd = random.Random(seed)
    img = Image.new("L", size, 0)
    d = ImageDraw.Draw(img)

    # tout ce que la plante doit éviter : les textes, puis ses propres feuilles
    taken = keepout.filter(ImageFilter.BoxBlur(10)).point(lambda p: 255 if p else 0)
    shade = ImageDraw.Draw(taken)

    def busy(points):
        return any(taken.getpixel((int(x), int(y))) for x, y in points
                   if 0 <= x < width and 0 <= y < height)

    top = int(height * (1 - growth))

    stem = _climb(taken, top, rnd)

    # la fleur s'ouvre à la première place libre depuis la pointe, la tige s'y arrête
    r, bloom = 50, None
    if growth >= 1:
        ring = [(math.cos(a), math.sin(a)) for a in range(7)]
        bloom = next((y for y in range(2 * r, height // 2, 10)
                      if r < stem(y) < width - r and not busy(
                          (stem(y) + r * dx, y + r * dy) for dx, dy in ring)), None)
    top = bloom or top

    # --- tige : épaisse à la coupe, fine à la pointe. Elle passe derrière les
    # textes ; un bout trop court entre deux textes ne serait qu'une scorie.
    visible = set()
    for hidden, run in groupby(range(top, height), lambda y: busy([(stem(y), y)])):
        run = list(run)
        if not hidden and len(run) > 120:
            visible.update(run)
    for y in visible:
        w = 1.5 + 3.5 * (y - top) / max(1, height - top)
        d.ellipse((stem(y) - w, y - w, stem(y) + w, y + w), fill=INK)
    if bloom:
        _draw_flower(d, stem(top), top, r, rnd, busy)
        shade.ellipse((stem(top) - 2 * r, top - 2 * r, stem(top) + 2 * r, top + 2 * r),
                      fill=INK)

    # --- feuilles alternes, plus petites vers la pointe
    y, side = height - rnd.uniform(20, 60), rnd.choice((-1, 1))
    while y > top:
        base = (stem(y), y)
        vigor = 1 - 0.45 * (height - y) / max(1, height - top)
        sizes = (rnd.uniform(170, 230), 130, 80) if int(y) in visible else ()
        for length, s in ((n * vigor, s) for n in sizes for s in (side, -side)):
            shape = _leaf_shape(base, -90 + s * rnd.uniform(35, 72), length,
                                s * rnd.uniform(0.05, 0.22))
            if not busy(point for line in shape for point in line[4:]):
                _draw_leaf(d, shape, s)
                shade.polygon(shape[1] + shape[2][::-1], fill=INK)
                side = -s
                break
        y -= rnd.uniform(60, 110)

    img.paste(0, mask=keepout)
    return img
