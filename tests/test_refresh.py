#!/usr/bin/env python3
"""
Contrôle du renouvellement des faits, sans réseau ni modèle, sur un recueil et une Wikipédia faits
pour l'occasion : ce qui entre, ce qui sort, ce qui ne bouge pas, et ce qu'une panne laisse intact.

    python -m tests.test_refresh
"""
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
import urllib.error
from datetime import datetime, timedelta

from machine import ROOT, claim, config, console, facts, llm, memory, refresh, taken

LOG, GET, ASK, REPLACE = console.log, facts._get, llm.ask, os.replace
said, asked, read = [], [], []
wiki = {"articles": {}, "anecdotes": [], "moved": {}, "fault": None}
model = {"grades": {}, "verdicts": {}, "gap": "un nombre", "fault": None}


def fact(text, title, **more):
    return {**more, "text": text, "source": f"Wikipédia, « {title} »",
            "url": f"https://fr.wikipedia.org/wiki/{title.replace(' ', '_')}"}


PHARE = fact("Le phare de Cordouan guide les navires depuis 1611.", "Phare de Cordouan", figure="1611")
LICHEN = fact("On date une vieille pierre à la taille de ses lichens.", "Lichénométrie")
ENCRE = fact("Écrit au citron, un message reste invisible jusqu'à ce qu'on le chauffe.", "Encre invisible")
PASCAL = {"text": "« Le silence éternel de ces espaces infinis m'effraie. »", "source": "Pascal, Pensées",
          "url": "https://fr.wikisource.org/wiki/Pensées"}
HELD = [PHARE, LICHEN, ENCRE, PASCAL]
ARTICLES = {
    "Phare de Cordouan": [10, "Le phare de Cordouan est allumé en 1611, à l'embouchure de la Gironde, pour les navires."],
    "Lichénométrie": [20, "La lichénométrie date une pierre d'après la taille des lichens qui la couvrent."],
    "Encre invisible": [30, "Une encre invisible au citron se révèle quand on chauffe le message, à la bougie."],
    "Chat": [40, "Le chat domestique ne perçoit pas le goût du sucre, faute d'un récepteur fonctionnel."],
    "Grue": [50, "Une grue de bois resta dressée plus de 400 ans sur la tour de la cathédrale."]}
CHAT, GRUE = "Les chats ne perçoivent pas le goût du sucre.", "Une grue resta dressée plus de 400 ans sur une tour."


def page():
    """La page des anecdotes, telle que Wikipédia la rend."""
    return "<ul>" + "\n".join(
        f'<li><figure class="x"><a href="/wiki/Fichier:A.jpg" title="Image"><img src="//a"></a><figcaption>Une image.'
        f"</figcaption></figure>{told}\n<dl><dd><small>présente 3 jours. "
        f'<a href="/wiki/Discussion:X/LSV_{number}" title="x">Discussion</a></small></dd></dl></li>'
        for number, told in wiki["anecdotes"]) + "</ul>"


def bold(text, title):
    """Une anecdote : son premier mot est en gras et mène à l'article."""
    first, _, rest = text.partition(" ")
    return f'<b><a href="/wiki/{title}" title="{title}">{first}</a></b> <i>(photo)</i> {rest}'


def get(url, **query):
    if wiki["fault"] and wiki["fault"][0] in (query["action"], query["prop"]):
        raise wiki["fault"][1]
    if query["action"] == "parse":
        return {"parse": {"text": page()}}
    names = [wiki["moved"].get(name, name) for name in query["titles"].split("|")]
    if query["prop"] == "info":
        return {"query": {
            "redirects": [{"from": old, "to": new} for old, new in wiki["moved"].items()],
            "pages": [{"title": name, "lastrevid": wiki["articles"][name][0]} if name in wiki["articles"]
                      else {"title": name, "missing": True} for name in names]}}
    read.append(names[0])
    return {"query": {"pages": [{"extract": wiki["articles"].get(names[0], [0, ""])[1]}]}}


def ask(form, system, prompt, most, temperature):
    asked.append(form)
    if model["fault"] and model["fault"][0] is form:
        raise model["fault"][1]
    if form is refresh.Grades:
        return form(grades=[{"number": number, "thing": "", "score": score} for number, score in model["grades"].items()])
    told = []
    for number, text in re.findall(r"^FAIT (\d+) : (.*)$", prompt, re.M):
        verdict, quote = next((one for key, one in model["verdicts"].items() if key in text), ("appuyé", None))
        if quote is None:                       # il cite d'ordinaire la première phrase des extraits
            quote = re.search(rf"^EXTRAITS {number} :\n(.*)$", prompt, re.M)[1]
        told.append({"number": number, "quote": quote, "gap": model["gap"] * (verdict == "contredit"), "verdict": verdict})
    return form(verdicts=told)


def fresh(held=HELD, **changes):
    """Une machine neuve, avec ce recueil du début."""
    folder = tempfile.mkdtemp()
    memory.DB_PATH, config.PATH, config.ENV, facts.PATH, facts.ORIGIN, refresh.TOKEN = (
        os.path.join(folder, name) for name in
        ("essai.db", "config.json", ".env", "facts.json", "origine.json", "jeton"))
    for path, data in ((facts.ORIGIN, held), (refresh.TOKEN, "")):
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
    wiki.update(articles={name: list(one) for name, one in ARTICLES.items()}, anecdotes=[], moved={}, fault=None)
    model.update(grades={}, verdicts={}, gap="un nombre", fault=None)
    config.adjust(**changes)
    forget()


def forget():
    for one in (said, asked, read):
        one.clear()


def renew():
    """Un renouvellement complet. Renvoie ce qu'en dit la machine."""
    refresh.run(refresh.start())
    assert not taken(refresh.TOKEN), "le jeton n'est pas rendu"
    return refresh.state()


def texts():
    return [one["text"] for one in facts.collection()]


def test_anecdotes():
    """Une anecdote devient un fait sans rien perdre ni gagner."""
    wiki["anecdotes"] = [
        (7, 'L’<b><a href="/wiki/%C3%8Ele_X" title="Île X">île X</a></b> <i>(image)</i> est plus étendue que le '
            '<a href="/wiki/Lac" title="Lac">lac</a>.<sup class="reference">[1]</sup>'),
        (3, 'Au <abbr title="6ᵉ siècle"><span>VI</span><sup style="font-size:72%">e</sup></abbr> siècle, un <b>moine</b> compte.'),
        (9, '<b><a href="/wiki/Que_sais-je_%3F" title="Que sais-je ?">Une &amp; deux</a></b> collections.')]
    (seven, island), (three, nothing), (nine, series) = refresh._anecdotes(page())
    assert (seven, three, nine) == ("7", "3", "9") and nothing == {}, "sans article, pas de source"
    assert island == {"text": "L’île X est plus étendue que le lac.", "source": "Wikipédia, « Île X »",
                      "url": "https://fr.wikipedia.org/wiki/%C3%8Ele_X"}, island
    assert series["text"] == "Une & deux collections."
    assert refresh._where(series) == ("fr.wikipedia", "Que sais-je ?")
    assert refresh._where(PASCAL) is None and refresh._where(PHARE) == ("fr.wikipedia", "Phare de Cordouan")


def test_sifting():
    """Ce qu'on propose au modèle : ni déjà dit, ni trop long, ni drame, ni mot écarté."""
    fresh()
    wiki["anecdotes"] = [(i, bold(text, "Chat")) for i, text in enumerate((
        "Les lichens datent la taille des vieilles pierres.", "Un " + "très " * 40 + "long texte.",
        "Des soldats jouent aux cartes pendant la guerre.", "Un festin inachevé", "Un ours \U0001f43b danse.",
        "Le quiz du village plaît.", CHAT, "Le goût du sucre, les chats ne le perçoivent pas.", GRUE), 1)]
    fit, last = refresh._fresh("", [one["text"] for one in HELD])
    assert [one["text"] for one in fit] == [CHAT, GRUE] and last == "9", fit
    assert refresh._fresh("7", [])[0][0]["text"].startswith("Le goût"), "seulement depuis la dernière fois"
    assert refresh._fresh("9", []) == ([], "9")
    assert len(refresh._fresh("inconnu", [])[0]) >= 2, "une nouvelle année reprend la page"
    wiki["anecdotes"] = []
    assert refresh._fresh("9", []) == ([], "9"), "une page vide n'arrête rien"


def test_quiet():
    """Rien n'a changé : rien n'est écrit, et la fois suivante ne demande presque rien."""
    fresh()
    now = renew()
    assert now["kind"] == "done" and now["told"] == "4 gardés, 0 corrigé, 0 retiré, 0 ajouté", (now, said)
    assert not os.path.exists(facts.PATH) and facts.collection() == HELD
    assert asked == [refresh.Verdicts] and sorted(read) == ["Encre invisible", "Lichénométrie", "Phare de Cordouan"]
    first = config.renewed()
    assert first and datetime.now() - first < timedelta(minutes=1)

    forget()
    assert renew()["kind"] == "done" and not asked and not read, "aucun article n'a changé"
    # une retouche ailleurs dans l'article se relit, sans déranger le modèle
    wiki["articles"]["Lichénométrie"][0] += 1
    forget()
    renew()
    assert read == ["Lichénométrie"] and not asked
    # un passage qui parle du fait a changé : lui seul est comparé
    wiki["articles"]["Lichénométrie"] = [22, "On date une pierre à la taille de ses lichens, à dix ans près environ."]
    forget()
    renew()
    assert read == ["Lichénométrie"] and asked == [refresh.Verdicts] and not os.path.exists(facts.PATH)


def test_sites():
    """Un fait du Wiktionnaire se relit au Wiktionnaire."""
    word = {"text": "Colophon veut dire « sommet ».", "source": "Wiktionnaire, « colophon »",
            "url": "https://fr.wiktionary.org/wiki/colophon"}
    fresh([*HELD, word])
    wiki["articles"]["colophon"] = [60, "Du grec ancien, colophon veut dire sommet, ou achèvement."]
    now = renew()
    assert now["kind"] == "done" and now["told"].startswith("5 gardés") and "colophon" in read, (now, said)
    assert memory.sources()[word["text"]]["revision"] == 60


def test_verdicts():
    """Ce que devient un fait, selon ce que le modèle en dit et ce que l'article en prouve."""
    new = "Le phare de Cordouan est allumé en 1612."
    for verdict, quote, article, left in (
            ("appuyé", None, None, PHARE["text"]),
            ("absent", "", None, PHARE["text"]),
            ("contredit", "Il date de 1700.", None, PHARE["text"]),              # introuvable dans l'article
            ("contredit", "", None, PHARE["text"]),
            ("contredit", new, f"{new} Il éclaire la Gironde et les navires.", new),
            ("contredit", "Il s'allume en 1612.", "Ce phare guide les navires. Il s'allume en 1612.", None),
            ("contredit", "est allumé en 1612", f"{new} Il éclaire la Gironde et les navires.", None),
            ("contredit", "Il s\u2019allume  en 1612.", "Le phare de Cordouan. Il s'allume en 1612, dit-on.", PHARE["text"])):
        fresh()
        model["verdicts"] = {"Cordouan": (verdict, quote)}
        if article:
            wiki["articles"]["Phare de Cordouan"] = [11, article]
        now = renew()
        assert now["kind"] == "done" and texts() == [*filter(None, [left]), *(one["text"] for one in HELD[1:])], (
            verdict, quote, texts(), said)
        assert os.path.exists(facts.PATH) == (left != PHARE["text"])
        with open(facts.ORIGIN, encoding="utf-8") as fh:
            assert json.load(fh) == HELD, "le recueil du début ne bouge jamais"
    fresh()
    model["verdicts"] = {"Cordouan": ("contredit", new)}
    wiki["articles"]["Phare de Cordouan"] = [11, f"{new} Il éclaire la Gironde et les navires."]
    assert renew()["told"] == "3 gardés, 1 corrigé, 0 retiré, 0 ajouté"
    assert facts.collection()[0] == {"text": new, "source": PHARE["source"], "url": PHARE["url"]}
    assert not any("à vérifier" in line for line in said), said
    # l'ancien texte est encore dans le recueil du début : il n'en revient pas
    model["verdicts"] = {}
    renew()
    assert texts()[0] == new and PHARE["text"] not in texts()
    # un arrondi n'est pas une erreur ; une autre année, si
    for text, quote, same in (("Vers 1500, l'italique sert.", "En 1501, il utilisa l'italique.", True),
                              ("Elle arrivera dans 22 000 ans.", "L'amas est à 22 200 années-lumière.", True),
                              ("Le 20 décembre 1584.", "Du 9 au 20 décembre 1582.", False),
                              ("En 1500, un livre.", "En 1500, un autre livre, puis en 1510.", False),
                              ("Quinze hommes, 5 000 images.", "Il en fit 6 200.", False)):
        assert refresh._rounded(fact(text, "X"), quote) == same, text
    fresh([fact("Le phare de Cordouan guide les navires vers 1600.", "Phare de Cordouan")])
    model["verdicts"] = {"Cordouan": ("contredit", None)}
    assert renew()["told"].startswith("1 gardé, 0 corrigé, 0 retiré"), said
    # une contradiction qui ne dit pas ce qui diffère ne compte pas ; un nombre introuvable se signale
    fresh()
    model.update(verdicts={"Cordouan": ("contredit", new)}, gap=" ")
    wiki["articles"]["Phare de Cordouan"] = [11, f"{new} Il éclaire la Gironde et les navires."]
    assert renew()["kind"] == "done" and texts()[0] == PHARE["text"]
    assert any("à vérifier à la main, son article ne dit pas 1611" in line for line in said), said


def test_new():
    """Un fait nouveau n'entre que si son article l'appuie, phrase à l'appui."""
    for verdict, quote, enters in (("appuyé", None, True), ("appuyé", "Rien de tel.", False), ("absent", "", False),
                                   ("contredit", None, False)):
        fresh()
        wiki["anecdotes"] = [(1, bold(GRUE, "Grue")), (2, bold(CHAT, "Chat"))]
        model.update(grades={1: 7, 2: 8, 9: 10, 0: 10, -1: 10}, verdicts={"sucre": (verdict, quote)})
        renew()
        assert (texts()[-1] == CHAT) == enters and len(texts()) == 4 + enters, (verdict, quote, texts(), said)
        assert GRUE not in texts(), "le modèle ne l'a pas assez bien notée"
    # un nombre que l'article ne donne pas l'écarte, quoi qu'en pense le modèle
    fresh()
    wiki["anecdotes"] = [(1, bold(GRUE.replace("400", "600"), "Grue"))]
    model["grades"] = {1: 10}
    assert renew()["told"].endswith("0 ajouté") and refresh.Grades in asked, said
    # les mieux notées passent devant
    ten = [fact(f"Anecdote {number}.", "Chat") for number in range(10)]
    model["grades"] = {number: number for number in range(1, 11)}
    assert refresh._choose(ten, []) == ten[:6:-1], "à partir de huit"
    model["grades"] = dict.fromkeys(range(1, 11), 9)
    assert refresh._choose(ten, []) == ten[:6], "six au plus"
    model["grades"] = {}
    # la fois suivante, ce qui a déjà été proposé ne l'est plus
    forget()
    renew()
    assert refresh.Grades not in asked
    # il entre avec sa source, et le modèle ne l'a pas écrit
    fresh()
    wiki["anecdotes"] = [(1, bold(CHAT, "Chat"))]
    model["grades"] = {1: 9}
    assert renew()["told"] == "4 gardés, 0 corrigé, 0 retiré, 1 ajouté"
    assert facts.collection()[-1] == fact(CHAT, "Chat")
    assert any(CHAT in line for line in said) and not any("«" in line for line in said), said


def test_limits():
    many = [fact(f"Le fait numéro {i} tient debout.", f"Article {i}") for i in range(8)]
    fresh(many)
    wiki["articles"] = {f"Article {i}": [1, f"Le fait numéro {i} tient couché, et cela se sait depuis toujours."]
                        for i in range(8)}
    model["verdicts"] = {"debout": ("contredit", None)}
    now = renew()
    assert now["kind"] == "failed" and "contredit 8 faits" in now["told"] and facts.collection() == many, now
    assert not os.path.exists(facts.PATH) and config.renewed() is None

    # plein, il perd son plus ancien ajout, jamais un fait du début
    most, refresh.MOST = refresh.MOST, 5
    try:
        fresh()
        for number, text, title in ((1, CHAT, "Chat"), (2, GRUE, "Grue")):
            wiki["anecdotes"].append((number, bold(text, title)))
            model["grades"] = {1: 9}
            assert renew()["kind"] == "done", said
        assert texts() == [*(one["text"] for one in HELD), GRUE], texts()
    finally:
        refresh.MOST = most

    # un fait ajouté à la main à ceux du début rejoint le recueil de cette machine
    with open(facts.ORIGIN, "w", encoding="utf-8") as fh:
        json.dump([*HELD, fact("Le chat dort seize heures par jour.", "Chat")], fh)
    renew()
    assert "Le chat dort seize heures par jour." in texts() and GRUE in texts()


def test_faults():
    """Où que ce soit que cela casse, le recueil, la date et les sauvegardes restent tels quels."""
    fresh()
    wiki["anecdotes"] = [(1, bold(CHAT, "Chat"))]
    model["grades"] = {1: 9}
    renew()
    config.adjust(**{config.RENEWED: "2026-01-02T03:04:05"})
    with open(facts.PATH, "rb") as fh:
        good = fh.read()

    def full(source, target):
        if target == facts.PATH:
            raise OSError(28, "disque plein", target)
        REPLACE(source, target)

    down = urllib.error.HTTPError("", 500, "", None, None)
    for step, fault, why in (
            ("parse", down, "500"), ("info", urllib.error.URLError("x"), "injoignable"), ("extracts", down, "500"),
            (refresh.Grades, RuntimeError("aucune voix n'a répondu"), "aucune voix"),
            (refresh.Verdicts, llm.Fault("lost", "sa réponse est coupée"), "coupée"),
            (refresh.Verdicts, ValueError("x"), "illisible"), ("disque", None, "inaccessible"),
            ("recueil", None, "un fait ne convient pas")):
        wiki["anecdotes"] = [(1, bold(CHAT, "Chat")), (2, bold(GRUE, "Grue"))]
        model["grades"] = {1: 9}
        for article in wiki["articles"].values():
            article[0] += 1
            article[1] += " Et davantage."
        wiki["fault"] = (step, fault) if step in ("parse", "info", "extracts") else None
        model["fault"] = (step, fault) if not isinstance(step, str) else None
        if step == "disque":
            os.replace = full
        elif step == "recueil":
            refresh._choose, choose = lambda *_: [{**fact(GRUE, "Grue"), "de_trop": "x"}], refresh._choose
        try:
            now = renew()
        finally:
            os.replace = REPLACE
            if step == "recueil":
                refresh._choose = choose
        assert now["kind"] == "failed" and why in now["told"], (step, now, said)
        with open(facts.PATH, "rb") as fh:
            assert fh.read() == good, step
        # seul le disque plein survient assez tard pour qu'une sauvegarde soit déjà faite
        assert os.path.exists(facts.PATH + ".1") == (step == "disque"), step
        if step == "disque":
            os.remove(facts.PATH + ".1")
        assert config.renewed() == datetime(2026, 1, 2, 3, 4, 5), step
        assert any("restent tels quels" in line for line in said), said
        assert not refresh.due() and refresh._next() - datetime.now() > timedelta(hours=23), "pas d'acharnement"

    # relancé à la main, il reprend, et l'ancien recueil est gardé à côté
    wiki["fault"] = model["fault"] = None
    assert renew()["kind"] == "done" and GRUE in texts(), said
    with open(facts.PATH + ".1", "rb") as fh:
        assert fh.read() == good
    assert config.renewed() > datetime(2026, 1, 3)

    # un recueil ou une configuration abîmés à la main ne sont pas écrasés
    for path in (facts.PATH, config.PATH):
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("[")
        refresh.run(refresh.start())
        assert refresh._state()["told"] == f"{os.path.basename(path)} ne se lit pas (contenu illisible à la ligne 1)"
        assert facts.collection() == HELD, "ceux du début servent en attendant"
        with open(path, encoding="utf-8") as fh:
            assert fh.read() == "["
        os.remove(path)


def test_patience():
    """Wikimedia dit combien attendre ; une page absente n'est pas une panne passagère."""
    slept, answers = [], []
    pause, refresh.time.sleep = time.sleep, slept.append

    def reply():
        found = answers.pop(0)
        if isinstance(found, Exception):
            raise found
        return found
    try:
        answers[:] = [urllib.error.HTTPError("", 429, "", {"Retry-After": "12"}, None), TimeoutError(), "bien"]
        assert refresh._wiki(reply) == "bien" and slept == [0, 12, 0, 0, 0], slept
        for code, tries in ((404, 1), (429, 3)):
            answers[:] = [urllib.error.HTTPError("", code, "", {}, None) for _ in range(3)]
            try:
                raise AssertionError(refresh._wiki(reply))
            except urllib.error.HTTPError as exc:
                assert exc.code == code and len(answers) == 3 - tries
    finally:
        refresh.time.sleep = pause


def test_schedule():
    """L'échéance se lit sur le disque : ni redémarrage ni coupure n'y changent rien."""
    done, run = [], refresh.run
    refresh.run = lambda token: (done.append(1), os.close(token))
    try:
        fresh()
        assert refresh.due() and refresh.days() == 30, "jamais fait : c'est l'heure"
        for ago, days, on, due in ((1, 30, True, False), (29, 30, True, False), (31, 30, True, True),
                                   (31, 60, True, False), (31, 30, False, False), (-3, 30, True, True)):
            last = (datetime.now() - timedelta(days=ago)).isoformat(timespec="seconds")
            config.adjust(**{config.RENEWED: last, config.RENEW_DAYS: days, config.RENEW: on})
            config._seen.update(stamp=None, data=None)                  # comme après un redémarrage
            assert refresh.due() == due, (ago, days, on)
            done.clear()
            refresh.refresh()
            assert bool(done) == due
        assert refresh.state()["next"] and refresh.state()["last"]
        config.adjust(**{config.RENEW: False})
        assert refresh.state()["next"] is None and not refresh.state()["on"]

        # un fichier d'avant n'a aucun des trois : ils valent ceux du début
        config.adjust(**{config.RENEW: None, config.RENEW_DAYS: None, config.RENEWED: None})
        assert not {config.RENEW, config.RENEW_DAYS, config.RENEWED} & set(config.current())
        assert refresh.due() and refresh.state()["on"] and refresh.state()["days"] == 30
        # une date écrite à la main, avec ou sans fuseau
        for text in ("2026-01-02", "2026-01-02T03:04:05+00:00"):
            config.adjust(**{config.RENEWED: text})
            assert refresh.due() and config.renewed().year == 2026 and not config.fault()

        # après une panne, demain ; interrompu, de même, et cela se voit
        memory.adjust(facts_refresh=json.dumps({"kind": "failed", "at": time.time() - 90000, "told": "x"}))
        assert refresh.due()
        memory.adjust(facts_refresh=json.dumps({"kind": "began", "at": time.time(), "told": ""}))
        assert not refresh.due() and "interrompu" in refresh.state()["told"]
    finally:
        refresh.run = run


def test_alone():
    """Un seul à la fois, même entre programmes ; un programme tué ne bloque personne."""
    fresh()
    token = refresh.start()
    assert token is not None and refresh.start() is None and refresh.state()["kind"] == "running"
    refresh.refresh()
    assert not asked and not read, "l'automatique ne passe pas outre"
    os.close(token)

    # deux programmes partent ensemble : un seul travaille
    code = ("import sys, time\nfrom machine import refresh\nrefresh.TOKEN = sys.argv[1]\n"
            "print('prêt', flush=True)\nsys.stdin.readline()\ntoken = refresh.start()\n"
            "print('pris' if token is not None else 'refusé', flush=True)\ntime.sleep(60 if token is not None else 0)")
    both = [subprocess.Popen([sys.executable, "-B", "-c", code, refresh.TOKEN], cwd=ROOT, text=True,
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE) for _ in range(2)]
    try:
        assert [one.stdout.readline() for one in both] == ["prêt\n"] * 2
        for one in both:
            one.stdin.write("\n")
            one.stdin.flush()
        told = [one.stdout.readline().strip() for one in both]
        assert sorted(told) == ["pris", "refusé"], told
        assert refresh.start() is None and refresh.state()["kind"] == "running"
        # tué net au milieu du travail
        holder = both[told.index("pris")]
        holder.send_signal(signal.SIGKILL)
        holder.wait(10)
        assert renew()["kind"] == "done", said
    finally:
        for one in both:
            one.kill()
            one.wait(10)
            one.stdin.close()
            one.stdout.close()
    assert claim(refresh.TOKEN) is not None


def main():
    refresh.PAUSE = refresh.RETRY = 0
    facts._get, llm.ask, console.log = get, ask, lambda line: said.append(str(line))
    try:
        for name, test in list(globals().items()):
            if re.match("test_", name):
                test()
    finally:
        facts._get, llm.ask, console.log = GET, ASK, LOG
    print("renouvellement : tout est bon")


if __name__ == "__main__":
    main()
