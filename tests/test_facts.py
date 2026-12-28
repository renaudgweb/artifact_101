#!/usr/bin/env python3
"""
Contrôle de ce que la fiche affirme, sans réseau ni Mistral.

La règle du jeu imprimée sur chaque fiche est une promesse : ce qui penche est vrai.
On vérifie donc que rien d'inventé ne peut y entrer, et que les faits tirés de
Wikipédia et du Wiktionnaire sont lus sans contresens.

    python -m tests.test_facts
"""
import json
import os
import re
import tempfile
import urllib.error
from datetime import datetime
from unicodedata import normalize

from machine import config, facts, memory, news
from machine.generator import Artifact, Passage, _listing

CONTEXT = {
    "heure": "22:20", "ciel": "nuages épars", "température_dehors": "-3 °C",
    "vent": "41 km/h", "pression": "1016 hPa", "lever_du_soleil": "08:16",   # Berlin
    "coucher_du_soleil": "15:55", "lune": "pleine lune, éclairée à 99 %",
    "température_de_ton_processeur": "44 °C (normale de 35 à 65, surchauffe à 80)",
}


def test_collection():
    known = facts.origin()
    facts.check(known)
    good = known[0]
    for flaw, why in ((dict(good, text="x" * 140 + "."), "trop long"), (dict(good, text="Sans point"), "inachevé"),
                      (dict(good, text=""), "trop long"), (dict(good, url="http://a"), "source"),
                      (dict(good, source=""), "source"), (dict(good, text="Un crabe \U0001f980."), "écrire"),
                      (dict(good, neuf="x"), "forme"), (dict(good, figure=12), "forme"), ("mot", "forme"),
                      ({"text": "Un crabe."}, "forme")):
        assert why in facts.flaw(flaw), flaw
    for wrong in ([], {}, None, known + [good], known + [dict(good, text="Sans point")]):
        try:
            facts.check(wrong)
        except RuntimeError:
            continue
        raise AssertionError(f"accepté : {str(wrong)[-80:]}")

    # ceux du début servent tant que cette machine n'a pas les siens
    facts.PATH = os.path.join(tempfile.mkdtemp(), "facts.json")
    assert facts.collection() == known
    with open(facts.PATH, "w", encoding="utf-8") as fh:
        json.dump([good], fh)
    assert facts.collection() == [good] and facts.origin() == known
    os.remove(facts.PATH)

    # une note se vante de compter ses propres e
    perec = next(fact["text"] for fact in known if "vingt" in fact["text"] and "Perec" in fact["text"])
    assert sum(normalize("NFD", c)[0] == "e" for c in perec.lower()) == 20, perec


def test_instant():
    said = {clock: facts.sun(dict(CONTEXT, heure=clock)) for clock in ("06:40", "15:00", "22:20")}
    assert said == {"06:40": "le soleil se lève dans 1 h 36.",
                    "15:00": "encore 55 min de jour.",
                    "22:20": "soleil couché depuis 6 h 25."}, said
    assert facts.sun({"heure": "22:20"}) == ""

    seen = {fact["figure"]: fact["text"] for fact in facts.measured(CONTEXT)}
    assert "vent frais" in seen["41 km/h"] and "nuages épars" in seen["-3 °C"], seen
    assert "pleine lune" in seen["99 %"], seen
    assert {"7 h 39", "44 °C", "1016 hPa", "9 h 30"} <= set(seen), seen
    for speed, force in ((0, 0), (1, 1), (5, 1), (6, 2), (117, 11), (118, 12), (300, 12)):
        text = facts.measured({"heure": "00:00", "vent": f"{speed} km/h"})[0]["text"]
        assert f"Force {force}," in text, (speed, text)
    # sans aucun sens, il reste l'heure
    assert [fact["figure"] for fact in facts.measured({"heure": "12:00"})] == ["5 h 00"]


def test_reading():
    kept = facts._wonders([
        {"year": 1979, "text": "premier vol de la fusée européenne Ariane."},
        {"year": 1979, "text": "découverte d'une autre chose la même année"},
        {"year": 1800, "text": "premier attentat contre un consul, rue Saint-Nicaise"},
        {"year": 1914, "text": "première trêve de Noël dans les tranchées de la guerre"},
        {"year": 1968, "text": "lancement"},                       # trop court
        {"year": 1900, "text": "réunion d'un conseil municipal ordinaire"},
        {"text": "invention sans date, donc invérifiable ici"}])
    assert kept == {1979: "premier vol de la fusée européenne Ariane"}, kept

    day = ("Le 24 décembre est le 358e jour de l'année du calendrier grégorien.\nC'était "
           "généralement le 4e jour du mois de nivôse dans le calendrier républicain "
           "français, officiellement dénommé jour du soufre.")
    assert facts._republican(day) == "du soufre"
    assert facts._republican("Le 30 février n'existe pas.") is None

    def origin(line):
        return facts._origin(f"== Latin ==\n\n== Français ==\n\n=== Étymologie ===\n{line}\n\n"
                             "=== Nom commun ===\n")
    for line, read in (
            ("(1080) Du latin alba (« blanche »).", ", 1080 : du latin alba (« blanche »)."),
            ("(XIe siècle) De l'ancien français encre. Le reste est discuté.",
             ", XIe siècle : de l'ancien français encre."),
            ("(1re moitié du XII siècle) Du latin folium.", " : du latin folium."),
            ("(Nom commun) (Date à préciser) Du latin linea.", " : du latin linea."),
            ("Étymologie manquante ou incomplète.", None), ("", None)):
        assert origin(line) == read, (line, origin(line))
    long = origin("Du latin " + "très ancien, " * 40)
    assert len(long) < 140 and long.endswith("ancien."), long
    assert facts._origin("== Anglais ==\n\n=== Étymologie ===\nDu latin x.") is None


def test_choice():
    """Sans réseau, il reste de quoi écrire ; le déjà-dit ne revient pas."""
    def offline(*_, **__):
        raise urllib.error.URLError("réseau coupé")

    folder = tempfile.mkdtemp()
    memory.DB_PATH, config.PATH = (os.path.join(folder, name) for name in ("essai.db", "config.json"))
    news.refresh = lambda: None
    online, facts._get = facts._get, offline
    try:
        told = facts.gather(CONTEXT)
        assert len(told) >= 10 and all(f["text"] and f["source"] for f in told), told
        assert facts.senses.attempt("l'étymologie", lambda: facts.etymology("encre"), "") == ""
        avoid = {fact["text"] for fact in facts.collection()[3:]}
        for _ in range(5):
            assert not avoid & {fact["text"] for fact in facts.gather(CONTEXT, avoid)}
        # les nouvelles déjà lues restent sans réseau, et passent devant le reste
        memory.keep_news("rfi", [{"url": f"https://a.example/{i}", "title": title, "summary": "",
                                  "rubrics": "", "published": None} for i, title in enumerate((
            "Un phare rallumé.", "Une chorale en tournée.", "Le musée rouvre.", "Une comète verte.",
            "Des ruches sur un toit.", "Le pain change de forme."))], 60)
        told = facts.gather(CONTEXT)
        assert ["RFI, lu le" in fact["source"] for fact in told] == [True] * 6 + [False] * 5, told
    finally:
        facts._get = online

    # l'éphéméride porte le jour qu'on lui demande
    facts._get = lambda url, **_: {"selected": [], "events": [
        {"year": 1914, "text": "première neige observée depuis un ballon"}]}
    try:
        note, = facts.that_day(datetime(2027, 1, 1))
    finally:
        facts._get = online
    assert note["figure"] == "1914" and note["text"].startswith("Un 1er janvier : "), note


def test_listing():
    """Les nouvelles se demandent quand il y en a ; sinon, la consigne d'avant."""
    old = [{"figure": "70 °C", "text": "Le papier noircit."}, {"text": "Un bambou meurt."}]
    assert _listing(old) == "Les informations vraies :\n1. 70 °C Le papier noircit.\n2. Un bambou meurt."
    told = _listing([{"text": "Un phare rallumé.", "summary": ""}] + old)
    assert re.search(r"presse du moment :\n1\. Un phare rallumé\.\n\nAutres .*:\n2\. 70 °C .*\n3\. Un bambou",
                     told), told


def test_invention():
    """Le modèle choisit un fait, il n'en écrit pas."""
    known = [{"figure": "1643", "text": "Molière fonde l'Illustre Théâtre.", "source": "a",
              "url": "https://a"},
             {"text": "Le vent, dehors. Dans Paris, la nuit.", "source": "b"},
             {"text": "Des lanternes. Elles éclairent la nuit.", "source": "c"},
             {"text": "Un bambou meurt de fleurir.", "source": "d"}]

    def card(*passages, **told):
        fields = dict(title="**L'Heure Des Clés**", emphasis="on a perdu la clé", closing="Plier la mer.",
                      concept="")
        return Artifact(passages=[Passage(fact=n, draft="", dream=dream) for n, dream in passages],
                        **{**fields, **told}).to_card(known)

    made = card((4, "La clé tousse."), (4, "Le vent se couche"), (99, "La nuit range ses draps."),
                (1, "Un chat passe."))
    assert made["text"] == ["La clé tousse.", "Le vent se couche.", "La nuit range ses draps."]
    assert made["title"] == "L'heure des clés" and made["emphasis"] == "On a perdu la clé."
    # chaque fait est l'un de ceux qu'on a donnés, tel quel, et une seule fois
    texts = [note["text"] for note in made["notes"]]
    assert texts[0] == known[3]["text"] and len(set(texts)) == 3, texts
    assert set(texts) <= {fact["text"] for fact in known}
    assert all(set(note) <= {"figure", "text", "source", "url"} for note in made["notes"])

    # un chiffre, un nom propre, un nom pris à un fait : le passage disparaît
    for dream in ("Il a 3 clés.", "Elle attend. Le facteur de Lyon aussi.", "Molière tousse.",
                  "Paris ronfle.", ""):
        assert card((1, dream))["text"] == [], dream
    for dream in ("Étrange. Une porte rit.", "La Lune penche.", "Elles boitent.", "Il lit : « Rien. » Puis il dort."):
        assert card((1, dream))["text"] == [dream], dream
    for left in ("En 1902, il pleut.", "Molière a perdu la clé."):
        told = card((1, "La clé tousse."), emphasis=left, closing=left)
        assert told["emphasis"] == told["closing"] == "", left


def main():
    for name, test in list(globals().items()):
        if re.match("test_", name):
            test()
    print("facts : tout est bon")


if __name__ == "__main__":
    main()
