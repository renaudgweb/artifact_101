#!/usr/bin/env python3
"""
Composition d'une fiche : un mot monumental, en ruine, habité par deux voix.

La fiche n'est pas une page. C'est une bande qui sort lentement, qu'on tient en
main et qu'on peut tourner. Un seul mot y est couché sur toute la longueur :
debout, on voit des barres noires où sont logés les textes ; un quart de tour, et
les barres sont des lettres. Ce mot est celui qui manque à la phrase-bascule, où
↺ tient sa place.

Deux lois. En 1 bit, superposer c'est inverser. Et ce qui penche est vrai, le
reste est rêvé : le romain est la voix du modèle, l'italique celle des faits, qui
penchent en plus d'autant que les minutes. Rien d'inventé ne s'imprime en italique.

    le mot      la chute de `emphasis`
    la nuit     `field_note_time` : elle tombe du haut l'après-midi, s'en va par
                le bas le matin, et l'heure est écrite sur sa limite
    la marge    `etymology` : d'où vient le mot, au pied de ses lettres
    la plante   `silence` : plus la machine s'est tue, plus elle a poussé
    les rêves   la prose, dans les pleins des lettres
    les faits   `notes`, dans les vides ; chacune est appelée par un paragraphe

Rend une image 512 px de large (72 mm imprimés sur du papier 80 mm, à 180 dpi),
1 bit, prête pour `printer.print_image()`.

Structure attendue (toutes les clés sont optionnelles sauf `title`) :

    {
      "title": "Inventaire d'une pluie absente",
      "field_note_time": "04:12",          # sinon : heure courante
      "text": ["paragraphe 1", "..."],     # ou une seule chaîne
      "notes": [                           # la 1re pour le 1er paragraphe, etc.
        {"figure": "868", "text": "un fait", "source": "d'où il vient"}
      ],
      "emphasis": "une phrase, dont le dernier mot sera crié",
      "closing": "une consigne",           # suit « NE PAS RÉPONDRE. »
      "sun": "le soleil se lève dans 4 h 04.",   # l'heure, sur sa limite
      "etymology": "Silence : du latin silentium.",
      "silence": 1440,                     # minutes depuis la fiche précédente
      "number": 5,                         # numéro de la fiche
      "image_path": "illu.png"             # si présent : remplace la plante
    }
"""
import hashlib
import json
import math
import os
import random
import re
from datetime import datetime
from functools import lru_cache
from itertools import groupby
from unicodedata import normalize

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageOps
from fontTools.ttLib import TTFont

from machine import illustration

PRINT_WIDTH = 512            # points imprimables de la TM-T88III

# Longueur de bande : la plus courte où tous les textes tiennent, en allongeant
# de STEP à chaque essai. À partir de MAX_LENGTH, on creuse aussi des niches dans
# les lettres pour ceux qui n'y trouvent pas leur place.
MIN_LENGTH, MAX_LENGTH, STEP = 1500, 2500, 1.08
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
LEAN = 3, 7                  # pente du vrai, en degrés : jamais nulle, jamais folle

# mots-outils, trop creux pour être criés
HOLLOW = frozenset("""
    ainsi alors après assez aucun aucune aussi autant autour autre autres avant avec
    avoir beaucoup bien cela celle celles celui cependant cette ceux chaque chez chose
    choses combien comme comment contre dans dehors déjà depuis derrière dessous dessus
    devant deux donc dont elle elles encore enfin ensuite entre être était étaient faire
    fait faut hier ici jamais jusque leur leurs loin lorsque maintenant mais mieux moins
    même mêmes nous parce parfois partout pendant peut peuvent plus plusieurs
    plutôt pour pourquoi pourtant près presque puis quand quel quelle quelque quelques
    quoi rien sans sauf selon sera serait seul seule seulement sinon soit sont sous
    souvent suis sur tandis tant tard tellement toujours tous tout toute toutes très
    trois trop vers voici voilà vous vraiment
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
    """Une police de `fonts/`, doublée de DejaVu, que le système fournit.

    Il manque à Noto Serif ↺, les flèches et les symboles que le modèle pourrait
    glisser dans un titre.
    """
    path = os.path.join(FONT_DIR, name + ".ttf")
    slant = "Oblique" if name.endswith("Italic") else ""
    font = ImageFont.truetype(path, size)
    font.coverage = _coverage(path)
    font.fallback = ImageFont.truetype(
        os.path.join(DEJAVU_DIR, f"DejaVuSans-Bold{slant}.ttf"), size)
    return font


def _pieces(font, word):
    """Un mot en morceaux, chacun avec la police qui sait le dessiner."""
    for known, chars in groupby(word, lambda c: ord(c) in font.coverage):
        yield "".join(chars), font if known else font.fallback


@lru_cache(maxsize=4096)
def _width(font, word):
    return sum(face.getlength(piece) for piece, face in _pieces(font, word))


def _dream(size):
    """La voix du modèle : droite."""
    return _font("NotoSerifDisplay-ExtraCondensedBlack" if size > 30 else
                 "NotoSerif-CondensedSemiBold", size)


def _true(size):
    """La voix des faits : elle penche."""
    return _font("NotoSerifDisplay-ExtraCondensedBlackItalic" if size > 30 else
                 "NotoSerif-CondensedSemiBoldItalic", size)


# --------------------------------------------------------------------------
# mise en page du texte
# --------------------------------------------------------------------------

def french(text):
    """Les espaces insécables et les apostrophes d'une composition soignée."""
    text = re.sub(r"\s+", " ", str(text)).strip().replace("'", "’").replace("...", "…")
    text = re.sub(r'"([^"]*)"', r"« \1 »", text)
    text = re.sub(r" ?([:;!?»])(?=[\s.,)…»]|$)", "\xa0\\1", text)
    text = re.sub(r"« ?", "«\xa0", text)
    # un nombre ne quitte pas ce qu'il compte : 22 h 20, 3 000, 70 °C, 24 décembre
    return re.sub(r"(?:(?<=\d)|(?<=1er)) (?=\d|[°%]|\w{1,3}\b|janv|févr|mars|avril|juin"
                  r"|juil|août|sept|octo|nove|déce)|(?<=\bh) (?=\d)", "\xa0", text)


def printable(text):
    """Vrai si l'imprimante sait écrire ce texte, dans la voix des faits."""
    return {ord(c) for c in french(text)} <= _true(24).coverage


def _words(text):
    return re.findall(r"[^ \n]+", text)       # pas split(), qui coupe à l'insécable


def wrap_runs(runs, max_w):
    """Découpe une suite de (texte, police) en lignes de (mot, police)."""
    lines, line, line_w = [], [], 0.0
    for text, font in runs:
        for word in _words(text):
            while word:
                # un mot plus large que la bande est coupé, pas perdu
                part = word
                while _width(font, part) > max_w:
                    part = part[:-1]
                word = word[len(part):]
                ww, sw = _width(font, part), font.getlength(" ")
                if line and line_w + sw + ww > max_w:
                    lines.append(line)
                    line, line_w = [], 0.0
                line_w += ww if not line else sw + ww
                line.append((part, font))
    return lines + [line] if line else lines


def _block(lines, leading):
    """Dessine des lignes dans un masque (255 = trait) détouré au plus juste.

    `zone` est son emprise, air compris : un rectangle, que `_slant()` penchera.
    """
    width = max(sum(_width(font, " " + word) for word, font in line) for line in lines)
    img = Image.new("L", (int(width) + 100, leading * len(lines) + 160), 0)
    draw = ImageDraw.Draw(img)
    for i, line in enumerate(lines):
        x = 40
        for word, font in line:
            x += font.getlength(" ")
            y = 120 + i * leading
            if not word.strip("*"):
                # l'étoile vole au-dessus de la ligne : seule, elle y redescend
                y += font.size * 0.3
            elif font.size > 2 * leading:
                # la virgule d'un grand chiffre mordrait la ligne suivante
                y -= max(0, font.getbbox(word, anchor="ls")[3] - 4)
            for piece, face in _pieces(font, word):
                draw.text((x, y), piece, font=face, fill=255, anchor="ls")
                x += face.getlength(piece)
    return _zoned(img.crop(img.getbbox() or (0, 0, 1, 1)))


def _zoned(mask):
    mask.zone = Image.new("L", (mask.width + 2 * PAD, mask.height + 2 * PAD), 255)
    return mask


def _prose(runs, leading, narrow=170):
    """Les coupes possibles d'un texte : pour chaque nombre de lignes, la plus
    étroite, sans jamais descendre sous le mot le plus long."""
    cuts = {}
    widest = max([_width(font, word) for text, font in runs for word in _words(text)]
                 or [0])
    for max_w in range(464, narrow, -20):
        if cuts and max_w < widest:
            break
        lines = wrap_runs(runs, max_w)
        cuts[len(lines)] = lines
    return [_block(lines, leading) for lines in cuts.values() if lines]


def _slant(mask, tilt):
    """Penche un texte et son emprise, comme la limite de la nuit."""
    lean, zone = (img.rotate(-tilt, Image.Resampling.BICUBIC, expand=True)
                  for img in (ImageOps.expand(mask, PAD), mask.zone))
    lean = lean.crop((PAD, PAD, lean.width - PAD, lean.height - PAD))
    lean.zone = zone.point(lambda p: 255 if p > 127 else 0)
    return lean


def _legend(tilt):
    """La règle du jeu, qui se démontre elle-même : une ligne qui penche, puis se
    redresse. En une ligne ou en deux."""
    true = _slant(_block(wrap_runs([("Ce qui penche est vrai,", _true(24))], 464), 28), tilt)
    dream = _block(wrap_runs([("le reste est rêvé.", _dream(24))], 464), 28)
    low = tilt > 0
    line = Image.new("L", (true.width + 8 + dream.width, max(true.height, dream.height)))
    line.paste(true)
    line.paste(dream, (true.width + 8, line.height - dream.height - 5 if low else 0))
    pair = Image.new("L", (max(true.width, dream.width), true.height + 6 + dream.height))
    pair.paste(true)
    pair.paste(dream, (pair.width - dream.width if low else 0, true.height + 6))
    return [_zoned(line), _zoned(pair)]


def _fact(note, mark, tilt):
    """Les coupes d'une information : son appel et son chiffre en lettrine, puis le
    texte et la source."""
    figure = french(note.get("figure") or "")
    head = mark + figure.replace("-", "\xa0−", 1) if figure[:1] == "-" else mark + figure
    size = 92 if figure else 56
    while size > 40 and _width(_true(size), head) > 440:     # « ***22 km/h » reste entier
        size -= 6
    cuts = _prose([(head, _true(size)),
                   (french(note["text"]), _true(24)),
                   (french(note.get("source") or ""), _true(20))], 28)
    return [_slant(mask, tilt) for mask in cuts]


# --------------------------------------------------------------------------
# normalisation de l'entrée
# --------------------------------------------------------------------------

def _as_paragraphs(value):
    if not value:
        return []
    if isinstance(value, str):
        return [p.strip() for p in value.split("\n\n") if p.strip()]
    return [str(p) for p in value if str(p).strip()]


def span(minutes):
    """Une durée comme on la dit : « 40 min », « 5 h 23 », « 3 jours »."""
    if minutes < 60:
        return f"{minutes} min"
    if minutes < 48 * 60:
        return f"{minutes // 60} h" + (f" {minutes % 60:02}" if minutes % 60 else "")
    return f"{minutes // 1440} jours"


def _clock(value):
    """(heures, minutes) à partir du texte de la fiche ; minuit s'il est illisible."""
    found = re.search(r"(\d{1,2})\D+(\d{1,2})", value)
    total = int(found[1]) * 60 + int(found[2]) if found else 0
    return total // 60 % 24, total % 60


def lean(minutes):
    """La pente du vrai, en degrés : elle change avec les minutes, comme la nuit."""
    tilt = LEAN[1] * math.sin(2 * math.pi * minutes / 60)
    return math.copysign(max(LEAN[0], abs(tilt)), tilt)


def _shout(emphasis, title):
    """Le mot crié, et la phrase-bascule à laquelle il manque.

    La chute d'une phrase est à sa fin : on prend le dernier mot qui ait du
    corps. ↺ est le sens dans lequel tourner le papier pour le retrouver.
    """
    drawable = _dream(720).coverage

    def last_word(text):
        # « aujourd'hui » ne donne pas un mot entier, « l'absence » si
        words = [w for w in re.finditer(r"\b[^\W\d_]{4,12}\b(?!['’]\w)", text)
                 if w[0].lower() not in HOLLOW
                 and all(ord(c) in drawable for c in w[0].upper())]
        return words[-1] if words else None

    word = last_word(emphasis)
    if word:
        return word[0].upper(), emphasis[:word.start()] + "↺" + emphasis[word.end():]
    word = last_word(title)
    return (word[0].upper() if word else "SILENCE"), emphasis


def giant(data):
    """Le mot qui occupera toute la fiche."""
    return _shout(data.get("emphasis") or "", data.get("title") or "")[0]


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
    font = _dream(720)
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


def _night(size, clock, tilt):
    """Masque de la nuit (255), et la hauteur de sa limite aux deux bords.

    De midi à minuit elle descend du haut de la bande ; de minuit à midi elle se
    retire vers le bas. Les fiches d'une journée mises bout à bout dessinent donc
    une nuit qui passe.
    """
    width, height = size
    day = (clock[0] * 60 + clock[1]) / 1440
    middle = height * (2 * day % 1) - 1      # le bord d'un polygone est dessiné
    drop = width / 2 * math.tan(math.radians(tilt))
    far = -height if day >= 0.5 else 2 * height
    img = Image.new("L", size, 0)
    ImageDraw.Draw(img).polygon([(0, far), (width, far), (width, middle + drop),
                                 (0, middle - drop)], fill=255)
    return img, (middle, drop)


def _slits(ground, limit, dusk, hour, origin, tilt):
    """Les deux entailles où passe le vrai : l'heure, sur la limite de la nuit, et
    l'origine du mot, au pied de ses lettres.

    Creuse leur fond dans `ground`. Renvoie le masque des entailles et leurs
    textes : [(x, y, masque)].
    """
    width, height = ground.size
    slits = Image.new("L", ground.size, 0)
    middle, drop = limit

    text = _slant(hour, tilt)
    half = hour.height // 2 + PAD
    # à midi et à minuit la limite sort de la bande, l'heure y reste
    middle = min(max(middle, half + abs(drop)), height - CUT - half - abs(drop))
    band = [(0, middle - drop - half), (width, middle + drop - half),
            (width, middle + drop + half), (0, middle - drop + half)]
    ImageDraw.Draw(slits).polygon(band, fill=255)
    ground.paste(255 if dusk else 0, mask=slits)
    x = PAD
    y = middle + drop * (2 * x + text.width - width) / width - text.height / 2
    placed = [(x, round(y), text)]

    if origin:
        # du côté le plus long, dans la couleur des vides : seul le mot est entamé
        above, below = int(middle - abs(drop) - half), int(middle + abs(drop) + half)
        start, room, dark = ((0, above, dusk) if above > height - CUT - below else
                             (below, height - CUT - below, not dusk))
        text = _block(_fit([(origin, 24), ("Wiktionnaire", 20)],
                           min(room, 1400) - 4 * PAD), 27).transpose(Image.Transpose.ROTATE_270)
        box = (0, start + PAD, text.width + 2 * PAD - 4, start + text.height + 3 * PAD)
        slits.paste(255, box)
        ground.paste(255 if dark else 0, box)
        placed.append((PAD - 4, start + 2 * PAD, text))
    return slits, placed


def _fit(told, max_w):
    """Un fait sur une seule ligne, en serrant un peu si c'est ce qui manque."""
    for shrink in (0, 2, 4):
        lines = wrap_runs([(text, _true(size if size > 30 else size - shrink))
                           for text, size in told], max_w)
        if len(lines) < 2:
            break
    return lines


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

def _lodge(ground, walls, taken, items, rnd, carve):
    """Loge chaque texte sur un fond uni : [(x, y, masque)], ou None.

    `items` : (place voulue sur la bande, de 0 à 1 ; vrai ou rêvé ; ses coupes). Les
    rêves vont dans les murs et gardent leur ordre de lecture ; les faits vont dans
    les vides, où ils veulent. Tout est d'abord tassé contre la coupe, pour savoir
    si ça tient ; puis chaque texte remonte vers la place qui lui revient.
    """
    cols, rows = ground.width // CELL, (ground.height - CUT) // CELL

    def cells(mask, keep):
        small = mask.resize((cols, mask.height // CELL), Image.Resampling.BOX)
        return small.crop((0, 0, cols, rows)).point(lambda p: 255 * keep(p))

    shade = cells(ground, lambda p: p / 255)
    plain = [cells(ground, lambda p: p == 255), cells(ground, lambda p: p == 0)]
    homes = [cells(walls, lambda p: p > 127), cells(walls, lambda p: p <= 127)]
    clear = cells(taken, lambda p: p == 0)
    order = sorted(range(len(items)), key=lambda i: items[i][0])
    spots = {}

    def settle(i, target, care=1):
        spots.pop(i, None)
        _, true, masks = items[i]
        free, first, last = clear.copy(), 0, rows
        for other, (box, _) in spots.items():
            free.paste(0, box)
            if not true and not items[other][1]:     # la prose se lit de haut en bas
                if other < i:
                    first = max(first, box[3])
                else:
                    last = min(last, box[1])

        best = None
        for mask in masks:
            w, h = (-(-(side + 2 * PAD) // CELL) for side in mask.size)
            spread = range(first, last - h + 1)
            if w > cols or not spread:
                continue
            fits = ImageChops.lighter(*(
                _smear(ImageChops.darker(p, free), ImageChops.darker, -w, -h)
                for p in plain))
            layers = [(ImageChops.darker(fits, homes[true]), 0), (fits, 25)]
            if carve:
                # une niche entame les lettres : là où le fond est presque uni
                room = _smear(free, ImageChops.darker, -w, -h)
                mean = shade.filter(ImageFilter.BoxBlur(((w - 1) / 2, (h - 1) / 2))).crop(
                    (w // 2, h // 2, w // 2 + cols, h // 2 + rows))
                layers += [(ImageChops.darker(room, mean.point(
                    lambda p, d=d: 255 * (min(p, 255 - p) <= 255 * d))),
                    care * (100 + 1500 * d))
                    for d in (0.03, 0.06, 0.1, 0.15, 0.22, 0.3, 0.5)]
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
            spots[i] = best[1:]
        return best

    for i in reversed(order):
        if not settle(i, rows, 0.1):         # serré, quitte à creuser
            return None
    for i in sorted(order, key=lambda i: items[i][1]) * 2:       # la prose d'abord
        settle(i, items[i][0] * rows)

    return [((box[0] + box[2]) * CELL // 2 - mask.width // 2,
             (box[1] + box[3]) * CELL // 2 - mask.height // 2, mask)
            for box, mask in (spots[i] for i in range(len(items)))]


# --------------------------------------------------------------------------
# rendu
# --------------------------------------------------------------------------

def _seed(data):
    # hash() sur une str est salé par process : il faut un hash stable pour
    # qu'une même fiche redonne toujours la même composition.
    title = data.get("title") or ""
    return int(hashlib.sha256(title.encode("utf-8")).hexdigest()[:8], 16)


def compose(data, threshold=THRESHOLD):
    """Compose la fiche. Renvoie l'image 1 bit et la place de chaque texte,
    [(x, y, masque)] : les rêves, les faits, puis les entailles."""
    title = data.get("title") or "Sans titre"
    body = _as_paragraphs(data.get("text"))
    notes = data.get("notes") or []
    word, emphasis = _shout(data.get("emphasis") or "", title)
    clock = _clock(data.get("field_note_time") or datetime.now().strftime("%H:%M"))
    tilt = lean(clock[1])

    # un paragraphe appelle son fait, l'appel avant le point : « reçue*. »
    marks = ["*" * (i + 1) if i < len(body) else "" for i in range(len(notes))]
    called = [re.sub(r"([\s.!?…]*)$", lambda end: mark + end[1], french(p), count=1)
              for p, mark in zip(body, marks + [""] * len(body))]
    dreams = [_prose([(french(title), _dream(58))], 56, 300)]
    dreams += [_prose([(p, _dream(24))], 29) for p in called]
    # ↺ ne se retrouve jamais seul sur sa ligne
    dreams.append(_prose([(french(emphasis).replace(" ↺", "\xa0↺"), _dream(46))], 46, 300))
    # le modèle commence parfois par la consigne qu'on écrit pour lui
    closing = re.sub(r"(?i)^ne pas répondre\b\W*", "", french(data.get("closing") or ""))
    dreams.append(_prose([("NE PAS RÉPONDRE. " + closing[:1].upper() + closing[1:],
                           _dream(24))], 29))
    dreams = [masks for masks in dreams if masks]
    weights = [masks[0].width * masks[0].height + 6000 for masks in dreams]
    shares = [(sum(weights[:i]) + w / 2) / sum(weights) for i, w in enumerate(weights)]
    items = [(share, 0, masks) for share, masks in zip(shares, dreams)]

    growth, silence = _growth(data.get("silence")), data.get("silence")
    items.append((0, 1, _legend(tilt)))
    # chaque fait près du paragraphe qui l'appelle ; la légende de la plante à sa cime
    items += [(shares[min(i + 1, len(shares) - 1)] + 0.05, 1, _fact(note, mark, tilt))
              for i, (note, mark) in enumerate(zip(notes, marks))]
    if silence is not None and silence > 0:
        legend = (f"La plante a poussé pendant {span(silence)} de silence. Au bout d'une "
                  "semaine, elle fleurit." if growth < 1 else
                  f"{span(silence)} de silence : la plante a fleuri.")
        items.append((1 - growth, 1, [_slant(mask, tilt) for mask in _prose(
            [(french(legend), _true(24))], 28)]))

    hour = _block(_fit([(french(f"{clock[0]} h {clock[1]:02}"), 56),
                        (french(data.get("sun") or "la nuit en est là."), 24)], 488), 46)
    origin = french(data.get("etymology") or "")

    # les lettres sont inégales : leurs largeurs scandent la première phrase
    beat = [len(w) for w in re.findall(r"\w+", " ".join(body) or title)] or [3]
    rhythm = [0.7 + 0.1 * min(beat[i % len(beat)], 8) for i in range(len(word))]

    length, placed = MIN_LENGTH, None
    while not placed:
        if length > 10 * MAX_LENGTH:
            raise RuntimeError("textes trop longs pour une fiche")
        walls = _ruin(word, rhythm, length)
        height = walls.height - CUT
        night, limit = _night(walls.size, clock, tilt)
        ground = ImageChops.difference(walls, night)
        slits, cut = _slits(ground, limit, clock[0] >= 12, hour, origin, tilt)
        number = f"Fiche nº {data['number']} : " if data.get("number") else ""
        colophon = (f"{number}{height / 70.87:.0f} cm imprimés, soit {height // 1000} "
                    f"{height % 1000:03} lignes de points chauffées une à une. Aucune encre.")
        last = (1, 1, [_slant(mask, tilt)
                       for mask in _prose([(french(colophon), _true(24))], 28)])
        placed = _lodge(ground, walls, slits, items + [last],
                        random.Random(_seed(data)), length >= MAX_LENGTH)
        length = int(length * STEP)

    text = Image.new("L", ground.size, 0)
    keepout = slits
    for x, y, mask in placed:
        box = (x - PAD, y - PAD, x - PAD + mask.zone.width, y - PAD + mask.zone.height)
        keepout.paste(255, box, mask.zone)
        shades = ground.crop(box).histogram(mask.zone)
        if shades[0] and shades[255]:                # une niche
            ground.paste(255 if shades[255] > shades[0] else 0, box, mask.zone)
    for x, y, mask in placed + cut:
        text.paste(255, (x, y), mask.point(lambda p: 255 if p > 255 - threshold else 0))

    path = data.get("image_path")
    if path and os.path.exists(path):
        plant = _picture(path, ground.size)
        plant.paste(0, mask=keepout)
    else:
        plant = illustration.grow(ground.size, keepout, growth, _seed(data))

    # superposer c'est inverser
    card = ImageChops.difference(ImageChops.difference(ground, plant), text)
    card = card.crop((0, 0, PRINT_WIDTH, height))
    return (card.point(lambda p: 255 - p, mode="1"),
            (placed[:len(dreams)], placed[len(dreams):], cut))


def render_card(data, output_path="artifact_card.png", threshold=THRESHOLD):
    compose(data, threshold)[0].save(output_path)
    return output_path


def load_json(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)
