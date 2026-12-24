#!/usr/bin/env python3
"""
Contrôle du rendu des fiches, sans imprimante ni papier.

Le modèle écrit ce qu'il veut et la machine tourne seule : chaque cas, ordinaire
ou tordu, doit donner une image que l'imprimante accepte, où chaque texte est
entier, seul sur un fond uni, et où la prose se lit dans l'ordre.

    python test_field_note.py
"""
import os
import tempfile
from concurrent.futures import ProcessPoolExecutor

from PIL import Image, ImageChops, ImageFilter

import field_note
from field_note import PRINT_WIDTH, THRESHOLD, compose

AIR = 6                      # fond uni exigé autour de chaque lettre
LONG = ("Un paragraphe qui n'en finit pas d'expliquer l'instrument qu'on lui a demandé de "
        "décrire, parce que l'instrument lui a demandé de continuer. ")


def check(name, data, blocks=None):
    card, (dreams, facts, slits) = compose(data)
    assert card.mode == "1" and card.width == PRINT_WIDTH, name
    if blocks:
        got = len(dreams), len(facts), len(slits)
        assert got == blocks, f"{name} : {got} textes au lieu de {blocks}"

    page, taken = card.convert("L"), Image.new("L", card.size, 0)
    for x, y, mask in dreams + facts + slits:
        assert x >= 0 and y >= 0, f"{name} : texte hors du papier"
        assert x + mask.width <= card.width, f"{name} : texte coupé"
        assert y + mask.height <= card.height, f"{name} : texte coupé"
        box = (max(0, x - AIR), max(0, y - AIR), min(card.width, x + mask.width + AIR),
               min(card.height, y + mask.height + AIR))
        ink = Image.new("L", (box[2] - box[0], box[3] - box[1]), 0)
        ink.paste(mask.point(lambda p: 255 if p > 255 - THRESHOLD else 0),
                  (x - box[0], y - box[1]))
        around = ink.filter(ImageFilter.MaxFilter(2 * AIR + 1))

        assert not taken.crop(box).histogram(around)[255], f"{name} : textes superposés"
        taken.paste(255, box, around)
        # l'encre inverse le fond ; l'inverser encore doit rendre un fond uni
        shades = ImageChops.difference(page.crop(box), ink).histogram(around)
        assert not (shades[0] and shades[255]), f"{name} : fond troublé sous un texte"

    assert all(a[1] + a[2].height <= b[1] for a, b in zip(dreams, dreams[1:])), \
        f"{name} : désordre"
    return card


def main():
    os.chdir(os.path.dirname(os.path.abspath(__file__)))
    base = field_note.load_json("sample_artifact.json")
    picture = os.path.join(tempfile.mkdtemp(), "picture.png")
    Image.linear_gradient("L").save(picture)
    note = base["notes"][0]

    cases = [                    # la plus longue à composer d'abord
        ("bavard", dict(base, title=LONG[:60], text=[LONG * 3] * 4, emphasis=LONG,
                        closing=LONG), (7, 6, 2)),
        ("titre seul", {"title": "Phalène"}, (2, 2, 1)),
        ("rien", {}, (2, 2, 1)),
        ("heure impossible", dict(base, field_note_time="00:64", silence=None), (6, 5, 2)),
        ("sans heure", dict(base, field_note_time="aube", silence=0)),
        ("midi", dict(base, field_note_time="12:00", sun="")),
        ("fin du jour", dict(base, field_note_time="23:59")),
        ("matin", dict(base, field_note_time="06:45")),
        ("horloge reculée", dict(base, silence=-90)),
        ("une semaine et plus", dict(base, silence=10 ** 6)),
        ("mot de douze lettres", dict(base, emphasis="Il a plu dans la bibliothèque.")),
        ("accents", dict(base, title="Élégie reçue", emphasis="Le ciel a perdu son éclat.")),
        ("symboles", dict(base, title="∅ → ∑", emphasis="∞ ↺ ∫", etymology="Encre : ὡρολόγιον.")),
        ("mot trop large", dict(base, title="W" * 60, closing="m" * 200)),
        ("faits sans prose", dict(base, text=[]), (3, 6, 2)),
        ("fait nu", dict(base, notes=[{"text": "Un bambou meurt de fleurir."}])),
        ("faits en trop", dict(base, notes=[note] * 5), (6, 8, 2)),
        ("origine longue", dict(base, etymology=LONG * 2)),
        ("image fournie", dict(base, image_path=picture)),
        # titre, 3 paragraphes, bascule, clôture ; 3 faits, règle du jeu, plante et
        # numéro de fiche ; heure et étymologie
        ("exemple", base, (6, 6, 2)),
        ("exemple", base, (6, 6, 2)),
    ]
    with ProcessPoolExecutor() as pool:          # quelques secondes par fiche
        done = [pool.submit(check, *case) for case in cases]
        *_, card, again = (one.result() for one in done)
    assert card.height <= field_note.MAX_LENGTH * field_note.STEP, "fiche trop longue"
    assert card.tobytes() == again.tobytes(), "rendu non reproductible"

    # aucune coupe ne perd de lettre
    for width in (60, 184, 464):
        lines = field_note.wrap_runs([(LONG, field_note._dream(24))], width)
        assert "".join(w for line in lines for w, _ in line) == LONG.replace(" ", "")

    # la typographie française, espaces insécables comprises
    for raw, set_ in (
            ("Est-ce l'heure ?  Non: \"jamais\"...", "Est-ce l’heure\xa0? Non\xa0: «\xa0jamais\xa0»…"),
            ("«  Lune. » Il est 22 h 20.", "«\xa0Lune.\xa0» Il est 22\xa0h\xa020."),
            ("3 000 étoiles, 70 °C", "3\xa0000 étoiles, 70\xa0°C"),
            ("Du 1er janvier au 24 décembre 1582", "Du 1er\xa0janvier au 24\xa0décembre 1582")):
        assert field_note.french(raw) == set_, field_note.french(raw)
    for minutes, said in ((0, "0 min"), (59, "59 min"), (60, "1 h"), (323, "5 h 23"),
                          (2879, "47 h 59"), (2880, "2 jours")):
        assert field_note.span(minutes) == said, minutes

    # le mot crié : le dernier qui ait du corps, entier
    for phrase, word, left in (
            ("Rien n'est tombé, sauf le silence.", "SILENCE", "Rien n'est tombé, sauf le ↺."),
            ("On a volé l’échelle hier.", "ÉCHELLE", "On a volé l’↺ hier."),
            ("La porte est sans lui.", "PORTE", "La ↺ est sans lui."),
            ("Le mur d'aujourd'hui", "JARDIN", "Le mur d'aujourd'hui"),
            ("Il y en a un.", "JARDIN", "Il y en a un."), ("", "JARDIN", "")):
        assert field_note._shout(phrase, "Au fond du jardin") == (word, left), phrase
    assert field_note._shout("", "∅")[0] == "SILENCE"

    # midi est sans nuit, minuit n'est que nuit ; une heure illisible vaut minuit
    for told, clock, shade in (("12:00", (12, 0), 0), ("24:00", (0, 0), 255),
                               ("0 h 00", (0, 0), 255), ("aube", (0, 0), 255)):
        assert field_note._clock(told) == clock, told
        night, _ = field_note._night((PRINT_WIDTH, 800), clock, 0)
        assert night.getextrema() == (shade,) * 2, told
    print("field_note : tout est bon")


if __name__ == "__main__":
    main()
