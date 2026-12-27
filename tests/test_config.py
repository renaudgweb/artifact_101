#!/usr/bin/env python3
"""
Contrôle des réglages, sur un fichier fait pour l'occasion : ce qui le crée, ce qui le garde,
ce qu'il refuse, et ce que reconnaît un mot écarté.

    python -m tests.test_config
"""
import json
import os
import re
import subprocess
import sys
import tempfile

from machine import ROOT, agent, config, console, memory

PAPER = {"id": "", "name": "Le Phare", "scope": "local", "minutes": 60, "on": True,
         "feeds": ["https://phare.example/rss"]}
LIST = {"id": "", "name": "Les plantes", "where": "title", "on": True, "words": ["fougère"], "off": []}


def fresh():
    """Une machine qui vient d'être installée."""
    folder = tempfile.mkdtemp()
    memory.DB_PATH, config.PATH = (os.path.join(folder, name) for name in ("essai.db", "config.json"))


def refusal(act, *args):
    """Ce que dit la machine quand elle refuse, ou chaîne vide."""
    try:
        act(*args)
    except RuntimeError as exc:
        return str(exc)
    return ""


def on_disk():
    with open(config.PATH, encoding="utf-8") as fh:
        return json.load(fh)


def test_file():
    # la première lecture crée le fichier d'après l'origine
    fresh()
    first = config.current()
    assert on_disk() == first == config.origin() and not config.fault()
    assert [one["name"] for one in config.papers()][:2] == ["Le Monde", "L'Équipe"]
    assert (agent.interval(), agent.per_day()) == (agent.INTERVAL, agent.PER_DAY)

    # l'identifiant vient du nom, une seule fois : renommer ne le change pas
    config.put("papers", dict(PAPER))
    config.put("papers", {**config.papers()[-1], "name": "Le Sémaphore"})
    assert (config.papers()[-1]["id"], config.papers()[-1]["name"]) == ("le_phare", "Le Sémaphore")
    config.put("papers", {**PAPER, "feeds": ["https://autre.example/rss"]})
    assert config.papers()[-1]["id"] == "le_phare_2"
    config.put("filters", {**LIST, "name": "Nouvelle"})
    assert config.filters()[-1]["id"] != "nouvelle", "ce serait l'adresse de la page d'ajout"

    # une mise à jour change l'origine, jamais ce qui est réglé
    config.drop("papers", "rfi")
    config.adjust(interval=7.5, per_day=0, personality="Tu es un phare.")
    before, origin = on_disk(), config.ORIGIN
    config.ORIGIN = os.path.join(tempfile.mkdtemp(), "defaults.json")
    with open(config.ORIGIN, "w", encoding="utf-8") as fh:
        json.dump({"papers": [{**PAPER, "id": "neuf", "name": "Neuf"}], "filters": []}, fh)
    try:
        assert config.current() == before == on_disk()
        config.restore("papers")
        assert [one["name"] for one in config.papers()] == ["Neuf"]
        assert config.filters() == before["filters"] and agent.interval() == 7.5, "le reste tient"
    finally:
        config.ORIGIN = origin
    assert (agent.per_day(), config.setting("personality", "")) == (0, "Tu es un phare.")
    config.adjust(personality=None)
    assert config.setting("personality", "d'origine") == "d'origine" and "personality" not in on_disk()

    # une retouche à la main se voit tout de suite
    data = on_disk()
    data["per_day"] = 9
    with open(config.PATH, "w", encoding="utf-8") as fh:
        json.dump(data, fh)
    assert agent.per_day() == 9


def test_adoption():
    """Les réglages d'avant `config.json` étaient dans la base."""
    fresh()
    memory.adjust(personality="Tu es un puits.", interval=5.0, per_day=3, resting_since=12.0)
    assert (agent.interval(), agent.per_day()) == (5, 3)
    assert config.setting("personality", "") == "Tu es un puits."
    assert memory.setting("interval", 0.0) == 0 and memory.setting("resting_since", 0.0) == 12
    # un fichier copié d'un autre ordinateur garde ce qu'il dit
    config.adjust(interval=8.0)
    memory.adjust(interval=5.0)
    config._seen["adopted"] = None
    assert agent.interval() == 8 and memory.setting("interval", 0.0) == 0


def test_damage():
    """Un fichier abîmé n'est ni suivi ni écrasé."""
    fresh()
    said, console.log = [], lambda line: said.append(line)
    config.adjust(per_day=4)
    good = on_disk()
    # tous de tailles différentes : écrits coup sur coup, ils ont parfois la même date
    for text in ('{\n"papers": [\n', "[]", "{ }", '"mot"', "", json.dumps({**good, "per_day": "mille"}),
                 json.dumps({**good, "position": [52.5, 13.4]}),
                 json.dumps({**good, "papers": [{"id": "x"}]}), json.dumps({**good, "filters": "mots"}),
                 json.dumps({**good, "papers": good["papers"] * 2}),
                 json.dumps({**good, "papers": [{**good["papers"][0], "feeds": ["file:///etc/passwd"]}]})):
        said.clear()
        with open(config.PATH, "w", encoding="utf-8") as fh:
            fh.write(text)
        assert agent.per_day() == 4 and config.papers() == good["papers"], text
        assert config.fault() and len(said) == 1 and "précédente" in said[0], (text, said)
        assert "ne se lit pas" in refusal(lambda: config.adjust(per_day=5)), text
        with open(config.PATH, encoding="utf-8") as fh:
            assert fh.read() == text, "écrasé"
    with open(config.PATH, "w", encoding="utf-8") as fh:
        fh.write('{\n"papers": [\n')
    assert config.fault() == "contenu illisible à la ligne 3", config.fault()

    # au démarrage, il ne reste que l'origine ; on y revient en gardant le fichier à côté
    config._seen.update(stamp=None, data=None)
    assert config.papers() == config.origin()["papers"] and "origine" in said[-1]
    config.restore("filters")
    assert not config.fault() and on_disk() == config.origin()
    with open(config.PATH + ".abime", encoding="utf-8") as fh:
        assert fh.read() == '{\n"papers": [\n'
    console.log = LOG


def test_together():
    """La machine et sa page écrivent en même temps : rien ne se perd."""
    fresh()
    code = ("import sys\nfrom machine import config, memory\nmemory.DB_PATH, config.PATH = sys.argv[1:3]\n"
            "for i in range(15):\n config.put('papers', {'id': '', 'name': f'{sys.argv[3]} {i}', 'scope': "
            "'world', 'minutes': 60, 'on': True, 'feeds': [f'https://{sys.argv[3]}{i}.example/']})")
    both = [subprocess.Popen([sys.executable, "-B", "-c", code, memory.DB_PATH, config.PATH, name],
                             cwd=ROOT) for name in ("a", "b")]
    assert [one.wait(60) for one in both] == [0, 0]
    names = {one["name"] for one in config.papers()}
    assert {f"{name} {i}" for name in "ab" for i in range(15)} <= names and len(names) == 36, names
    assert not os.path.exists(config.PATH + ".tmp")


def test_words():
    def found(word, text):
        key, pattern = config.pattern(word)
        text = config.fold(text)
        # la clé ne fait que gagner du temps : elle ne doit jamais changer la réponse
        assert not pattern.search(text) or key in text, (word, text)
        return bool(key in text and pattern.search(text))

    for word, yes, no in (
            ("guerre", ("La guerre est finie", "GUERRES de clocher", "l'après-guerre"), ("Il guerroie",)),
            ("otage", ("Un otage libéré", "Des otages"), ("Le potager du roi",)),
            ("viol", ("Accusé de viol",), ("Un violon", "Des violettes", "Il viole")),
            ("bombard*", ("Bombardement", "Ils bombardent"), ("Une bombe",)),
            ("*terror*", ("Contre-terrorisme", "Antiterroriste"), ("La terre",)),
            ("décès", ("Un deces", "DÉCÈS"), ("Décidé",)),
            ("cœur", ("Un coeur", "Les CŒURS"), ("Écœurant",)),
            ("garde à vue", ("En  garde à\u00a0vue",), ("garde la vue",)),
            ("l'édito", ("L’édito du jour",), ("Les éditos",)),
            ("direct…", ("DIRECT. La régate", "« Direct » : la régate"), ("Un vol direct", "Directeur")),
            ("… ?", ("Où ?", "Et si « c'était vrai ? »"), ("Où ? Ici",)),
            ("...?", ("Où ?",), ("Ici",)), ("c++", ("Le C++ a 40 ans",), ("C'est tout",)),
            (".*", (), ()), ("50 %", ("Moins 50 %",), ("50",))):
        if word == ".*":
            assert "trop court" in refusal(config.pattern, word)
            continue
        for text in yes:
            assert found(word, text), (word, text)
        for text in no:
            assert not found(word, text), (word, text)
    for word in ("", " ", "*", "…", "a", "a*", "*e*", "…*…", ",", "-"):
        assert "trop court" in refusal(config.pattern, word), word
    assert "étoiles" in refusal(config.pattern, "ab*c*d*e")
    for one in config.origin()["filters"]:
        config.check_filter(one)


def test_refusals():
    others = [{**PAPER, "id": "phare"}]
    good = {**PAPER, "name": "Autre", "feeds": ["https://autre.example/rss"]}
    assert not refusal(config.check_paper, good, others)
    for change, why in (
            ({"name": " "}, "Il faut un nom"), ({"name": "x" * 41}, "40 signes"),
            ({"name": "\U0001f980"}, "ne sait pas écrire"), ({"name": "le PHARE"}, "existe déjà"),
            ({"scope": "lune"}, "local, national"), ({"minutes": 14}, "15 à 1"), ({"minutes": 1441}, "15 à 1"),
            ({"minutes": True}, "15 à 1"), ({"feeds": []}, "Il faut l'adresse"),
            ({"feeds": [f"https://a.example/{i}" for i in range(6)]}, "5 au plus"),
            ({"feeds": PAPER["feeds"]}, "lit déjà"), ({"id": "../x"}, "mal écrit")):
        assert why in refusal(config.check_paper, {**good, **change}, others), change
    for url in ("file:///etc/passwd", "ftp://a.example", "javascript:alert(1)", "https://", "http://a:b/",
                "https://a.example/é", "https://a.example/ b", "https://a.example/\x01", "https://[x",
                "https://a.example/" + "x" * 500, "", None):
        assert "n'est pas une adresse" in refusal(config.check_paper, {**PAPER, "feeds": [url]}), url
    for change, why in (({"where": "ailleurs"}, "partout"), ({"words": ["ab"] * 501}, "500 mots"),
                        ({"off": ["x" * 61]}, "trop long"), ({"off": ["*"]}, "trop court")):
        assert why in refusal(config.check_filter, {**LIST, **change}), change


LOG = console.log


def main():
    for name, test in list(globals().items()):
        if re.match("test_", name):
            test()
    print("config : tout est bon")


if __name__ == "__main__":
    main()
