#!/usr/bin/env python3
"""
Contrôle de ce que disent les commandes : tout est en français, aide et pannes
comprises.

    python -m tests.test_console
"""
import os
import re
import subprocess
import sys
import tempfile
import urllib.error
from concurrent.futures import ThreadPoolExecutor

from machine import ROOT, console

COMMANDS = ("agent", "calibration", "decider", "facts", "first_run", "generator", "llm", "make_card",
            "memory", "news", "refresh", "senses", "web")
ENGLISH = re.compile(r"\b(usage:|error|the|show|help|default|invalid|expected|argument|file"
                     r"|print|output|device|language|model|Traceback|not|found)\b", re.I)


def call(command, *args):
    """Lance une commande. Renvoie (code de sortie, tout ce qu'elle a dit)."""
    done = subprocess.run([sys.executable, "-B", "-m", "machine." + command, *args],
                          capture_output=True, text=True, timeout=60, cwd=ROOT)
    return done.returncode, done.stdout + done.stderr


def main():
    broken = os.path.join(tempfile.mkdtemp(), "fiche.json")
    with open(broken, "w", encoding="utf-8") as fh:
        fh.write('{\n"title": \n')
    cases = [(0, "afficher cette aide", name, "--aide") for name in COMMANDS]
    cases += [(0, "usage : ", "agent", "--help"),
              (2, "option inconnue : --plier", "make_card", "--plier"),
              (2, "-d/--port : il manque une valeur", "agent", "-d"),
              (2, "valeur incorrecte : dix", "agent", "-i", "dix"),
              (1, "déjà prise, ou mal écrite", "web", "-a", "ici"),
              (2, "--s peut désigner --sortie, --seuil", "make_card", "--s", "x"),
              (2, "ne prend pas de valeur : 3", "make_card", "--imprimer=3"),
              (1, "fichier introuvable, absent.json", "make_card", "--oublier", "absent.json"),
              (1, "contenu illisible à la ligne 3", "make_card", "--oublier", broken)]
    with ThreadPoolExecutor(4) as pool:
        for case, (code, said) in zip(cases, pool.map(lambda c: call(*c[2:]), cases)):
            assert code == case[0] and case[1] in said, (case, code, said)
            # les noms de fichiers et de programmes ne se traduisent pas
            words = ENGLISH.findall(re.sub(r"\S+\.(py|json|png|db)\b", "", said))
            assert not words, (case, words, said)

    class Refused(Exception):
        status_code = 429

    for exc, said in (
            (Refused(), "le serveur a répondu 429, trop de demandes"),
            (urllib.error.HTTPError("", 500, "", None, None), "le serveur a répondu 500"),
            (urllib.error.URLError("x"), "injoignable"), (TimeoutError(), "injoignable"),
            (PermissionError(13, "x", "a.png"), "fichier inaccessible, a.png"),
            (KeyError("x"), "contenu illisible"), (RuntimeError("Plus de papier"), "Plus de papier"),
            (ZeroDivisionError("x"), "erreur inattendue, ZeroDivisionError x")):
        assert console.why(exc) == said, (exc, console.why(exc))
    print("console : tout est bon")


if __name__ == "__main__":
    main()
