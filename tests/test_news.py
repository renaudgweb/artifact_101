#!/usr/bin/env python3
"""
Contrôle des nouvelles, sans réseau, sur une mémoire vide et des journaux inventés : ce
qu'on lit d'un flux, ce qu'on en garde quand tout tombe en panne, et ce qu'on en choisit.

    python -m tests.test_news
"""
import os
import re
import tempfile
import threading
import time
import urllib.error
from datetime import datetime, timedelta
from email.message import Message
from email.utils import format_datetime

from machine import config, console, facts, memory, news

SUBJECTS = """\
jardinier potager courge|bibliothèque romans prêtés|fromager meule affinage
|patinoire glace réouverture|chorale répétition cantique|horloger pendule clocher
|apiculteur ruches tilleul|menuisier escalier chêne|orchestre violon tournée
|astronome comète télescope|boulanger levain fournil|théâtre marionnettes rideau
|pêcheur truite rivière|imprimeur affiches plomb|randonnée sentier balisage
|musée tapisserie restauration|tramway rails quartier|vigneron vendange coteau
|cirque chapiteau acrobate|potière argile tournage|libraire vitrine encre
|funambule corde place|grimpeur falaise mousqueton|coiffeur peigne miroir""".replace("\n", "").split("|")


def feed(*items):
    """Un flux RSS : chaque nouvelle est un dictionnaire {balise: contenu}."""
    told = "".join("<item>" + "".join(f"<{tag}>{text}</{tag}>" for tag, text in item.items())
                   + "</item>" for item in items)
    return f'<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel>{told}</channel></rss>'.encode()


def story(title, link="https://a.example/1", hours=1, **more):
    when = datetime.now().astimezone() - timedelta(hours=hours)
    return {"title": title, "link": link, "pubDate": format_datetime(when), **more}


def paper(name, scope="nation", minutes=60, *more):
    return {"id": name.lower(), "name": name, "scope": scope, "minutes": minutes, "on": True,
            "feeds": [f"https://{name}.example/rss", *more]}


def fresh_memory():
    folder = tempfile.mkdtemp()
    memory.DB_PATH, config.PATH = (os.path.join(folder, name) for name in ("essai.db", "config.json"))


def test_reading():
    def titles(*items):
        return [item["title"] for item in news._parse(feed(*items))]

    def told(item):
        """Le mot d'origine qui écarte cette nouvelle, ou None."""
        cause = facts.refused(news._parse(feed(item))[0], config.origin()["filters"])
        return cause and cause[1]

    item, = news._parse(feed(story(
        "Le phare  d&amp;#39;Ouest\n rallumé", description="<![CDATA[<img src='x'/><p>Il&amp;nbsp;était <b>éteint</b>.</p>]]>")))
    assert item["title"] == "Le phare d'Ouest rallumé.", item
    assert item["summary"] == "Il était éteint.", item
    age = datetime.now() - datetime.fromisoformat(item["published"])
    assert timedelta(minutes=59) < age < timedelta(minutes=61), item

    # l'heure du journal devient celle de la machine ; sans date, on n'en invente pas
    dated = news._parse(feed({"title": "Un pont", "link": "https://a.example", "pubDate":
                              "Thu, 24 Dec 2026 05:00:00 GMT"},
                             {"title": "Un puits", "link": "https://b.example"}))
    assert datetime.fromisoformat(dated[0]["published"]).astimezone().timestamp() == 1798088400, dated
    assert dated[1]["published"] is None and dated[1]["summary"] == ""

    # des « & » nus et des caractères interdits, comme il en arrive
    broken = feed(story("Un quai", "https://a.example/?a=1&b=2"), story("Une « digue »\x02", "https://b.example"))
    assert [(item["title"], item["url"]) for item in news._parse(broken)] == [
        ("Un quai.", "https://a.example/?a=1&b=2"), ("Une « digue »", "https://b.example")]
    for bad in (b"<html><body>maintenance</body></html>", b"<rss><channel>", b"",
                b'<!DOCTYPE r [<!ENTITY a "b">]><rss>&a;</rss>'):
        try:
            news._parse(bad)
        except ValueError as exc:
            assert console.why(exc) == "contenu illisible", exc
        else:
            raise AssertionError(bad)

    # ce qui ne tient pas sur une fiche, les liens douteux et le futur ne se gardent pas
    assert titles(story("x" * 141), story("Un signe \U0001f980"), story("Un piège", "javascript:alert(1)"),
                  story("Demain", hours=-2), story("Une porte")) == ["Une porte."]
    # le reste se garde, et ce sont les mots écartés qui trient : drames, questions, directs
    for title, word in (
            ("Un attentat déjoué", "attentat"), ("Trois morts sur la route", "mort*"),
            ("Il tue son voisin", "tue*"), ("Faut-il ranger la mer ?", "… ?"),
            ("EN DIRECT - La régate", "en direct…"), ("Vidéo : la régate", "vidéo…"),
            ("Une carte à gagner", "à gagner"), ("La fin de la trêve", "trêve"), ("Elle reste introuvable", "reste introuvable"),
            ("Frappe russe sur un port", "frappe…"), ("Le port visé par une frappe", "une frappe"),
            ("Deux chefs ont encore frappé", None), ("Un violon retrouvé", None), ("Des violettes au musée", None), ("Un pendant de lustre", None),
            ("Le potager du château", None), ("Une ligne directe", None)):
        assert told(story(title)) == word, (title, told(story(title)))
    assert told(story("La porte", category="Faits divers - Justice")) == "justice"
    assert told(story("Un toit", description="Il dormait. " * 30 + "Un incendie l'a détruit.")) == "incend*"
    assert told(story("Un toit", description="En direct du toit, un quiz ?")) is None, "le titre seul compte"


def test_peek():
    """Essayer un flux dit ce qu'on y lit, ou ce qui cloche, et ne garde rien."""
    fresh_memory()
    page = (b'<html><head><link rel="alternate" href="/fil.xml?a=1&amp;b=2" type="application/rss+xml">'
            b'<link rel=alternate type=application/rss+xml href=https://b.example/rss>'
            b'<link type="application/rss+xml" href="javascript:alert(1)"><link rel="icon" href="/i"></head>')
    answers = {"a": (feed(story("Une digue"), story("x" * 200)), None, None), "b": (page, None, None),
               "c": urllib.error.HTTPError("", 404, "", Message(), None), "d": (feed(), None, None),
               "e": (b"<link" * 300_000, None, None), "f": UnicodeError("label too long")}

    def fetch(url, *_):
        if isinstance(answers[url[8]], Exception):
            raise answers[url[8]]
        return answers[url[8]]
    real, news._fetch = news._fetch, fetch
    start = time.time()
    seen = news.peek([f"https://{name}.example/x/" for name in answers])
    news._fetch = real
    assert time.time() - start < 5
    assert [one["fault"] for one in seen] == [
        "", "ce n'est pas un flux RSS", "le serveur a répondu 404, introuvable", "ce flux est vide",
        "ce n'est pas un flux RSS", "ce n'est pas un flux RSS"], seen
    assert (seen[0]["read"], [item["title"] for item in seen[0]["items"]]) == (2, ["Une digue."])
    assert seen[1]["feeds"] == ["https://b.example/fil.xml?a=1&b=2", "https://b.example/rss"], seen[1]
    assert not memory.news() and not memory.feeds()


def test_outages():
    """Un journal en panne n'emporte ni les autres ni ce qu'on savait déjà."""
    fresh_memory()
    said, asked, answers = [], [], {}
    config.papers, console.log = lambda: papers, said.append
    papers = [paper("Un"), paper("Deux", minutes=180), paper("Trois")]
    clock = [time.time()]
    news.time = type("Horloge", (), {"time": staticmethod(lambda: clock[0])})

    def fetch(url, etag=None, modified=None):
        name = url[8:].partition(".")[0]
        asked.append((name, etag, modified))
        if isinstance(answers[name], Exception):
            raise answers[name]
        return answers[name]
    news._fetch = fetch

    def look(minutes=0):
        """Laisse passer le temps, relit, et dit qui a été interrogé."""
        clock[0] += minutes * 60
        asked.clear()
        news.refresh()
        return sorted(name for name, *_ in asked)

    def kept():
        return sorted(row["title"] for row in memory.news())

    refused = urllib.error.HTTPError("", 503, "", Message(), None)
    answers.update(Un=(feed(story("Une digue", "https://a.example/1")), '"v1"', "lundi"), Deux=refused,
                   Trois=(b"<html/>", None, None))
    assert look() == ["Deux", "Trois", "Un"] and kept() == ["Une digue."]
    assert said == ["pas de nouvelles (le serveur a répondu 503, indisponible) : Deux",
                    "pas de nouvelles (contenu illisible) : Trois"], said
    assert look() == look(5) == [], "rien ne se redemande avant l'heure"

    # le refus répété espace les essais, sans remplir le journal
    said.clear()
    assert look(16) == ["Deux", "Trois"] and look(21) == []
    assert look(20) == ["Deux", "Trois", "Un"], "le deuxième refus a coûté le double"
    refused.headers["Retry-After"] = "36000"
    look(90)
    assert memory.feeds()["https://Deux.example/rss"]["due"] - clock[0] == 36000 and not said

    # rien de neuf : le serveur le dit, on garde tout
    answers["Un"] = (None, '"v1"', "lundi")
    look(61)
    assert ("Un", '"v1"', "lundi") in asked and kept() == ["Une digue."]

    # réseau coupé : tout reste, et l'on repart dix minutes après son retour
    for name in answers:
        answers[name] = urllib.error.URLError("réseau coupé")
    for _ in range(20):
        look(30)
    assert kept() == ["Une digue."] and look(11) == ["Deux", "Trois", "Un"], kept()
    assert len(said) == 1 and "injoignable" in said[0], said
    for name in answers:
        answers[name] = (feed(story(f"Retour {name}", f"https://{name}.example/2")), None, None)
    look(11)
    assert kept() == ["Retour Deux.", "Retour Trois.", "Retour Un.", "Une digue."], kept()
    assert {row["failures"] for row in memory.feeds().values()} == {0}
    assert look(61) == ["Trois", "Un"], "chaque journal a son rythme"

    # l'horloge d'un Raspberry Pi peut reculer : on n'attend pas qu'elle rattrape
    clock[0] -= 90 * 86400
    assert look() == ["Deux", "Trois", "Un"]

    # deux programmes demandent en même temps : un seul obtient le flux
    won, later = [], clock[0] + 86400 / 2
    threads = [threading.Thread(target=lambda: won.extend(memory.claim_feeds(["x"], later, later + 60)))
               for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert won == ["x"], won

    # un titre corrigé remplace l'ancien, et la place est comptée
    memory.keep_news("un", [{"url": "https://a.example/1", "title": "Un barrage.", "summary": "",
                             "rubrics": "", "published": None}], 60)
    assert "Un barrage." in kept() and "Une digue." not in kept()
    memory.keep_news("un", [{"url": f"https://n.example/{i}", "title": f"n{i}", "summary": "",
                             "rubrics": "", "published": None} for i in range(80)], 60)
    mine = [row["title"] for row in memory.news() if row["paper"] == "un"]
    assert mine == [f"n{i}" for i in range(60)], mine

    # un journal peut avoir plusieurs flux ; en pause, on ne lui demande rien
    answers["Mer"] = (feed(story("Une marée", "https://mer.example/1")), None, None)
    papers[:] = [paper("Un", "nation", 60, "https://Mer.example/rss"), {**paper("Deux"), "on": False}]
    assert look(24 * 60) == ["Mer", "Un"]
    assert [row["paper"] for row in memory.news() if row["title"] == "Une marée."] == ["un"]

    # ce qui n'est plus lu s'oublie, le reste demeure
    memory.forget_news(["un"], ["https://Un.example/rss"])
    assert {row["paper"] for row in memory.news()} == {"un"}
    assert list(memory.feeds()) == ["https://Un.example/rss"]
    config.papers = REAL_PAPERS


def test_choice():
    """Une nouvelle sur deux vient de la région, et personne ne raconte deux fois."""
    fresh_memory()
    papers = [paper("Clocher", "local"), paper("Vallée", "local"), paper("Pays"), paper("Monde", "world")]
    config.papers = lambda: papers
    assert facts.headlines(5) == []

    now = datetime.now()

    def keep(name, titles, days=0, dated=True):
        memory.keep_news(name.lower(), [
            {"url": f"https://{name}.example/{title}", "title": title, "summary": "Un résumé.",
             "rubrics": "Culture", "published":
             (now - timedelta(days=days, minutes=i)).isoformat(timespec="seconds") if dated else None}
            for i, title in enumerate(titles)], 60)
    for i, one in enumerate(papers):
        keep(one["name"], SUBJECTS[6 * i:6 * i + 6], dated=one["name"] != "Vallée")
    scopes = {one["name"]: one["scope"] for one in papers}
    for _ in range(20):
        told = facts.headlines(8)
        near = [scopes[fact["source"].partition(",")[0]] for fact in told]
        assert (near.count("local"), near.count("nation"), near.count("world")) == (4, 2, 2), near
    assert set(told[0]) == {"text", "source", "url", "summary"}
    assert len(facts.headlines(99)) == 24, "tout finit par sortir, une seule fois"
    for fact in facts.headlines(99):
        assert re.fullmatch(r"\w+, (lu le )?\d+(er)? \w+ à \d+ h \d\d", fact["source"]), fact
        assert ("lu le" in fact["source"]) == fact["source"].startswith("Vallée"), fact

    # un mot écarté agit tout de suite sur ce qui est déjà gardé, et sa pause aussi
    config.put("filters", {"id": "", "name": "Les plantes", "where": "title", "on": True,
                           "words": ["courge"], "off": ["romans"]})
    assert len(facts.headlines(99)) == 23
    config.put("filters", {**config.filters()[-1], "where": "all", "words": ["cultur*"]})
    assert facts.headlines(99) == []
    config.put("filters", {**config.filters()[-1], "on": False})
    assert len(facts.headlines(99)) == 24
    assert {word: len(ranks) for word, ranks in facts.sift(memory.news(), config.filters()[-1]).items()
            } == {"cultur*": 24, "romans": 1}
    # de même pour un journal en pause ou renommé
    papers[0].update(on=False)
    assert len(facts.headlines(99)) == 18
    papers[0].update(on=True, name="Beffroi")
    assert sum(fact["source"].startswith("Beffroi, ") for fact in facts.headlines(99)) == 6
    papers[0].update(name="Clocher")

    # la même histoire ailleurs, ou déjà imprimée, ne revient pas
    keep("Monde", ["Le jardinier et son potager : une courge énorme"])
    told = [fact["text"] for fact in facts.headlines(99)]
    assert sum("courge" in text for text in told) == 1 and len(told) == 24, told
    assert not any("courge" in fact["text"] for fact in facts.headlines(99, {"Potager : la courge du jardinier"}))

    # un journal muet depuis longtemps s'efface ; si tous le sont, faute de réseau, ils restent
    fresh_memory()
    keep("Pays", SUBJECTS[:3], days=30)
    assert len(facts.headlines(9)) == 3
    keep("Monde", SUBJECTS[3:6])
    assert {fact["source"].partition(",")[0] for fact in facts.headlines(9)} == {"Monde"}

    # un résumé qui répète le titre n'apprend rien ; un long se coupe
    fresh_memory()
    memory.keep_news("pays", [{"url": f"https://a.example/{i}", "title": title, "summary": summary,
                               "rubrics": "", "published": None} for i, (title, summary) in enumerate((
                                   ("Un phare.", "Un phare s'allume."), ("Une grue.", "Un mot " * 90)))], 60)
    told = {fact["text"]: fact["summary"] for fact in facts.headlines(9)}
    assert told["Un phare."] == "" and 200 < len(told["Une grue."]) <= 220, told
    config.papers = REAL_PAPERS


REAL_PAPERS = config.papers


def main():
    for name, test in list(globals().items()):
        if re.match("test_", name):
            test()
    print("news : tout est bon")


if __name__ == "__main__":
    main()
