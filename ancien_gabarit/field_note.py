#!/usr/bin/env python3
"""
Étape 2 du MVP : composition d'une fiche « field note » avec Pillow.

Prend une structure JSON et rend une image 512 px de large (72 mm imprimés sur
du papier 80 mm, à 180 dpi), 1 bit, prête pour `printer.print_image()`.

Structure attendue (toutes les clés sont optionnelles sauf `title`) :

    {
      "title": "Signal Garden",
      "field_note_time": "08:47",          # sinon: heure courante
      "text": ["paragraphe 1", "..."],     # ou une seule chaîne
      "formula": "psi(t) = sin(t^2)",
      "metadata": {                        # tableau clé/valeur
        "header": ["channel", "carrier"],
        "rows": [["moth", "7 Hz"], ["root", "infinity"]],
        "total": ["TOTAL", "LEGIBLE"]      # optionnel, en gras sous la ligne
      },
      "epilogue": ["texte après la ligne de séparation"],
      "emphasis": "une ligne en gras",
      "closing": "Plant this signal somewhere dark.",  # suit "DO NOT REPLY."
      "image_prompt": "...",               # inutilisé ici, sert de graine
      "image_path": "illu.png"             # si absent: illustration procédurale
    }

`metadata` accepte aussi un dict plat ({"moth": "7 Hz", ...}) : l'en-tête prend
alors la valeur par défaut.
"""
import hashlib
import json
import os
from datetime import datetime

from PIL import Image, ImageDraw, ImageFont
from fontTools.ttLib import TTFont

import illustration

PRINT_WIDTH = 512            # points imprimables de la TM-T88III
MARGIN = 23
CONTENT_W = PRINT_WIDTH - 2 * MARGIN

# marge basse purement visuelle : l'imprimante avance le papier jusqu'à la lame
# avant de couper
TOP_PAD = 21
BOTTOM_PAD = 53

FONT_DIR = "/usr/share/fonts/truetype/liberation"
DEJAVU_DIR = "/usr/share/fonts/truetype/dejavu"
# DejaVu couvre le grec et les symboles maths, contrairement à Liberation
MATH_FONT = os.path.join(DEJAVU_DIR, "DejaVuSans-Oblique.ttf")

SIZE_TITLE = 35
SIZE_BODY = 23
SIZE_TABLE = 21
SIZE_NOTE = 21
SIZE_FORMULA = 23

LEAD_BODY = 28
LEAD_TABLE = 25
PARA_GAP = 16
BLOCK_GAP = 24

# Seuil de binarisation. Plus il est haut, plus l'antialiasing de Pillow bascule
# en noir : le texte s'épaissit et sort franc sur le papier thermique.
THRESHOLD = 205


def _font(name, size):
    return ImageFont.truetype(os.path.join(FONT_DIR, name), size)


_COVERAGE_CACHE = {}


def _coverage(path):
    """Codepoints réellement dessinés par une police."""
    if path not in _COVERAGE_CACHE:
        chars = set()
        for table in TTFont(path)["cmap"].tables:
            chars |= set(table.cmap)
        _COVERAGE_CACHE[path] = chars
    return _COVERAGE_CACHE[path]


# Liberation a les métriques d'Arial, donc l'allure des fiches de référence,
# mais lui manquent ∅, les exposants et une partie des symboles maths — que le
# modèle place volontiers dans un titre. Chaque police Liberation est donc
# doublée d'un équivalent DejaVu, choisi mot par mot.
_FALLBACK = {}


def _register(primary, primary_path, fallback_path, size):
    fallback = ImageFont.truetype(fallback_path, size)
    _FALLBACK[id(primary)] = (_coverage(primary_path), fallback)
    return primary


def pick(font, text):
    """Renvoie `font`, ou son équivalent DejaVu si un glyphe manque."""
    entry = _FALLBACK.get(id(font))
    if entry is None:
        return font
    coverage, fallback = entry
    return fallback if any(ord(c) not in coverage for c in text) else font


class Fonts:
    _SPECS = [
        ("title", "Regular", SIZE_TITLE),
        ("body", "Regular", SIZE_BODY),
        ("bold", "Bold", SIZE_BODY),
        ("note", "Regular", SIZE_NOTE),
        ("table", "Regular", SIZE_TABLE),
        ("table_bold", "Bold", SIZE_TABLE),
    ]

    def __init__(self):
        for attr, weight, size in self._SPECS:
            path = os.path.join(FONT_DIR, f"LiberationSans-{weight}.ttf")
            dejavu = os.path.join(DEJAVU_DIR, f"DejaVuSans{'-Bold' if weight == 'Bold' else ''}.ttf")
            setattr(self, attr, _register(ImageFont.truetype(path, size),
                                          path, dejavu, size))
        self.formula = ImageFont.truetype(MATH_FONT, SIZE_FORMULA)


# --------------------------------------------------------------------------
# mise en page du texte
# --------------------------------------------------------------------------

def _w(draw, text, font):
    return draw.textlength(text, font=font)


def wrap_runs(draw, runs, max_w):
    """Découpe une suite de (texte, police) en lignes de (mot, police).

    Permet une ligne qui mélange les graisses, comme « DO NOT REPLY. » en gras
    suivi de sa consigne en romain.
    """
    words = []
    for text, font in runs:
        for word in text.split():
            words.append((word, pick(font, word)))
    lines, line, line_w = [], [], 0.0
    for word, font in words:
        ww = _w(draw, word, font)
        sw = _w(draw, " ", font)
        add = ww if not line else sw + ww
        if line and line_w + add > max_w:
            lines.append(line)
            line, line_w = [(word, font)], ww
        else:
            line.append((word, font))
            line_w += add
    if line:
        lines.append(line)
    return lines


def draw_runs(draw, runs, x, y, max_w, leading):
    """Dessine du texte multi-graisses en x,y. Renvoie le y suivant."""
    for line in wrap_runs(draw, runs, max_w):
        cx = x
        for i, (word, font) in enumerate(line):
            if i:
                cx += _w(draw, " ", font)
            draw.text((cx, y), word, font=font, fill=0)
            cx += _w(draw, word, font)
        y += leading
    return y


def draw_paragraphs(draw, paragraphs, x, y, max_w, font, leading=LEAD_BODY,
                    gap=PARA_GAP):
    for para in paragraphs:
        y = draw_runs(draw, [(para, font)], x, y, max_w, leading)
        y += gap
    return y


# --------------------------------------------------------------------------
# normalisation de l'entrée
# --------------------------------------------------------------------------

def _as_paragraphs(value):
    if not value:
        return []
    if isinstance(value, str):
        return [p.strip() for p in value.split("\n\n") if p.strip()]
    return [str(p) for p in value if str(p).strip()]


def _as_table(value):
    """Renvoie (header, rows, total) ou None."""
    if not value:
        return None
    if isinstance(value, dict) and ("rows" in value or "header" in value):
        header = value.get("header") or ["field", "value"]
        rows = [list(r) for r in value.get("rows", [])]
        total = value.get("total")
    else:
        # dict plat : première paire en en-tête serait arbitraire, on garde
        # un en-tête générique et toutes les paires en lignes.
        header = ["field", "value"]
        rows = [[str(k), str(v)] for k, v in value.items()]
        total = None
    return (list(header), rows, list(total) if total else None)


# --------------------------------------------------------------------------
# rendu
# --------------------------------------------------------------------------

def render_card(data, output_path="artifact_card.png", threshold=THRESHOLD):
    fonts = Fonts()

    title = data.get("title", "Untitled")
    time_str = data.get("field_note_time") or datetime.now().strftime("%H:%M")
    note_label = data.get("note_label", "FIELD NOTE")
    body = _as_paragraphs(data.get("text"))
    formula = data.get("formula")
    table = _as_table(data.get("metadata"))
    epilogue = _as_paragraphs(data.get("epilogue"))
    emphasis = data.get("emphasis")
    closing = data.get("closing", "")

    # toile volontairement trop haute, recadrée à la fin
    canvas = Image.new("L", (PRINT_WIDTH, 5400), color=255)
    draw = ImageDraw.Draw(canvas)
    x = MARGIN
    y = TOP_PAD

    # 1. titre
    y = draw_runs(draw, [(title, fonts.title)], x, y, CONTENT_W,
                  SIZE_TITLE + 11)
    y += 13

    # 2. illustration
    illu = _load_illustration(data)
    if illu is not None:
        canvas.paste(illu.convert("L"), (MARGIN, int(y)))
        y += illu.height + BLOCK_GAP

    # 3. FIELD NOTE hh:mm
    note_line = f"{note_label} {time_str}"
    draw.text((x, y), note_line, font=pick(fonts.note, note_line), fill=0)
    y += LEAD_BODY + 11

    # 4. narration
    y = draw_paragraphs(draw, body, x, y, CONTENT_W, fonts.body)

    # 5. formule, centrée
    if formula:
        fw = _w(draw, formula, fonts.formula)
        draw.text(((PRINT_WIDTH - fw) / 2, y), formula, font=fonts.formula, fill=0)
        y += LEAD_BODY + PARA_GAP

    # 6. tableau clé/valeur + ligne de séparation
    if table:
        y = _draw_table(draw, table, x, y, fonts)

    # 7. épilogue
    if epilogue:
        y = draw_paragraphs(draw, epilogue, x, y, CONTENT_W, fonts.body)

    if emphasis:
        y = draw_runs(draw, [(emphasis, fonts.bold)], x, y, CONTENT_W, LEAD_BODY)
        y += PARA_GAP

    # 8. clôture
    runs = [("DO NOT REPLY.", fonts.bold)]
    if closing:
        runs.append((" " + closing, fonts.body))
    y = draw_runs(draw, runs, x, y, CONTENT_W, LEAD_BODY)

    height = int(y) + BOTTOM_PAD
    card = canvas.crop((0, 0, PRINT_WIDTH, height))
    # seuillage : l'image part sans trame à l'imprimante, elle doit être binaire
    card = card.point(lambda p: 0 if p < threshold else 255, mode="1")
    card.save(output_path)
    return output_path


def _load_illustration(data):
    path = data.get("image_path")
    if path and os.path.exists(path):
        img = Image.open(path)
        ratio = CONTENT_W / img.width
        return img.resize((CONTENT_W, int(img.height * ratio)), Image.LANCZOS)
    seed = data.get("seed")
    if seed is None:
        # hash() sur une str est salé par process : il faut un hash stable pour
        # qu'une même fiche redonne toujours la même illustration.
        key = (str(data.get("title", "")) +
               "|" + str(data.get("image_prompt", ""))).encode("utf-8")
        seed = int(hashlib.sha256(key).hexdigest()[:8], 16)
    return illustration.draw_emblem(CONTENT_W, seed=seed)


def _draw_table(draw, table, x, y, fonts):
    header, rows, total = table
    right = PRINT_WIDTH - MARGIN

    def row(left_txt, right_txt, base_font):
        font = pick(base_font, left_txt + right_txt)
        # garde-fou : le LLM peut déborder les 14 caractères demandés, et deux
        # colonnes qui se percutent sont illisibles. On rogne la gauche.
        rw = _w(draw, right_txt, font)
        max_left = CONTENT_W - rw - 16
        while left_txt and _w(draw, left_txt, font) > max_left:
            left_txt = left_txt[:-1]
        draw.text((x, y), left_txt, font=font, fill=0)
        draw.text((right - rw, y), right_txt, font=font, fill=0)

    row(str(header[0]), str(header[1]), fonts.table_bold)
    y += LEAD_TABLE
    for left_txt, right_txt in rows:
        row(str(left_txt), str(right_txt), fonts.table)
        y += LEAD_TABLE

    y += 5
    draw.line([(x, y), (right, y)], fill=0, width=3)
    y += 8

    if total:
        # comme sur les fiches de référence : la ligne sépare les lignes du
        # total, rien ne se referme dessous
        row(str(total[0]), str(total[1]), fonts.table_bold)
        y += LEAD_TABLE

    return y + PARA_GAP


def load_json(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)
