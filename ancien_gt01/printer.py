#!/usr/bin/env python3
"""
Envoi d'une image au GT01, en réutilisant catprinter comme bibliothèque.

`catprinter/` est une dépendance externe clonée : on ne la modifie pas, on
importe son code et on ajuste ses réglages au moment de l'appel.

Le réglage qui compte ici est `chunk_delay`. Sur une tête thermique bon marché,
plus une rangée compte de points noirs, plus la tension chute et moins chaque
point noircit : les lignes de texte longues sortent grises alors que les lignes
courtes sortent franches. Espacer les envois BLE affame l'imprimante, chaque
rangée passe plus de temps sous la tête et l'encrage s'uniformise.
"""
import asyncio
import logging
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, "catprinter"))

from catprinter import logger as cat_logger          # noqa: E402
from catprinter import ble as cat_ble                # noqa: E402
from catprinter.cmds import PRINT_WIDTH, cmds_print_img  # noqa: E402
from catprinter.img import read_img                  # noqa: E402

DEFAULT_CHUNK_DELAY = 0.06   # catprinter est à 0.02, trop rapide pour le GT01
DEFAULT_ENERGY = 0xffff      # maximum


def _configure_logger(level=logging.INFO):
    # le logger de catprinter n'a aucun handler par défaut
    if not cat_logger.handlers:
        cat_logger.setLevel(level)
        h = logging.StreamHandler(sys.stdout)
        h.setLevel(level)
        cat_logger.addHandler(h)


def print_image(path, device="GT01", chunk_delay=DEFAULT_CHUNK_DELAY,
                energy=DEFAULT_ENERGY):
    """Imprime une image déjà binaire et large de PRINT_WIDTH px."""
    _configure_logger()

    # l'attente entre paquets est une constante de module : on l'ajuste ici
    # plutôt que de patcher le clone
    cat_ble.WAIT_AFTER_EACH_CHUNK_S = chunk_delay

    bin_img = read_img(path, PRINT_WIDTH, "none")
    cat_logger.info(f"✅ Image lue : {bin_img.shape} (h, w) px")

    data = cmds_print_img(bin_img, energy=energy)
    n_chunks = len(data) / 245
    cat_logger.info(
        f"✅ {len(data)} octets — délai {chunk_delay}s/paquet, "
        f"soit ~{n_chunks * chunk_delay:.1f}s d'envoi"
    )

    asyncio.run(cat_ble.run_ble(data, device=device))
