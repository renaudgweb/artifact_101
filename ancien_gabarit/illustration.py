#!/usr/bin/env python3
"""
Illustration procédurale façon gravure / planche botanique.

Sert de bouche-trou tant qu'aucun modèle d'image n'est branché (étape 4+ du MVP) :
le rendu est déterministe (dérivé d'une graine, typiquement le titre + image_prompt)
et purement trait, donc il survit au passage en 1 bit sans tramage.

Tout est dessiné dans la moitié droite du carré, puis miroité : on obtient la
symétrie bilatérale des planches de référence sans dupliquer le code.
"""
import math
import random

from PIL import Image, ImageDraw

WHITE = 1
BLACK = 0

# Épaisseur des traits structurants. Sur thermique, un trait de 1 px chauffe mal
# et sort gris : les éléments porteurs du dessin sont doublés, seuls les semis
# de points (orbites, stipple) restent à 1 px, où la pâleur fait office de gris.
LW = 2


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


def _dot(d, x, y, r=0):
    if r <= 0:
        d.point((x, y), fill=BLACK)
    else:
        d.ellipse((x - r, y - r, x + r, y + r), fill=BLACK)


def _dotted_circle(d, cx, cy, r, step_deg, jitter=0.0, rnd=None):
    a = 0.0
    while a < 360:
        rad = math.radians(a)
        rr = r + (rnd.uniform(-jitter, jitter) if jitter and rnd else 0)
        _dot(d, cx + rr * math.cos(rad), cy + rr * math.sin(rad))
        a += step_deg


def _leaf(d, base, tip, bulge, veins=3):
    """Feuille = deux béziers opposées, plus quelques nervures."""
    bx, by = base
    tx, ty = tip
    mx, my = (bx + tx) / 2, (by + ty) / 2
    # normale au segment base->tip
    dx, dy = tx - bx, ty - by
    n = math.hypot(dx, dy) or 1
    nx, ny = -dy / n, dx / n

    side_a = _qbez(base, (mx + nx * bulge, my + ny * bulge), tip)
    side_b = _qbez(base, (mx - nx * bulge, my - ny * bulge), tip)
    d.line(side_a, fill=BLACK, width=LW)
    d.line(side_b, fill=BLACK, width=LW)
    d.line([base, tip], fill=BLACK)

    for i in range(1, veins + 1):
        t = i / (veins + 1)
        px = bx + dx * t
        py = by + dy * t
        w = bulge * 0.55 * math.sin(math.pi * t)
        d.line([(px, py), (px + nx * w, py + ny * w)], fill=BLACK)
        d.line([(px, py), (px - nx * w, py - ny * w)], fill=BLACK)  # fines


def _sparkle(d, x, y, r):
    d.line([(x - r, y), (x + r, y)], fill=BLACK, width=LW)
    d.line([(x, y - r), (x, y + r)], fill=BLACK, width=LW)
    s = r * 0.4
    d.line([(x - s, y - s), (x + s, y + s)], fill=BLACK)
    d.line([(x - s, y + s), (x + s, y - s)], fill=BLACK)


def draw_emblem(size=336, seed=0):
    """Renvoie une image 1 bit carrée : emblème botanico-géométrique."""
    S = size
    img = Image.new("1", (S, S), WHITE)
    d = ImageDraw.Draw(img)
    rnd = random.Random(seed)

    cx = S / 2
    ground_y = S * 0.87
    head_y = S * rnd.uniform(0.30, 0.36)
    head_r = S * rnd.uniform(0.085, 0.115)

    # --- orbites en pointillés (arrière-plan) ---
    for k in range(rnd.randint(2, 3)):
        r = S * (0.30 + 0.07 * k) + rnd.uniform(-4, 4)
        _dotted_circle(d, cx, head_y, r, step_deg=rnd.choice([4, 5, 6]),
                       jitter=1.2, rnd=rnd)

    # --- rayons ---
    n_rays = rnd.randint(7, 11)
    for i in range(n_rays):
        a = math.radians(-90 + i * (180 / (n_rays - 1)))
        r0 = head_r * 1.35
        r1 = head_r * rnd.uniform(1.9, 2.9)
        p0 = (cx + r0 * math.cos(a), head_y + r0 * math.sin(a))
        p1 = (cx + r1 * math.cos(a), head_y + r1 * math.sin(a))
        d.line([p0, p1], fill=BLACK, width=LW)
        _dot(d, p1[0], p1[1], r=1.5)

    # --- tête : disque, iris, hachures radiales ---
    d.ellipse((cx - head_r, head_y - head_r, cx + head_r, head_y + head_r),
              outline=BLACK, width=LW)
    d.ellipse((cx - head_r * 0.62, head_y - head_r * 0.62,
               cx + head_r * 0.62, head_y + head_r * 0.62),
              outline=BLACK, width=LW)
    _dot(d, cx, head_y, r=head_r * 0.22)
    for i in range(26):
        a = math.radians(i * (360 / 26))
        d.line([(cx + head_r * 0.66 * math.cos(a), head_y + head_r * 0.66 * math.sin(a)),
                (cx + head_r * 0.98 * math.cos(a), head_y + head_r * 0.98 * math.sin(a))],
               fill=BLACK, width=LW)

    # --- pétales autour de la tête ---
    n_petals = rnd.randint(3, 5)
    for i in range(n_petals):
        a = math.radians(rnd.uniform(-80, 80))
        tip_r = head_r * rnd.uniform(2.2, 3.2)
        base = (cx + head_r * 1.05 * math.cos(a), head_y + head_r * 1.05 * math.sin(a))
        tip = (cx + tip_r * math.cos(a), head_y + tip_r * math.sin(a))
        _leaf(d, base, tip, bulge=head_r * rnd.uniform(0.30, 0.5), veins=2)

    # --- tige ---
    stem_top = head_y + head_r
    d.line([(cx, stem_top), (cx, ground_y)], fill=BLACK, width=LW)
    d.line([(cx + 3, stem_top + 4), (cx + 3, ground_y)], fill=BLACK, width=LW)

    # --- feuilles sur la tige ---
    for i in range(rnd.randint(2, 3)):
        t = 0.30 + 0.26 * i + rnd.uniform(-0.04, 0.04)
        by = stem_top + (ground_y - stem_top) * t
        length = S * rnd.uniform(0.16, 0.24)
        droop = rnd.uniform(0.15, 0.45)
        tip = (cx + length, by + length * droop)
        _leaf(d, (cx + 2, by), tip, bulge=length * 0.30, veins=3)

    # --- sol + racines ---
    x = cx
    ground_end = S * 0.92
    while x < ground_end:
        d.line([(x, ground_y), (min(x + 5, ground_end), ground_y)],
               fill=BLACK, width=LW)
        x += 9
    for i in range(rnd.randint(3, 5)):
        a = math.radians(rnd.uniform(8, 78))
        length = S * rnd.uniform(0.06, 0.11)
        tip = (cx + length * math.cos(a), ground_y + length * math.sin(a))
        ctrl = (cx + length * 0.5, ground_y + length * 0.85)
        d.line(_qbez((cx, ground_y), ctrl, tip), fill=BLACK, width=LW)
        _dot(d, tip[0], tip[1], r=1)

    # --- stipple : ombre au pied de la plante ---
    for _ in range(120):
        a = rnd.uniform(0, math.pi / 2)
        r = abs(rnd.gauss(0, S * 0.09))
        px = cx + r * math.cos(a)
        py = ground_y - 3 - abs(rnd.gauss(0, S * 0.02))
        if cx <= px < S - 2:
            _dot(d, px, py)

    # --- étincelles / constellation ---
    for _ in range(rnd.randint(4, 7)):
        px = rnd.uniform(cx + S * 0.10, S - 12)
        py = rnd.uniform(S * 0.05, ground_y - S * 0.10)
        if math.hypot(px - cx, py - head_y) < head_r * 3.1:
            continue
        _sparkle(d, px, py, rnd.uniform(3, 7))

    # --- symétrie bilatérale ---
    half = int(math.ceil(cx))
    right = img.crop((half, 0, S, S))
    img.paste(right.transpose(Image.FLIP_LEFT_RIGHT), (0, 0))
    return img


if __name__ == "__main__":
    draw_emblem(336, seed=42).save("emblem_preview.png")
    print("emblem_preview.png")
