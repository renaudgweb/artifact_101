#!/usr/bin/env python3
"""
Composition d'une fiche : un mot monumental, en ruine, habité par ses notes.

La fiche n'est pas une page. C'est une bande qui sort lentement, qu'on tient en
main et qu'on peut tourner. Un seul mot y est couché sur toute la longueur :
debout, on voit des barres noires où sont logés les textes ; un quart de tour, et
les barres sont des lettres. Ce mot est celui qui manque à la phrase-bascule, où
↺ tient sa place.

Quatre couches, une seule loi : en 1 bit, superposer c'est inverser.

    le mot      la chute de `emphasis`
    la nuit     `field_note_time` : elle tombe du haut l'après-midi, s'en va par
                le bas le matin, et les minutes inclinent sa limite
    la plante   `silence` : plus la machine s'est tue, plus elle a poussé
    les textes  la prose dans les pleins des lettres, les relevés dans les vides

Rend une image 512 px de large (72 mm imprimés sur du papier 80 mm, à 180 dpi),
1 bit, prête pour `printer.print_image()`.

Structure attendue (toutes les clés sont optionnelles sauf `title`) :

    {
      "title": "Signal Garden",
      "field_note_time": "08:47",          # sinon: heure courante
      "text": ["paragraphe 1", "..."],     # ou une seule chaîne
      "formula": "psi(t) = sin(t^2)",
      "metadata": {                        # relevés
        "header": ["channel", "carrier"],
        "rows": [["moth", "7 Hz"], ["root", "infinity"]],
        "total": ["TOTAL", "LEGIBLE"]      # optionnel
      },
      "epilogue": ["suite de la prose"],
      "emphasis": "une phrase, dont le dernier mot sera crié",
      "closing": "Plant this signal somewhere dark.",  # suit "DO NOT REPLY."
      "silence": 1440,                     # minutes depuis la fiche précédente
      "image_prompt": "...",               # inutilisé ici, sert de graine
      "image_path": "illu.png"             # si présent: remplace la plante
    }

`metadata` accepte aussi un dict plat ({"moth": "7 Hz", ...}).
"""
import hashlib
import json
import math
import os
import random
import re
from datetime import datetime
from functools import lru_cache
from unicodedata import normalize

from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageOps
from fontTools.ttLib import TTFont

import illustration

PRINT_WIDTH = 512            # points imprimables de la TM-T88III

# Longueur de bande : la plus courte où tous les textes tiennent, en allongeant
# de STEP à chaque essai. À partir de MAX_LENGTH, on creuse aussi des niches dans
# les lettres pour ceux qui n'y trouvent pas leur place.
MIN_LENGTH, MAX_LENGTH, STEP = 1500, 2500, 1.04
# La lame tombe avant la fin du mot : la fiche ne finit pas, on l'interrompt.
CUT = 24

FAT = 52                     # graisse ajoutée aux pleins, dans le sens du mot
LETTER_GAP = 10
PAD = 12                     # air autour d'un texte
CELL = 4                     # maille de la recherche d'un fond uni

# Seuil de binarisation des textes. Plus il est haut, plus l'antialiasing de
# Pillow bascule dans le trait : le texte s'épaissit et sort franc sur le papier
# thermique, où la chaleur ronge les blancs fins.
THRESHOLD = 205

WEEK = 7 * 24 * 60

# mots-outils, trop creux pour être criés ; le modèle finit volontiers par eux
HOLLOW = frozenset("""
    about also been both could does each from have here into just more most much
    must onto should some such than that their them then there these they this
    those upon very were what when where which while will with would your
    aussi avec cela celle celui cette ceux chez comme dans dont elle elles entre
    être était leur leurs mais même nous plus pour quand sans sont sous tous tout
    très vers vous
""".split())

FONT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts")
DEJAVU_DIR = "/usr/share/fonts/truetype/dejavu"


# --------------------------------------------------------------------------
# polices
# --------------------------------------------------------------------------

@lru_cache(maxsize=None)
def _coverage(path):
    """Codepoints réellement dessinés par une police."""
    chars = set()
    for table in TTFont(path)["cmap"].tables:
        chars |= set(table.cmap)
    return chars


@lru_cache(maxsize=None)
def _font(name, size):
    """Une police de `fonts/` ou du système, doublée de DejaVu.

    Il manque à Noto Serif ∅, ↺, les flèches et les symboles maths, que le modèle
    place volontiers partout. `pick()` choisit mot par mot.
    """
    folder = DEJAVU_DIR if name.startswith("DejaVu") else FONT_DIR
    path = os.path.join(folder, name + ".ttf")
    slant = "Oblique" if name.endswith(("Italic", "Oblique")) else ""
    font = ImageFont.truetype(path, size)
    font.coverage = _coverage(path)
    font.fallback = ImageFont.truetype(
        os.path.join(DEJAVU_DIR, f"DejaVuSans-Bold{slant}.ttf"), size)
    return font


def pick(font, text):
    """Renvoie `font`, ou son équivalent DejaVu si un glyphe manque."""
    return font if all(ord(c) in font.coverage for c in text) else font.fallback


def _title():
    return _font("NotoSerif-CondensedSemiBoldItalic", 42)


def _loud():
    return _font("NotoSerif-CondensedBoldItalic", 34)


def _body():
    return _font("NotoSerif-CondensedSemiBold", 24)


def _italic():
    return _font("NotoSerif-CondensedSemiBoldItalic", 24)


def _display():
    return _font("NotoSerifDisplay-ExtraCondensedBlack", 720)


# --------------------------------------------------------------------------
# mise en page du texte
# --------------------------------------------------------------------------

def wrap_runs(runs, max_w):
    """Découpe une suite de (texte, police) en lignes de (mot, police)."""
    lines, line, line_w = [], [], 0.0
    for text, base in runs:
        for word in text.split():
            font = pick(base, word)
            while word:
                # un mot plus large que la bande est coupé, pas perdu
                part = word
                while font.getlength(part) > max_w:
                    part = part[:-1]
                word = word[len(part):]
                ww, sw = font.getlength(part), font.getlength(" ")
                if line and line_w + sw + ww > max_w:
                    lines.append(line)
                    line, line_w = [], 0.0
                line_w += ww if not line else sw + ww
                line.append((part, font))
    return lines + [line] if line else lines


def _block(lines, leading):
    """Dessine des lignes dans un masque (255 = trait) détouré au plus juste."""
    img = Image.new("L", (PRINT_WIDTH + 100, leading * len(lines) + 100), 0)
    draw = ImageDraw.Draw(img)
    for i, line in enumerate(lines):
        x = 40
        for word, font in line:
            draw.text((x, 60 + i * leading), word, font=font, fill=255, anchor="ls")
            x += font.getlength(word + " ")
    return img.crop(img.getbbox() or (0, 0, 1, 1))


def _prose(runs, leading):
    """Les coupes possibles d'un texte : pour chaque nombre de lignes, la plus
    étroite, sans jamais descendre sous le mot le plus long."""
    cuts = {}
    widest = max([pick(font, word).getlength(word)
                  for text, font in runs for word in text.split()] or [0])
    for max_w in range(464, 170, -20):
        if cuts and max_w < widest:
            break
        lines = wrap_runs(runs, max_w)
        cuts[len(lines)] = lines
    return [_block(lines, leading) for lines in cuts.values() if lines]


def _reading(label, value):
    """Un relevé : l'étiquette, puis la mesure plus grosse, à côté ou dessous."""
    a = wrap_runs([(str(label), _italic())], 460)
    b = wrap_runs([(str(value), _loud())], 460)
    if not a or not b:
        return [_block(a or b, 36)] if a or b else []
    side = wrap_runs([(str(label), _italic()), (str(value), _loud())], 460)
    return [_block(side, 36), _block(a + b, 36)]


def _formula(text):
    """La formule rétrécit avant de se couper."""
    for size in range(32, 16, -2):
        lines = wrap_runs([(text, _font("DejaVuSans-Oblique", size))], 440)
        if len(lines) < 2:
            break
    return [_block(lines, size + 8)] if lines else []


# --------------------------------------------------------------------------
# normalisation de l'entrée
# --------------------------------------------------------------------------

def _as_paragraphs(value):
    if not value:
        return []
    if isinstance(value, str):
        return [p.strip() for p in value.split("\n\n") if p.strip()]
    return [str(p) for p in value if str(p).strip()]


def _as_readings(value):
    """Les paires (étiquette, mesure), en-tête et total compris."""
    if not value:
        return []
    if "rows" not in value and "header" not in value:
        return list(value.items())
    pairs = [value.get("header"), *value.get("rows", []), value.get("total")]
    return [pair for pair in pairs if pair]


def _clock(value):
    """(heures, minutes) à partir du texte de la fiche.

    Le modèle invente parfois des heures qui n'existent pas (« 00:64 ») : elles
    s'impriment telles quelles et débordent sur l'heure suivante. Sans chiffres,
    il est minuit.
    """
    found = re.search(r"(\d{1,2})\D+(\d{1,2})", value)
    return (int(found[1]), int(found[2])) if found else (0, 0)


def _shout(emphasis, title):
    """Le mot crié, et la phrase-bascule à laquelle il manque.

    La chute d'une phrase est à sa fin : on prend le dernier mot qui ait du
    corps. ↺ est le sens dans lequel tourner le papier pour le retrouver.
    """
    drawable = _display().coverage

    def last_word(text):
        # « hasn't » ou « clock's » ne donnent pas un mot entier
        words = [w for w in re.finditer(r"(?<!['’])\b[^\W\d_]{4,12}\b(?!['’]\w)", text)
                 if w[0].lower() not in HOLLOW
                 and all(ord(c) in drawable for c in w[0].upper())]
        return words[-1] if words else None

    word = last_word(emphasis)
    if word:
        return word[0].upper(), emphasis[:word.start()] + "↺" + emphasis[word.end():]
    word = last_word(title)
    return (word[0].upper() if word else "REPLY"), emphasis


# --------------------------------------------------------------------------
# les couches
# --------------------------------------------------------------------------

def _smear(img, op, dx, dy=0):
    """`op` entre une image et toutes ses copies décalées de moins de (dx, dy).

    Avec `lighter`, les pleins s'engraissent. Avec `darker` et des décalages
    négatifs, ne restent que les coins d'où un rectangle dx × dy est tout blanc.
    """
    for reach, ux, uy in ((dx, 1, 0), (dy, 0, 1)):
        done = 1
        while done < abs(reach):                 # la course double à chaque passe
            step = min(done, abs(reach) - done)
            x, y = (-u * step if reach > 0 else u * step for u in (ux, uy))
            img = op(img, img.crop((x, y, x + img.width, y + img.height)))
            done += step
    return img


def _ruin(word, rhythm, length):
    """Le mot couché de haut en bas sur `length` points, en masque (255 = mur)."""
    font = _display()
    cap = -font.getbbox("H", anchor="ls")[1]
    boxes = [font.getbbox(c, anchor="ls") for c in word]
    # l'arrondi d'un O dépasse à peine la capitale, il est rogné ; l'accent d'un É
    # ou la cédille d'un Ç réduisent tout le mot, ils sortent à moitié du papier
    top, low = min(b[1] for b in boxes), max(b[3] for b in boxes)
    top = int(max(top, -1.2 * cap)) if top < -1.05 * cap else -cap + 4
    low = int(min(low, 0.12 * cap)) if low > 0.05 * cap else -4

    # une contreforme fermée fait au moins 18 % de sa lettre : la graisse doit en
    # laisser la moitié, sans quoi un R n'est plus qu'une barre
    fats = [0.1 if normalize("NFD", c)[0] in "ABDOPQRØŒÆ" else 0.2 for c in word]
    widths = [(b[2] - b[0]) * r for b, r in zip(boxes, rhythm)]
    scale = ((length - LETTER_GAP * (len(word) - 1))
             / sum(w * (1 + f) for w, f in zip(widths, fats)))
    strip = Image.new("L", (2 * length, PRINT_WIDTH), 0)
    x = 0
    for char, box, width, fat in zip(word, boxes, widths, fats):
        width = max(20, int(width * scale))
        fat = int(min(FAT, width * fat))
        glyph = Image.new("L", (box[2] - box[0], low - top), 0)
        ImageDraw.Draw(glyph).text((-box[0], -top), char, font=font, fill=255,
                                   anchor="ls")
        letter = Image.new("L", (width + fat, PRINT_WIDTH), 0)
        letter.paste(glyph.resize((width, PRINT_WIDTH), Image.Resampling.LANCZOS))
        strip.paste(_smear(letter, ImageChops.lighter, fat + 1), (x, 0))
        x += width + fat + LETTER_GAP
    strip = strip.crop((0, 0, (x - LETTER_GAP) // CELL * CELL, PRINT_WIDTH))
    return strip.transpose(Image.Transpose.ROTATE_270).point(
        lambda p: 255 if p > 127 else 0)


def _night(size, clock):
    """Masque de la nuit (255).

    De midi à minuit elle descend du haut de la bande ; de minuit à midi elle se
    retire vers le bas. Les fiches d'une journée mises bout à bout dessinent donc
    une nuit qui passe.
    """
    width, height = size
    hours, minutes = clock
    day = (hours * 60 + minutes) % 1440 / 1440
    edge = height * (2 * day % 1) - 1        # le bord d'un polygone est dessiné
    tilt = 0.15 * width * math.sin(2 * math.pi * minutes / 60)
    far = -height if day >= 0.5 else 2 * height
    img = Image.new("L", size, 0)
    ImageDraw.Draw(img).polygon([(0, far), (width, far), (width, edge + tilt),
                                 (0, edge - tilt)], fill=255)
    return img


def _growth(silence):
    """Part de la bande envahie : logarithmique, pleine après une semaine."""
    if silence is None:
        return 0.5
    # négatif si l'horloge a reculé : un Raspberry Pi n'a pas de pile
    return min(1, max(0.12, math.log1p(max(0, silence)) / math.log1p(WEEK)))


def _picture(path, size):
    """Une image fournie prend la place de la plante, tramée."""
    img = ImageOps.invert(Image.open(path).convert("L"))
    img = img.resize((size[0], round(img.height * size[0] / img.width)))
    layer = Image.new("L", size, 0)
    layer.paste(img.convert("1").convert("L"), (0, (size[1] - img.height) // 2))
    return layer


# --------------------------------------------------------------------------
# logement des textes
# --------------------------------------------------------------------------

def _lodge(ground, walls, voices, rnd, carve):
    """Loge chaque texte sur un fond uni : [(x, y, masque)] par voix, ou None.

    `voices` : la prose, qui va dans les murs, et les relevés, qui vont dans les
    vides. Chacune garde son ordre de lecture, et les deux s'entrelacent. Tout est
    d'abord tassé contre la coupe, pour savoir si ça tient ; puis chaque texte,
    du premier au dernier, remonte vers la place qui lui revient.
    """
    cols, rows = ground.width // CELL, (ground.height - CUT) // CELL

    def cells(mask, keep):
        small = mask.resize((cols, mask.height // CELL), Image.Resampling.BOX)
        return small.crop((0, 0, cols, rows)).point(lambda p: 255 * keep(p))

    plain = [cells(ground, lambda p: p == 255), cells(ground, lambda p: p == 0)]
    homes = [cells(walls, lambda p: p > 127), cells(walls, lambda p: p <= 127)]

    queue = []
    for voice, items in enumerate(voices):
        weights = [masks[0].width * masks[0].height + 6000 for masks in items]
        for rank, masks in enumerate(items):
            share = (sum(weights[:rank]) + weights[rank] / 2) / sum(weights)
            queue.append((share * rows, voice, rank, masks))
    queue.sort(key=lambda item: item[0])
    spots = {}

    def settle(target, voice, rank, masks):
        spots.pop((voice, rank), None)
        free = Image.new("L", (cols, rows), 255)
        first, last, floor = 0, rows, rows
        for (other, r), (box, _) in spots.items():
            free.paste(0, box)
            # la prose se lit l'une sous l'autre ; deux relevés peuvent voisiner
            if other == voice and r < rank:
                first = max(first, box[1] if voice else box[3])
            elif other == voice:
                last = min(last, box[1])
                floor = floor if voice else min(floor, box[1])

        best = None
        for mask in masks:
            w, h = (-(-(side + 2 * PAD) // CELL) for side in mask.size)
            spread = range(first, min(last, floor - h) + 1)
            if w > cols or not spread:
                continue
            fits = ImageChops.lighter(*(
                _smear(ImageChops.darker(p, free), ImageChops.darker, -w, -h)
                for p in plain))
            layers = [(ImageChops.darker(fits, homes[voice]), 0), (fits, 25)]
            if carve:
                layers.append((_smear(free, ImageChops.darker, -w, -h), 200))
            for layer, cost in layers:
                open_rows = layer.getprojection()[1]
                price, y = min(((cost + 20 * (h > w) + abs(y + h / 2 - target), y)
                                for y in spread if open_rows[y]), default=(None, 0))
                if price is not None and (not best or price < best[0]):
                    # collé à un mur ou à l'autre, jamais flottant au milieu
                    left, _, right, _ = layer.crop((0, y, cols, y + 1)).getbbox()
                    x = rnd.choice((left, right - 1))
                    best = price, (x, y, x + w, y + h), mask
        if best:
            spots[voice, rank] = best[1:]
        return best

    for _, *item in reversed(queue):
        if not settle(rows, *item):
            return None
    for item in sorted(queue, key=lambda item: item[1]) * 2:     # la prose d'abord
        settle(*item)

    return [[((box[0] + box[2]) * CELL // 2 - mask.width // 2,
              (box[1] + box[3]) * CELL // 2 - mask.height // 2, mask)
             for box, mask in (spots[voice, rank] for rank in range(len(items)))]
            for voice, items in enumerate(voices)]


# --------------------------------------------------------------------------
# rendu
# --------------------------------------------------------------------------

def _seed(data):
    # hash() sur une str est salé par process : il faut un hash stable pour
    # qu'une même fiche redonne toujours la même composition.
    key = f"{data.get('title', '')}|{data.get('image_prompt', '')}"
    return int(hashlib.sha256(key.encode("utf-8")).hexdigest()[:8], 16)


def compose(data, threshold=THRESHOLD):
    """Compose la fiche. Renvoie l'image 1 bit et, pour la prose puis pour les
    relevés, la place de chaque texte : [(x, y, masque)]."""
    title = data.get("title", "Untitled")
    time_str = data.get("field_note_time") or datetime.now().strftime("%H:%M")
    body = _as_paragraphs(data.get("text"))
    word, emphasis = _shout(data.get("emphasis") or "", title)

    prose = [_prose([(title, _title())], 46)]
    prose += [_prose([(p, _body())], 29)
              for p in body + _as_paragraphs(data.get("epilogue"))]
    prose.append(_prose([(emphasis, _loud())], 40))
    prose.append(_prose([("DO NOT REPLY.", _body()),
                         (data.get("closing") or "", _italic())], 29))

    # l'heure se lit dans le sens du mot, une fois le papier tourné
    note = _block(wrap_runs([(f"{data.get('note_label', 'FIELD NOTE')} {time_str}",
                              _body())], 464), 29)
    readings = [[note.transpose(Image.Transpose.ROTATE_270)],
                _formula(data.get("formula") or "")]
    readings += [_reading(label, " ".join(map(str, value)))
                 for label, *value in _as_readings(data.get("metadata"))]
    voices = [[item for item in voice if item] for voice in (prose, readings)]

    # les lettres sont inégales : leurs largeurs scandent la première phrase
    beat = [len(w) for w in re.findall(r"\w+", " ".join(body) or title)] or [3]
    rhythm = [0.7 + 0.1 * min(beat[i % len(beat)], 8) for i in range(len(word))]

    length, placed = MIN_LENGTH, None
    while not placed:
        if length > 10 * MAX_LENGTH:
            raise ValueError("textes trop longs pour une fiche")
        walls = _ruin(word, rhythm, length)
        ground = ImageChops.difference(walls, _night(walls.size, _clock(time_str)))
        placed = _lodge(ground, walls, voices, random.Random(_seed(data)),
                        length >= MAX_LENGTH)
        length = int(length * STEP)

    text = Image.new("L", ground.size, 0)
    keepout = []
    for x, y, mask in placed[0] + placed[1]:
        text.paste(mask, (x, y))
        box = (x - PAD, y - PAD, x + mask.width + PAD, y + mask.height + PAD)
        keepout.append(box)
        shades = ground.crop(box).histogram()
        if shades[0] and shades[255]:                # une niche
            ground.paste(255 if shades[255] > shades[0] else 0, box)
    text = text.point(lambda p: 255 if p > 255 - threshold else 0)

    path = data.get("image_path")
    if path and os.path.exists(path):
        plant = _picture(path, ground.size)
        for box in keepout:
            plant.paste(0, box)
    else:
        plant = illustration.grow(ground.size, keepout,
                                  _growth(data.get("silence")), _seed(data))

    # superposer c'est inverser
    card = ImageChops.difference(ImageChops.difference(ground, plant), text)
    card = card.crop((0, 0, PRINT_WIDTH, ground.height - CUT))
    return card.point(lambda p: 255 - p, mode="1"), placed


def render_card(data, output_path="artifact_card.png", threshold=THRESHOLD):
    compose(data, threshold)[0].save(output_path)
    return output_path


def load_json(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)
