#!/usr/bin/env python3
"""
Contrôle du rendu des fiches, sans imprimante ni papier.

Le modèle écrit ce qu'il veut et la machine tourne seule : chaque cas, ordinaire
ou tordu, doit donner une image que l'imprimante accepte, où chaque texte est
entier, seul sur un fond uni et dans l'ordre de lecture.

    python test_field_note.py
"""
import os
import tempfile
from concurrent.futures import ProcessPoolExecutor

from PIL import Image, ImageChops

import field_note
from field_note import PAD, PRINT_WIDTH, THRESHOLD, compose

LONG = ("A paragraph that will not stop explaining the instrument it was asked to "
        "describe, because the instrument has asked it to continue. ")


def check(name, data, blocks=None):
    card, (prose, readings) = compose(data)
    assert card.mode == "1" and card.width == PRINT_WIDTH, name
    if blocks:
        assert (len(prose), len(readings)) == blocks, f"{name} : texte perdu"

    page, boxes = card.convert("L"), []
    for x, y, mask in prose + readings:
        box = (x - PAD, y - PAD, x + mask.width + PAD, y + mask.height + PAD)
        assert box[0] >= 0 and box[1] >= 0, f"{name} : texte hors du papier"
        assert box[2] <= card.width and box[3] <= card.height, f"{name} : texte coupé"
        assert not any(box[0] < b[2] and b[0] < box[2] and box[1] < b[3] and b[1] < box[3]
                       for b in boxes), f"{name} : textes superposés"
        boxes.append(box)

        # l'encre inverse le fond ; l'inverser encore doit rendre un fond uni
        ink = Image.new("L", (box[2] - box[0], box[3] - box[1]), 0)
        ink.paste(mask.point(lambda p: 255 if p > 255 - THRESHOLD else 0), (PAD, PAD))
        low, high = ImageChops.difference(page.crop(box), ink).getextrema()
        assert low == high, f"{name} : fond troublé sous un texte"

    order = boxes[:len(prose)]
    assert all(a[3] <= b[1] for a, b in zip(order, order[1:])), f"{name} : désordre"
    return card


def main():
    os.chdir(os.path.dirname(os.path.abspath(__file__)))
    base = field_note.load_json("sample_artifact.json")
    picture = os.path.join(tempfile.mkdtemp(), "picture.png")
    Image.linear_gradient("L").save(picture)

    # titre, 2 paragraphes, 2 d'épilogue, bascule, clôture ; heure, formule, 5 relevés
    card = check("exemple", base, (7, 7))
    assert card.height <= field_note.MAX_LENGTH * field_note.STEP, "fiche trop longue"
    assert card.tobytes() == compose(base)[0].tobytes(), "rendu non reproductible"

    cases = [
        ("titre seul", {"title": "Moth"}, (2, 1)),
        ("heure impossible", dict(base, field_note_time="00:64", silence=None)),
        ("sans heure", dict(base, field_note_time="dawn", silence=0)),
        ("horloge reculée", dict(base, silence=-90)),
        ("une semaine et plus", dict(base, silence=10 ** 6)),
        ("mot de douze lettres", dict(base, emphasis="It was left uncalibrated")),
        ("accents", dict(base, title="Élégie reçue", emphasis="Le ciel s'est éteint")),
        ("symboles", dict(base, title="∅ → ∑", emphasis="∞ ↺ ∫", formula="ψ" * 60)),
        ("tableau à plat", dict(base, metadata={"moth": 7, "root": "", "": "x"}), (7, 5)),
        ("tableau bancal", dict(base, metadata={"rows": [["a"], ["b", "c", "d"], []]})),
        ("mot trop large", dict(base, title="W" * 60, closing="m" * 200)),
        ("image fournie", dict(base, image_path=picture)),
        ("bavard", dict(base, title=LONG[:60], text=[LONG * 3] * 4, emphasis=LONG,
                        closing=LONG, epilogue="Un.\n\nDeux."), (9, 7)),
    ]
    with ProcessPoolExecutor() as pool:          # une seconde ou plus par fiche
        for done in [pool.submit(check, *case) for case in cases]:
            done.result()

    # aucune coupe ne perd de lettre
    for width in (60, 184, 464):
        lines = field_note.wrap_runs([(LONG, field_note._body())], width)
        assert "".join(w for line in lines for w, _ in line) == LONG.replace(" ", "")

    # le mot crié : le dernier qui ait du corps, entier
    for phrase, word, left in (
            ("The forecast has been revoked.", "REVOKED", "The forecast has been ↺."),
            ("The clock undoes it.", "UNDOES", "The clock ↺ it."),
            ("What answers is not there.", "ANSWERS", "What ↺ is not there."),
            ("The machine hasn't", "MACHINE", "The ↺ hasn't"),
            ("It is so.", "GARDEN", "It is so."), ("", "GARDEN", "")):
        assert field_note._shout(phrase, "Signal Garden") == (word, left), phrase
    assert field_note._shout("", "∅")[0] == "REPLY"

    # midi est sans nuit, minuit n'est que nuit
    for clock, shade in (((12, 0), 0), ((0, 0), 255), ((24, 0), 255)):
        assert field_note._night((PRINT_WIDTH, 800), clock).getextrema() == (shade,) * 2
    print("field_note : tout est bon")


if __name__ == "__main__":
    main()
