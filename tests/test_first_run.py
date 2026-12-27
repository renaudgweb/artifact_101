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

from machine import config, first_run, llm, memory

TOWNS = [("Berlin, État de Berlin, Allemagne", "52.5,13.4"),
         ("Berlin, New Hampshire, États-Unis", "44.5,-71.2")]


def fresh(env=None):
    """Une machine qui vient d'être copiée, avec ou sans `.env`."""
    folder = tempfile.mkdtemp()
    config.ENV, config.PATH, memory.DB_PATH, memory.ART_DIR = (
        os.path.join(folder, name) for name in (".env", "config.json", "essai.db", "art"))
    if env is not None:
        with open(config.ENV, "w", encoding="utf-8") as fh:
            fh.write(env)


def on_disk():
    with open(config.ENV, encoding="utf-8") as fh:
        return fh.read()


def position():
    return config.setting("position", "")


def run(*answers, terminal=True, options=()):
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
    sys.argv = ["first_run", *options]
    said = io.StringIO()
    with contextlib.redirect_stdout(said):
        first_run.main()
    assert not left, ("des questions n'ont pas été posées", left)
    return said.getvalue()


def main():
    for one in llm.PROVIDERS.values():
        os.environ.pop(one.variable, None)
    tried = []
    first_run.refused = lambda key: tried.append(key) or key == "fausse"
    first_run.towns = lambda name: TOWNS if name == "Berlin" else []

    # tout répondre, en se trompant d'abord
    fresh()
    said = run("deux mots", "fausse", " bonne-cle ", "Nulle-Part", "Berlin", "7", "Berlin", "1")
    assert (on_disk(), position()) == ("MISTRAL_API_KEY=bonne-cle\n", "52.5,13.4"), on_disk()
    assert tried == ["fausse", "bonne-cle"], "un texte impossible n'est pas envoyé à Mistral"
    assert "Mistral refuse cette clé" in said and "Tout est en place" in said
    assert "bonne-cle" not in said, "la clé ne s'affiche jamais"
    assert stat.S_IMODE(os.stat(config.ENV).st_mode) == 0o600
    assert os.path.isfile(config.PATH) and os.path.isfile(memory.DB_PATH)
    assert os.path.isdir(memory.ART_DIR)

    # la seconde fois, rien à demander et rien qui change
    config.adjust(interval=7.0)
    run()
    assert config.setting("interval", 30.0) == 7.0
    assert (on_disk(), position()) == ("MISTRAL_API_KEY=bonne-cle\n", "52.5,13.4")

    # sauf si l'on veut changer de ville ; passer garde celle d'avant
    assert "elle garde sa position, 52.5,13.4" in run("", options=["--ville"])
    assert position() == "52.5,13.4"
    run("Berlin", "2", options=["--ville"])
    assert (position(), config.setting("interval", 30.0)) == ("44.5,-71.2", 7.0)

    # absente d'un fichier d'avant, ou vide, elle se demande
    config.adjust(position=None)
    assert f"elle garde sa position, {config.origin()['position']}" in run("")
    config.adjust(position="")
    assert "Pas de ville" in run("") and "Pas de ville" not in run("Berlin", "1")

    # un .env déjà écrit garde tout, même sans retour à la ligne à la fin
    fresh("# à moi\nAUTRE='a b'")
    run("bonne", "Berlin", "2")
    assert on_disk() == "# à moi\nAUTRE='a b'\nMISTRAL_API_KEY=bonne\n"

    # un config.json abîmé n'arrête pas l'installation, et n'est pas touché
    fresh("MISTRAL_API_KEY=x\n")
    with open(config.PATH, "w", encoding="utf-8") as fh:
        fh.write("{")
    said = run(options=["--ville"])
    assert "La ville attendra" in said and "Tout est en place" in said, said
    with open(config.PATH, encoding="utf-8") as fh:
        assert fh.read() == "{"

    # une clé laissée vide se demande, et c'est la nouvelle qui compte
    fresh("MISTRAL_API_KEY=\n")
    run("bonne", "")
    assert config.secret("MISTRAL_API_KEY") == "bonne"

    # la clé d'un autre fournisseur suffit, mais il faut encore le mettre en service
    fresh("OPENAI_API_KEY=x\n")
    said = run("")
    assert "Aucun fournisseur en service n'a sa clé" in said and "Pas de clé" not in said, said
    config.adjust(llm=[{**one, "on": one["id"] == "openai", "model": "gpt-x"} for one in config.voices()])
    assert "Aucun fournisseur" not in run()

    # tout passer, d'un Entrée ou de Ctrl-D : la machine est prête quand même
    fresh()
    said = run("", EOFError)
    assert not os.path.exists(config.ENV) and "Tout est en place" in said
    assert "Pas de clé de Mistral" in said and position() == config.origin()["position"]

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
