#!/usr/bin/env python3
"""
Contrôle des premiers réglages, sans réseau ni Mistral : ce qui est demandé, ce qui est gardé,
et ce qui n'est jamais touché.

    python -m tests.test_first_run
"""
import contextlib
import getpass
import io
import os
import stat
import sys
import tempfile
import urllib.error

from machine import config, first_run, memory

TOWNS = [("Berlin, État de Berlin, Allemagne", "52.5,13.4"),
         ("Berlin, New Hampshire, États-Unis", "44.5,-71.2")]


def fresh(env=None):
    """Une machine qui vient d'être copiée, avec ou sans `.env`."""
    folder = tempfile.mkdtemp()
    first_run.ENV, config.PATH, memory.DB_PATH, memory.ART_DIR = (
        os.path.join(folder, name) for name in (".env", "config.json", "essai.db", "art"))
    if env is not None:
        with open(first_run.ENV, "w", encoding="utf-8") as fh:
            fh.write(env)


def on_disk():
    with open(first_run.ENV, encoding="utf-8") as fh:
        return fh.read()


def run(*answers, terminal=True):
    """Lance la commande et répond à ses questions. Renvoie ce qu'elle a dit."""
    left = list(answers)

    def answer(_=""):
        assert left, "une question de trop"
        said = left.pop(0)
        if said is EOFError:
            raise EOFError
        return said

    first_run.input = getpass.getpass = answer
    sys.stdin = type("Clavier", (), {"isatty": lambda self: terminal})()
    sys.argv = ["first_run"]
    said = io.StringIO()
    with contextlib.redirect_stdout(said):
        first_run.main()
    assert not left, ("des questions n'ont pas été posées", left)
    return said.getvalue()


def main():
    tried = []
    first_run.refused = lambda key: tried.append(key) or key == "fausse"
    first_run.towns = lambda name: TOWNS if name == "Berlin" else []

    # tout répondre, en se trompant d'abord
    fresh()
    said = run("deux mots", "fausse", " bonne-cle ", "Nulle-Part", "Berlin", "7", "Berlin", "1")
    assert on_disk() == "MISTRAL_API_KEY=bonne-cle\nLIEU=52.5,13.4\n", on_disk()
    assert tried == ["fausse", "bonne-cle"], "un texte impossible n'est pas envoyé à Mistral"
    assert "Mistral refuse cette clé" in said and "Tout est en place" in said
    assert "bonne-cle" not in said, "la clé ne s'affiche jamais"
    assert stat.S_IMODE(os.stat(first_run.ENV).st_mode) == 0o600
    assert os.path.isfile(config.PATH) and os.path.isfile(memory.DB_PATH)
    assert os.path.isdir(memory.ART_DIR)

    # la seconde fois, rien à demander et rien qui change
    config.adjust(interval=7.0)
    run()
    assert config.setting("interval", 30.0) == 7.0
    assert on_disk() == "MISTRAL_API_KEY=bonne-cle\nLIEU=52.5,13.4\n"

    # un .env déjà écrit garde tout, même sans retour à la ligne à la fin
    fresh("# à moi\nAUTRE='a b'\nMISTRAL_API_KEY=ancienne")
    run("Berlin", "2")
    assert on_disk() == "# à moi\nAUTRE='a b'\nMISTRAL_API_KEY=ancienne\nLIEU=44.5,-71.2\n"

    # une clé laissée vide se demande, et c'est la nouvelle qui compte
    fresh("MISTRAL_API_KEY=\nLIEU=52.5,13.4\n")
    run("bonne")
    assert first_run.dotenv_values(first_run.ENV)["MISTRAL_API_KEY"] == "bonne"

    # tout passer, d'un Entrée ou de Ctrl-D : la machine est prête quand même
    fresh()
    said = run("", EOFError)
    assert not os.path.exists(first_run.ENV) and "Tout est en place" in said
    assert "Pas de clé de Mistral" in said and "Pas de ville" in said

    # sans terminal, aucune question
    fresh()
    assert "Tout est en place" in run(terminal=False)

    # sans réseau, la recherche de la ville échoue sans rien casser
    def offline(_):
        raise urllib.error.URLError("x")

    first_run.towns = offline
    fresh("MISTRAL_API_KEY=x\n")
    assert "Recherche impossible : injoignable" in run("Berlin", "")
    print("premiers réglages : tout est bon")


if __name__ == "__main__":
    main()
