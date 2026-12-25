#!/usr/bin/env python3
"""
Envoi d'une image à l'Epson TM-T88III, en réutilisant tm88.py comme bibliothèque.

`TM_88/tm88.py` pilote l'imprimante en ESC/POS par le port série : on ne le
modifie pas, on importe sa classe `Imprimante`.

Une liaison série accepte les octets même quand personne n'écoute. L'état est
donc demandé avant et après l'envoi : sans cela, une fiche envoyée à une
imprimante éteinte serait marquée « imprimée » en mémoire.

À 38400 bauds, l'image arrive bien moins vite qu'elle ne s'imprime. Avec
`Imprimante.image()` (GS v 0) la tête s'arrête donc sans cesse, et chaque arrêt
laisse une strie dans les noirs. On charge plutôt chaque tranche en mémoire
(GS *), qui sort ensuite d'un seul élan (GS /), et on coupe entre deux tranches là
où il y a le moins de noir. Spécification Epson du TM-T88III, § 1.1 et 3.
"""
import fcntl
import os
import sys
import termios

from PIL import Image, ImageChops

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, "TM_88"))

import console  # noqa: E402
from tm88 import BANDE, ESC, GS, LARGEUR, ErreurImprimante, Imprimante  # noqa: E402

DEFAULT_DEVICE = "/dev/ttyUSB0"
DEFAULT_BAUD = 38400         # doit suivre les interrupteurs DIP de l'imprimante
SLICE = 192                  # lignes par tranche : les 12 Ko que l'imprimante garde


def add_port(ap):
    """Les options d'une commande qui imprime."""
    ap.add_argument("-d", "--port", default=DEFAULT_DEVICE,
                    help="port série de l'imprimante (d'ordinaire %(default)s)")
    ap.add_argument("-b", "--vitesse", type=int, default=DEFAULT_BAUD,
                    help="vitesse du port série, en bauds (d'ordinaire %(default)s)")


def _check_state(p):
    """Lève une erreur explicite si l'imprimante n'est pas en état d'imprimer."""
    state = p.etat()         # lève déjà ErreurImprimante si elle est muette
    if state["capot_ouvert"]:
        raise ErreurImprimante("Capot ouvert : referme-le.")
    if state["papier_vide"]:
        raise ErreurImprimante("Plus de papier : remplace le rouleau.")
    if state["erreur"]:
        raise ErreurImprimante("L'imprimante signale une erreur (voyant ERROR) : "
                               "éteins-la puis rallume-la.")
    return state


def _slices(image):
    """Découpe l'image en tranches : [(première ligne, ligne suivante)].

    Une strie ne se voit que là où le noir continue d'une tranche à l'autre. Parmi
    toutes les coupes possibles (une ligne sur huit), on garde la suite qui en
    traverse le moins ; le carré fait fuir les pires.
    """
    black = image.convert("L").point(lambda p: 255 - p)
    through = ImageChops.darker(
        black, black.crop((0, -1, black.width, black.height - 1)))
    best = {0: (0, None)}        # coupe -> (coût cumulé, coupe précédente)
    for y in range(8, image.height + 1, 8):
        row = through.crop((0, y, black.width, y + 1)).histogram()[255]
        best[y] = min((best[start][0] + row ** 2 + 50, start)
                      for start in range(max(0, y - SLICE), y, 8))
    slices, end = [], image.height
    while end:
        slices.append((best[end][1], end))
        end = best[end][1]
    return slices[::-1]


def print_image(path, device=DEFAULT_DEVICE, baud=DEFAULT_BAUD):
    """Imprime une image binaire large de 512 px, puis coupe le papier.

    Lève `ErreurImprimante` si la fiche n'a pas pu sortir en entier.
    """
    # préparée avant d'ouvrir le port : un fichier illisible ne gâche pas de
    # papier. Pas de trame, la fiche est déjà en noir et blanc pur.
    image = Imprimante.preparer(path, trame=False)
    # une tranche se compte en octets verticaux : du blanc complète la dernière
    page = Image.new("1", (image.width, -(-image.height // 8) * 8), 1)
    page.paste(image)

    # Une fiche interrompue en plein envoi (fin de papier, Ctrl-C) laisse
    # l'imprimante en attente du reste d'une tranche d'image : elle avalerait le
    # début de celle-ci et imprimerait la suite en caractères parasites. Des
    # octets nuls, plus nombreux qu'une tranche, soldent cette attente (sinon ils
    # sont ignorés), puis on réinitialise : l'ordre envoyé à l'ouverture a pu être
    # avalé lui aussi.
    resync = bytes(BANDE * LARGEUR // 8) + ESC + b"@"

    size = len(resync) + page.width // 8 * page.height
    # deux fiches envoyées à la fois se mélangeraient. Le dossier du pilote sert de
    # jeton : la seconde attend que la première le rende, même d'un autre programme
    token = os.open(os.path.join(_HERE, "TM_88"), os.O_RDONLY)
    try:
        try:
            fcntl.flock(token, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            console.log("Une autre fiche s'imprime : celle-ci attend son tour.")
            fcntl.flock(token, fcntl.LOCK_EX)
        with Imprimante(device, baud) as p:
            if _check_state(p)["papier_presque_vide"]:
                console.log("Papier bientôt épuisé : prévois un rouleau.")
            console.log(f"Envoi à l'imprimante : {size * 10 / baud:.0f} secondes environ")
            p.brut(resync)
            for top, end in _slices(page):
                # l'imprimante lit colonne par colonne ; 1 = noir, à l'inverse de Pillow
                columns = page.crop((0, top, page.width, end)).transpose(
                    Image.Transpose.TRANSPOSE)
                p.brut(GS + b"*" + bytes([page.width // 8, (end - top) // 8])
                       + bytes(b ^ 0xFF for b in columns.tobytes()) + GS + b"/\x00")
            p.coupe()
            _check_state(p)
    except (OSError, termios.error) as exc:
        # termios.error n'hérite pas d'OSError : pyserial la laisse passer quand
        # l'adaptateur USB est débranché en plein envoi
        raise ErreurImprimante(
            f"Port série {device} inutilisable : adaptateur USB "
            "branché ? utilisateur dans le groupe dialout ?") from exc
    finally:
        os.close(token)
