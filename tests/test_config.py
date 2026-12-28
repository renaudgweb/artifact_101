#!/usr/bin/env python3
"""
Contrôle des réglages, sur un fichier fait pour l'occasion : ce qui le crée, ce qui le garde,
ce qu'il refuse, comment on y revient, où sont les secrets, et ce que reconnaît un mot écarté.

    python -m tests.test_config
"""
import json
import os
import re
import stat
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
    memory.DB_PATH, config.PATH, config.ENV = (
        os.path.join(folder, name) for name in ("essai.db", "config.json", ".env"))


def by_hand(**changes):
    """Retouche le fichier sans passer par le programme. None retire une entrée."""
    data = {name: value for name, value in {**on_disk(), **changes}.items() if value is not None}
    with open(config.PATH, "w", encoding="utf-8") as fh:
        json.dump(data, fh)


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

    # le renouvellement des faits : réglé d'avance, sous les noms publiés dans le README
    assert [first[name] for name in ("FACTS_REFRESH_ENABLED", "FACTS_REFRESH_INTERVAL_DAYS", "FACTS_LAST_REFRESH")
            ] == [True, 30, None] and config.renewed() is None
    by_hand(FACTS_REFRESH_ENABLED=None, FACTS_REFRESH_INTERVAL_DAYS=None, FACTS_LAST_REFRESH=None)
    assert "FACTS_REFRESH_ENABLED" not in on_disk() and not config.fault(), "un fichier d'avant se lit tel quel"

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
    by_hand(per_day=9)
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
                 json.dumps({**good, "FACTS_REFRESH_ENABLED": "oui"}), json.dumps({**good, "FACTS_REFRESH_ENABLED": 1}),
                 json.dumps({**good, "FACTS_REFRESH_INTERVAL_DAYS": 0}),
                 json.dumps({**good, "FACTS_REFRESH_INTERVAL_DAYS": True}),
                 json.dumps({**good, "FACTS_REFRESH_INTERVAL_DAYS": 30.5}),
                 json.dumps({**good, "FACTS_LAST_REFRESH": "hier"}), json.dumps({**good, "FACTS_LAST_REFRESH": 1767000000}),
                 json.dumps({**good, "papers": [{"id": "x"}]}), json.dumps({**good, "filters": "mots"}),
                 json.dumps({**good, "papers": good["papers"] * 2}),
                 json.dumps({**good, "llm": good["llm"] * 2}), json.dumps({**good, "llm": {"id": "mistral"}}),
                 json.dumps({**good, "llm": [{"id": "mistral", "on": True, "model": "un modèle"}]}),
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


def test_voices():
    """Les fournisseurs de modèles : Mistral seul au début, et un fichier d'avant marche tel quel."""
    def told():
        return [(one["id"], one["on"], one["model"], one["decider"]) for one in config.voices()]

    fresh()
    first = told()
    assert first[0] == ("mistral", True, "ministral-14b-latest", "")
    assert [one[0] for one in first] == ["mistral", "openai", "anthropic", "gemini", "openrouter"]
    assert not any(one[1] or one[2] for one in first[1:]), "rien d'autre ne s'allume tout seul"

    by_hand(llm=None, per_day=9)
    before = on_disk()
    assert "llm" not in before and told() == first and agent.per_day() == 9 and not config.fault()
    assert on_disk() == before, "lire n'écrit rien"
    config.adjust(llm=config.voices())
    assert on_disk() == {**before, "llm": config.voices()}

    # l'ordre du fichier fait la priorité ; ce que le programme ne connaît pas encore y reste
    by_hand(llm=[{"id": "futur", "on": False, "model": "x", "neuf": 1},
                 {"id": "openai", "on": True, "model": "gpt-x"}, {"id": "mistral", "on": False, "model": ""}])
    assert told()[:3] == [("futur", False, "x", ""), ("openai", True, "gpt-x", ""), ("mistral", False, "", "")]
    assert config.voices()[0]["neuf"] == 1
    assert told()[3:] == [(name, False, "", "") for name in ("anthropic", "gemini", "openrouter")]

    for change in ({"model": "un modèle"}, {"model": "x" * 201}, {"decider": "a\nb"}, {"decider": "<b>"},
                   {"id": "../x"}, {"id": ""}):
        assert "un modèle" in refusal(config.check_voice, {"id": "x", **change}) or "mal écrit" in refusal(
            config.check_voice, {"id": "x", **change}), change
    for model in ("ministral-14b-latest", "~auto/x", "openai/gpt-6.2:free", "models/a@001"):
        assert not refusal(config.check_voice, {"id": "x", "model": model}), model
    for text in ("", "45.4,4.4", "-33.9,151.2"):
        assert not refusal(config.check_position, text), text
    for text in ("45.4", "91,0", "0,181", "nan,0", "a,b", "1,2,3", "45,4,4,4"):
        assert "Une position" in refusal(config.check_position, text), text


def test_copies():
    """Avant chaque changement, la version en place est gardée. On y revient, et on se ravise."""
    fresh()
    assert config.copies() == [] and config.current()
    for count in range(1, 14):
        config.adjust(per_day=count)
        # sans attendre, deux versions auraient la même date sur un disque peu précis
        os.utime(config.PATH, (count, count))
    assert [data["per_day"] for _, data in config.copies()] == list(range(12, 2, -1)), "les dix dernières"
    assert not os.path.exists(f"{config.PATH}.11")
    before = config.copies()
    config.adjust(per_day=13)
    assert config.copies() == before, "ne rien changer ne garde rien"

    stamp = next(stamp for stamp, data in before if data["per_day"] == 5)
    config.go_back(stamp)
    assert agent.per_day() == 5 and config.copies()[0][1]["per_day"] == 13, "on peut se raviser"
    config.go_back(config.copies()[0][0])
    assert agent.per_day() == 13
    assert "n'est plus là" in refusal(config.go_back, 123)

    # une copie abîmée ne se propose pas ; un fichier abîmé, lui, revient par là, et reste à côté
    with open(config.PATH + ".2", "w", encoding="utf-8") as fh:
        fh.write("{")
    assert len(config.copies()) == 9
    said, console.log = [], lambda line: said.append(line)
    with open(config.PATH, "w", encoding="utf-8") as fh:
        fh.write("[")
    assert config.fault()
    config.go_back(config.copies()[0][0])
    console.log = LOG
    assert not config.fault() and agent.per_day() == 5 and len(config.copies()) == 9
    with open(config.PATH + ".abime", encoding="utf-8") as fh:
        assert fh.read() == "["

    # revenir en arrière ne fait pas oublier que les faits ont été renouvelés depuis
    config.adjust(FACTS_LAST_REFRESH="2026-12-28T10:00:00", FACTS_REFRESH_INTERVAL_DAYS=7)
    config.go_back(config.copies()[0][0])
    assert on_disk()["FACTS_REFRESH_INTERVAL_DAYS"] == 30 and agent.per_day() == 5
    assert on_disk()["FACTS_LAST_REFRESH"] == "2026-12-28T10:00:00"


def test_unknown():
    """Ce que le programme ne connaît pas se garde, se montre, et se change sans rien créer."""
    fresh()
    config.current()
    extra = {"lampe": {"allumée": True, "force": 0.5, "couleurs": ["noir"], "vide": {}}, "note": None}
    by_hand(lampe=extra["lampe"], cle_api="sk-0123456789", liste=[{"token": "secret"}], motif="sk-0123456789",
            reseau={"mot_de_passe": "sesame"}, clavier="azerty", llm=[{"id": "openai", "on": False, "key": "k"}])
    assert dict(config.others()) == {
        ("lampe", "allumée"): True, ("lampe", "force"): 0.5, ("lampe", "couleurs"): ["noir"],
        ("lampe", "vide"): {}, ("clavier",): "azerty"}
    assert sorted(config.misplaced()) == ["cle_api", "liste", "llm", "motif", "reseau.mot_de_passe"]

    before = on_disk()
    config.adjust(per_day=2)
    config.put("papers", dict(PAPER))
    config.restore("papers")
    assert on_disk() == {**before, "per_day": 2}, "un réglage n'en efface pas un autre"
    config.amend({("lampe", "force"): 0.8, ("clavier",): "bépo"})
    assert on_disk()["lampe"] == {**extra["lampe"], "force": 0.8} and on_disk()["clavier"] == "bépo"
    for path in (("lampe", "absent"), ("absent",), ("clavier", "x"), ("absent", "x")):
        assert "n'est plus dans le fichier" in refusal(config.amend, {path: 1}), path


def test_secrets():
    """Les clés sont dans `.env`, relu à chaque fois, et ces fichiers ne regardent que leur propriétaire."""
    fresh()
    os.environ.pop("ESSAI", None)
    assert config.secret("ESSAI") == ""
    with open(config.ENV, "w", encoding="utf-8") as fh:
        fh.write("ESSAI=' a$b '\nAUTRE=\n")
    assert (config.secret("ESSAI"), config.secret("AUTRE")) == ("a$b", "")
    os.environ["ESSAI"] = "terminal"
    assert config.secret("ESSAI") == "terminal"
    del os.environ["ESSAI"]

    config.adjust(per_day=2)
    paths = [config.ENV, config.PATH, config.PATH + ".1"]
    assert [stat.S_IMODE(os.stat(path).st_mode) for path in paths[1:]] == [0o600, 0o600]
    for path in paths:
        os.chmod(path, 0o644)
    said, console.log = [], lambda line: said.append(line)
    config.private()
    config.private()
    console.log = LOG
    assert [stat.S_IMODE(os.stat(path).st_mode) for path in paths] == [0o600] * 3 and len(said) == 3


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
