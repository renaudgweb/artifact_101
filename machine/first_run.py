#!/usr/bin/env python3
"""
Les premiers réglages : la clé de Mistral et la ville, que la machine ne peut pas deviner.
Prépare aussi ses fichiers, puis vérifie qu'elle sait composer une fiche, sans rien imprimer.

`install.sh` lance cette commande. Elle ne demande que ce qui manque et n'écrase jamais rien :
on peut la relancer quand on veut. La clé va dans `.env`, la ville dans `config.json`.

    python -m machine.first_run
    python -m machine.first_run --ville     # changer de ville
"""
import getpass
import json
import os
import re
import sys
import tempfile
import urllib.parse
import urllib.request

from dotenv import dotenv_values

from machine import ROOT, config, console, field_note, generator, memory, printer
from machine import web  # noqa: F401, sa page doit pouvoir s'ouvrir : la charger le vérifie

ENV = os.path.join(ROOT, ".env")
SAMPLE = os.path.join(ROOT, "sample_artifact.json")


def keep(name, value):
    """Ajoute une ligne à la fin de `.env`. Le reste du fichier n'est pas touché."""
    with open(os.open(ENV, os.O_RDWR | os.O_CREAT | os.O_APPEND, 0o600), "rb+") as fh:
        os.fchmod(fh.fileno(), 0o600)            # la clé ne regarde que son propriétaire
        before = fh.read()
        gap = "\n" if before and not before.endswith(b"\n") else ""
        fh.write(f"{gap}{name}={value}\n".encode())


def ask(question, read=None):
    """Une réponse, sans espaces autour. Vide si l'on passe, ou avec Ctrl-D."""
    try:
        return (read or input)(question).strip()
    except EOFError:
        print()
        return ""


def refused(key):
    """Vrai si Mistral ne veut pas de cette clé. Dans le doute, faute de réseau, on la garde."""
    os.environ["MISTRAL_API_KEY"] = key
    try:
        generator._client().models.list()
    except Exception as exc:
        if getattr(exc, "status_code", None) == 401:
            return True
        print(f"Clé gardée sans avoir pu l'essayer : {console.why(exc)}.")
    return False


def ask_key():
    print("\nLa machine écrit avec Mistral. Il lui faut une clé, à créer sur la page « API keys » de\n"
          "https://console.mistral.ai/\n"
          "Pour coller dans un terminal : Ctrl+Maj+V. Rien ne s'affiche, c'est voulu.\n"
          "Entrée pour passer : elle attendra sa clé pour écrire.")
    while key := ask("Clé de Mistral : ", getpass.getpass):
        if not re.fullmatch(r"[\w.-]+", key, re.A):
            print("Une clé ne contient ni espace ni accent. Recommence, ou Entrée pour passer.")
        elif refused(key):
            print("Mistral refuse cette clé. Recommence, ou Entrée pour passer.")
        else:
            keep("MISTRAL_API_KEY", key)
            print("Clé retenue.")
            return


def towns(name):
    """Les villes de ce nom : [(nom complet, « latitude,longitude »)]. Données Open-Meteo.com."""
    url = "https://geocoding-api.open-meteo.com/v1/search?" + urllib.parse.urlencode(
        {"name": name, "count": 5, "language": "fr"})
    with urllib.request.urlopen(url, timeout=10) as response:
        found = json.load(response).get("results", [])
    return [(", ".join(dict.fromkeys(town[part] for part in ("name", "admin2", "admin1", "country")
                                     if town.get(part))),
             f"{town['latitude']:.1f},{town['longitude']:.1f}") for town in found]


def ask_town():
    place = config.position()
    print("\nPour voir le ciel, elle doit savoir où elle se trouve. Le nom de la ville est envoyé à\n"
          "Open-Meteo, qui lui donne la météo ; la position est arrondie à une dizaine de kilomètres.\n"
          "Entrée pour passer : " + (f"elle garde sa position, {place}." if place else
                                     "elle se passera du ciel."))
    while name := ask("Ville : "):
        try:
            found = towns(name)
        except Exception as exc:
            print(f"Recherche impossible : {console.why(exc)}. Recommence, ou Entrée pour passer.")
            continue
        if not found:
            print("Aucune ville de ce nom. Recommence, ou Entrée pour passer.")
            continue
        for i, (full, _) in enumerate(found, 1):
            print(f"  {i}. {full}")
        choice = ask("Laquelle ? Son numéro, ou Entrée pour en chercher une autre : ")
        if choice in map(str, range(1, len(found) + 1)):
            config.adjust(position=found[int(choice) - 1][1])
            print("Ville retenue.")
            return


def main():
    ap = console.parser(__doc__)
    ap.add_argument("--ville", action="store_true", help="changer de ville")
    args = ap.parse_args()

    if not dotenv_values(ENV).get("MISTRAL_API_KEY") and sys.stdin.isatty():
        ask_key()
    if not dotenv_values(ENV).get("MISTRAL_API_KEY"):
        print("Pas de clé de Mistral : elle ne pourra rien écrire. Pour la donner plus tard, relance "
              "l'installation.")

    new = not os.path.exists(config.PATH)        # elle a la ville de `defaults.json`, pas la sienne
    if config.fault():           # rien ne s'y enregistre, et la ville y est peut-être déjà
        print(f"config.json ne se lit pas ({config.fault()}). La ville attendra qu'il soit réparé.")
    else:
        if (new or args.ville or not config.current().get("position")) and sys.stdin.isatty():
            ask_town()
        if not config.position():
            print("Pas de ville : elle ne verra pas le ciel.")

    # `config.json` et la mémoire se créent à la première lecture, jamais par-dessus
    config.current()
    memory.connect().close()
    os.makedirs(memory.ART_DIR, exist_ok=True)

    with tempfile.TemporaryDirectory() as folder:
        field_note.render_card(field_note.load_json(SAMPLE), os.path.join(folder, "essai.png"))
    print("\nTout est en place : une fiche d'essai s'est bien composée.")
    if not os.path.exists(printer.DEFAULT_DEVICE):
        print(f"Pas d'imprimante sur {printer.DEFAULT_DEVICE} pour l'instant. Sans elle, les fiches se "
              "gardent en mémoire.")


if __name__ == "__main__":
    console.run(main)
