#!/usr/bin/env python3
"""
Contrôle de la page, sans réseau, sans modèle ni imprimante, sur une mémoire vide
faite pour l'occasion.

    python -m tests.test_web
"""
import base64
import json
import os
import re
import sqlite3
import tempfile
import threading
import time
from types import SimpleNamespace

from machine import (agent, config, console, decider, facts, field_note, generator, llm,
                     claim, memory, news, printer, refresh, ROOT, senses, web)

HOME = "http://localhost"


def settled(client):
    """Attend la fin du travail en cours. Renvoie la page où il mène."""
    for _ in range(300):
        page = client.get("/attente", follow_redirects=True)
        if 'id="suivi"' not in page.text:
            return page
        time.sleep(0.05)
    raise AssertionError("le travail ne finit pas")


def readings(client, ok):
    """Ses lectures : on ajoute, on essaie, on met en pause, on retire, et tout se retient."""
    def post(path, code=302, **data):
        page = client.post("/lectures" + path, data=data, headers=ok)
        assert page.status_code == code, (path, page.status_code, page.text)
        return re.sub("[\u202f\u00a0]", " ", page.text)

    def item(title, number):
        return {"url": f"https://a.example/essai/{number}", "title": title, "summary": "", "rubrics": "",
                "published": None}

    def named(kind):
        return [one["name"] for one in config.current()[kind]]

    looked = []
    trial = {"url": "https://a.example/rss", "items": [item("<i>Une digue</i>", 1), item("Un procès.", 2)],
             "read": 3, "fault": "", "feeds": []}
    answer = [trial]
    news.peek = lambda urls: looked.append(urls) or [{**one, "url": url} for one, url in zip(answer, urls)]
    form = {"nom": " La  Vigie ", "portee": "local", "minutes": "90", "flux": "a.example/rss"}

    page = client.get("/lectures").text
    assert all(name in page for name in ("Le Monde", "France 24", "Les drames", "bombard*", "l’édito"))
    assert "3 titres sur 3" in page, "RFI a ses trois phares"

    # essayer montre ce qu'elle en ferait, sans rien retenir
    page = post("/journaux/nouveau", 200, **form, essayer="1")
    assert looked == [["https://a.example/rss"]] and "La Vigie" not in named("papers")
    assert "&lt;i&gt;Une digue" in page and "<i>" not in page and "3 titres lus" in page
    assert re.search(r"Un procès\.</a> <small>à cause de « procès », Les drames", page), page
    assert 'value="La Vigie"' in page and 'value="90"' in page, "la saisie reste"

    # une page web au lieu d'un flux : elle propose celui qu'elle annonce, et le prend
    answer[0] = {**trial, "items": [], "fault": "ce n'est pas un flux RSS", "feeds": ["https://a.example/fil"]}
    page = post("/journaux/nouveau", 200, **form, essayer="1")
    pick = re.search(r'name="prendre" value="([^"]+)"', page)[1]
    answer[0] = trial
    assert ">https://a.example/fil</textarea>" in post("/journaux/nouveau", 200, **form, prendre=pick)

    # une saisie fausse s'explique, et ne lit rien
    looked.clear()
    for wrong, why in (({"nom": ""}, "Il faut un nom"), ({"nom": "le monde"}, "existe déjà"),
                       ({"minutes": "5"}, "15 à 1"), ({"minutes": "vite"}, "15 à 1"), ({"flux": ""}, "l’adresse"),
                       ({"flux": "file:///etc/passwd"}, "n’est pas une adresse"),
                       ({"flux": "javascript:alert(1)"}, "n’est pas une adresse"),
                       ({"flux": "https://www.lemonde.fr/rss/une.xml"}, "lit déjà"), ({"portee": "lune"}, "local")):
        page = post("/journaux/nouveau", 422, **{**form, **wrong}, retenir="1")
        assert 'role="alert"' in page and why in page, (wrong, page)
    assert not looked and len(named("papers")) == 6

    # un flux muet n'est pas retenu en silence, mais on peut insister : elle est peut-être hors ligne
    answer[0] = {**trial, "items": [], "fault": "injoignable"}
    page = post("/journaux/nouveau", 422, **form, retenir="1")
    assert "Retenir quand même" in page and "injoignable" in page and len(named("papers")) == 6
    post("/journaux/nouveau", **form, quand_meme="1")
    assert config.papers()[-1] == {"id": "la_vigie", "name": "La Vigie", "scope": "local", "minutes": 90,
                                   "on": True, "feeds": ["https://a.example/rss"]}

    # le renommer garde ses nouvelles et ne relit pas un flux connu ; un flux de plus se vérifie
    memory.keep_news("la_vigie", [item("Une digue.", 1)], 60)
    looked.clear()
    answer[0] = trial
    post("/journaux/la_vigie", **{**form, "nom": "La Hune"}, retenir="1")
    assert looked == [[]] and named("papers")[-1] == "La Hune"
    assert "Une digue." in client.get("/lectures/journaux/la_vigie").text
    post("/journaux/la_vigie", **{**form, "nom": "La Hune", "flux": "a.example/rss\nhttps://b.example/rss"}, retenir="1")
    assert looked[1:] == [["https://b.example/rss"]] and len(config.papers()[-1]["feeds"]) == 2

    # en pause, elle ne dit plus rien de lui mais garde tout ; deux clics ne la réveillent pas
    for _ in range(2):
        post("/journaux/la_vigie/pause", marche="0")
    assert not config.papers()[-1]["on"] and "Une digue." not in {f["text"] for f in facts.headlines(99)}
    assert "en pause, 1 titres" in client.get("/lectures").text
    post("/journaux/la_vigie/pause", marche="1")
    assert "Une digue." in {fact["text"] for fact in facts.headlines(99)}

    # retirer se confirme : la question ne retire rien
    page = client.get("/lectures/journaux/la_vigie/retirer").text
    assert "Retirer La Hune" in page and len(named("papers")) == 7
    post("/journaux/la_vigie/retirer")
    assert len(named("papers")) == 6 and "la_vigie" not in {row["paper"] for row in memory.news()}
    assert client.get("/lectures/journaux/la_vigie").status_code == 404

    # les mots : corriger, mettre en pause, ajouter d'un coup, sans doublon
    post("/mots/nouvelle", nom="Les plantes", ou="title", ajout="fougère, lys ; FOUGERE\n mousse*,,")
    one = config.filters()[-1]
    assert (one["words"], one["off"]) == (["fougère", "lys", "mousse*"], [])
    data = {"nom": "Les plantes", "ou": "all", "avant": ["fougère", "lys", "mousse*"], "ajout": "phare"}
    post("/mots/les_plantes", **data, mot=["fougères", "lys", "mousse*"], actif=["0", "2"])
    one = config.filters()[-1]
    assert (one["words"], one["off"], one["where"]) == (["fougères", "mousse*", "phare"], ["lys"], "all")
    page = client.get("/lectures").text
    assert "<del>lys</del>" in page and "0 titres sur 3" in page, "« phare » arrête RFI, tout de suite"
    assert "Un phare" in client.get("/lectures/mots/les_plantes").text

    # un mot vidé se confirme ; un mot refusé s'explique
    data = {"nom": "Les plantes", "ou": "all", "avant": ["fougères", "phare"], "actif": ["0", "1"]}
    page = post("/mots/les_plantes", 200, **data, mot=["fougères", ""])
    assert "Oui, retirer" in page and "phare" in config.filters()[-1]["words"]
    page = post("/mots/les_plantes", 422, **data, mot=["fougères", "*"])
    assert "trop court" in page and "phare" in config.filters()[-1]["words"]
    post("/mots/les_plantes", **data, mot=["fougères", ""], confirme="1")
    assert config.filters()[-1]["words"] == ["fougères"]

    # deux listes indépendantes : l'une en pause, l'autre tient
    post("/mots/les_drames/pause", marche="0")
    assert [one["on"] for one in config.filters()] == [False, True, True]
    post("/mots/les_plantes/retirer")
    assert named("filters") == ["Les drames", "Ce qui n'affirme rien"]

    # revenir à l'origine se confirme, et ne touche pas au reste
    post("/journaux/rfi/retirer")
    assert "Les listes du début" in client.get("/lectures/origine/mots").text
    post("/origine/mots")
    assert config.filters() == config.origin()["filters"] and "RFI" not in named("papers")
    post("/origine/journaux")
    assert config.papers() == config.origin()["papers"] and agent.interval() == 7.5

    # rien ne se règle depuis un autre site, ni sur ce qui n'existe pas
    piege = {"Origin": "http://piege.example.com"}
    for path in ("/journaux/rfi/pause", "/journaux/rfi/retirer", "/mots/les_drames", "/origine/mots"):
        assert client.post("/lectures" + path, headers=piege).status_code == 403, path
    for path in ("/journaux/absent", "/mots/absent", "/rien/rfi/retirer", "/origine/rien", "/rien/rfi/pause"):
        assert client.post("/lectures" + path, headers=ok).status_code == 404, path

    # un fichier abîmé : la page le dit, tient debout, et n'écrase rien
    with open(config.PATH, encoding="utf-8") as fh:
        good = fh.read()
    with open(config.PATH, "w", encoding="utf-8") as fh:
        fh.write(good[:200])
    assert "ne se lit pas" in client.get("/lectures").text and client.get("/").status_code == 200
    assert "ne se lit pas" in post("/journaux/rfi/pause", 500, marche="0")
    page = client.post("/caractere", headers=ok, data={"intervalle": "9", "par_jour": "3", "personnalite": "x"})
    assert page.status_code == 422 and "ne se lit pas" in page.text
    with open(config.PATH, "w", encoding="utf-8") as fh:
        fh.write(good)
    assert "ne se lit pas" not in client.get("/lectures").text


def voices(client, ok):
    """Ses voix : on choisit, on range, on essaie, et seul « Retenir » enregistre."""
    offered = {"mistral": ["ministral-14b-latest", "ministral-3b-latest"], "openai": ["gpt-x", "gpt-y"]}
    looked, tried = [], []

    def look(names, fresh=False):
        looked.append((names, fresh))
        return {name: (offered[name], None) if name in offered else
                ([], llm.Fault("refused", "le serveur a répondu 401, clé refusée", 401)) for name in names}

    def try_out(name, model):
        tried.append((name, model))
        if model == "gpt-y":
            raise llm.Fault("down", "injoignable")
        return "<b>Je suis là.</b>"

    llm.look, llm.try_out = look, try_out

    def post(code=200, order=["mistral", "openai", "openrouter"], **more):
        data = {"voix": order, "marche": ["mistral"], "modele_mistral": "ministral-14b-latest", **more}
        page = client.post("/voix", data=data, headers=ok)
        assert page.status_code == code, (more, page.status_code, page.text)
        return re.sub("[\u202f\u00a0]", " ", page.text)

    def ranks(page):
        return re.findall(r'name="voix" value="(\w+)"', page)

    def told():
        return [(one["id"], one["on"], one["model"], one["decider"]) for one in config.voices()]

    # seuls ceux qui ont une clé se règlent ; les autres disent où la mettre, sans jamais la demander
    first = told()
    page = client.get("/voix").text
    assert ranks(page) == ["mistral", "openai", "openrouter"] and looked == [(ranks(page), False)]
    assert "ANTHROPIC_API_KEY=…" in page and "GEMINI_API_KEY=…" in page and "OPENAI_API_KEY" not in page
    assert "<option selected>ministral-14b-latest</option>" in page and "clé refusée" in page

    # ranger et essayer montrent, sans rien retenir
    assert ranks(post(monter="openai")) == ["openai", "mistral", "openrouter"]
    assert ranks(post(descendre="openrouter")) == ranks(post(monter="mistral")) == ["mistral", "openai", "openrouter"]
    page = post(essayer="openai", modele_openai="gpt-x", decision_openai="gpt-y")
    assert tried == [("openai", "gpt-x"), ("openai", "gpt-y")]
    assert '<span class="reve">« &lt;b&gt;Je suis là.' in page and re.search(r"gpt-y\s+ne répond pas : injoignable", page)
    assert "<option selected>gpt-x</option>" in page and "Rien n’est encore retenu" in page
    post(relire="1")
    assert looked[-1][1] and told() == first

    # ce qui ne tient pas s'explique, et ne change rien
    for wrong, why in (({"modele_openai": "gpt-inconnu"}, "OpenAI ne propose pas ce modèle"),
                       ({"decision_mistral": "../../etc"}, "Mistral ne propose pas"),
                       ({"marche": ["mistral", "openai"]}, "Choisis un modèle de OpenAI"),
                       ({"marche": []}, "au moins une voix"), ({"order": ["mistral"]}, "Les clés ont changé"),
                       ({"order": ["mistral", "openai", "intrus"]}, "Les clés ont changé"),
                       ({"essayer": "openai"}, "un modèle à essayer")):
        page = post(422, **{"retenir": "1", **({"retenir": None} if "essayer" in wrong else {}), **wrong})
        assert 'role="alert"' in page and why in page, (wrong, page)
    assert told() == first

    # retenir : l'ordre, les modèles, et ceux qui n'ont pas de clé gardent leur place
    post(302, order=["openai", "openrouter", "mistral"], marche=["openai", "mistral"], modele_openai="gpt-x",
         decision_openai="gpt-y", retenir="1")
    assert told() == [("openai", True, "gpt-x", "gpt-y"), ("openrouter", False, "", ""), ("anthropic", False, "", ""),
                      ("gemini", False, "", ""), ("mistral", True, "ministral-14b-latest", "")]
    assert memory.journal(1)[0]["line"] == "ses voix : OpenAI (gpt-x), puis Mistral (ministral-14b-latest)"
    page = client.get("/voix?retenu=1").text
    assert ranks(page) == ["openai", "openrouter", "mistral"] and "C’est retenu" in page
    assert [(one.id, model) for one, model in llm.ready("decider")] == [
        ("openai", "gpt-y"), ("mistral", "ministral-14b-latest")]

    # un modèle retiré reste choisi et le dit ; il ne bloque pas le reste
    offered["openai"] = ["gpt-y"]
    page = client.get("/voix").text
    assert "<option selected>gpt-x</option>" in page and "gpt-x n’est pas dans sa liste" in page
    post(302, order=["mistral", "openai", "openrouter"], marche=["mistral"], modele_openai="gpt-x", retenir="1")
    assert told()[0][0] == "mistral" and [one.id for one, _ in llm.ready()] == ["mistral"]


def settings(client, ok):
    """Ses réglages : la ville, ce que le programme ne connaît pas, et le retour en arrière."""
    def post(path, code=302, **data):
        page = client.post("/reglages" + path, data=data, headers=ok)
        assert page.status_code == code, (path, data, page.status_code, page.text)
        return re.sub("[\u202f\u00a0]", " ", page.text)

    with open(config.PATH, encoding="utf-8") as fh:
        data = json.load(fh)
    data.update(lampe={"allumée": True, "force": 0.5, "rang": 2, "noms": ["a", "b"], "autre": [1]},
                note="<b>oui</b>", cle_api="sk-ne-pas-montrer")
    with open(config.PATH, "w", encoding="utf-8") as fh:
        json.dump(data, fh)

    # la ville : un nom se cherche, une position se retient, le reste s'explique
    senses.towns = lambda name: [("Berlin, Allemagne", "52.5,13.4")] if name == "Berlin" else []
    assert 'name="lieu" value="52.5,13.4"' in post("/ville", 200, ville="Berlin")
    for wrong, why in (("Nulleville", "Aucune ville"), ("91,0", "Une position"), ("45.4", "Une position"),
                       ("", "Il faut le nom")):
        assert why in post("/ville", 422, ville=wrong), wrong
    assert config.position() == config.origin()["position"]
    post("/ville", ville="Berlin", lieu="52.5,13.4")
    assert config.position() == "52.5,13.4" and "52.5" not in memory.journal(1)[0]["line"]
    post("/ville", ville="52.5,13.4", sans="1")
    assert config.position() == ""
    post("/ville", ville=" 52.5, 13.4 ")
    assert config.position() == "52.5,13.4"

    # le reste : chacun selon son type, sans rien perdre ni rien créer
    page = client.get("/reglages").text
    assert "&lt;b&gt;oui" in page and "ne-pas-montrer" not in page and "cle_api" in page
    seen = {name: json.dumps(path) for name, path in (
        ("on", ["lampe", "allumée"]), ("force", ["lampe", "force"]), ("rang", ["lampe", "rang"]),
        ("noms", ["lampe", "noms"]), ("autre", ["lampe", "autre"]), ("note", ["note"]))}
    form = {seen["force"]: "0,8", seen["rang"]: "3", seen["noms"]: "c\r\n\r\nd", seen["autre"]: "[1, 2]",
            seen["note"]: "non"}
    for name, value in (("force", "vite"), ("force", "nan"), ("rang", "2,5"), ("autre", "{}"), ("autre", "["),
                        ("noms", "x" * 20_001)):
        page = post("/reste", 422, vu=list(seen.values()), **{**form, seen[name]: value})
        assert "cette valeur ne convient pas" in page, (name, page)
    before = config.current()
    intruder = {json.dumps(["per_day"]): "99", json.dumps(["neuf"]): "1", json.dumps(["cle_api"]): "x"}
    post("/reste", vu=[*seen.values(), *intruder], **form, **intruder)
    assert config.current() == {**before, "note": "non", "lampe": {
        "allumée": False, "force": 0.8, "rang": 3, "noms": ["c", "d"], "autre": [1, 2]}}
    # un réglage que la page ne montrait pas n'est pas vidé
    post("/reste", vu=seen["note"], **{seen["note"]: "peut-être"})
    assert config.current()["lampe"]["force"] == 0.8 and config.current()["note"] == "peut-être"

    # revenir en arrière se confirme, et se défait
    page = client.get("/reglages").text
    stamp = re.search(r"/reglages/retour/(\d+)", page)[1]
    page = client.get(f"/reglages/retour/{stamp}").text
    assert "Revenir en arrière" in page and "note" in page and config.current()["note"] == "peut-être"
    post(f"/retour/{stamp}")
    assert config.current()["note"] == "non"
    post(f"/retour/{config.copies()[0][0]}")
    assert config.current()["note"] == "peut-être"
    assert client.get("/reglages/retour/12").status_code == 404
    assert client.get("/reglages/retour/../../.env").status_code == 404

    for path in ("/voix", "/reglages/ville", "/reglages/reste", f"/reglages/retour/{stamp}"):
        assert client.post(path, headers={"Origin": "http://piege.example.com"}).status_code == 403, path


def renewal(client, ok):
    """Ses faits : on règle leur renouvellement, on le lance, on en suit l'état."""
    def post(path="", code=302, **data):
        page = client.post("/reglages/faits" + path, data=data, headers=ok)
        assert page.status_code == code, (path, data, page.status_code, page.text)
        return re.sub("[\u202f\u00a0]", " ", page.text)

    def section(page=""):
        page = re.sub("[\u202f\u00a0]", " ", page or client.get("/reglages").text)
        return re.search(r'<form class="reglages" id="faits".*?</form>', page, re.S)[0]

    def on_disk():
        config._seen.update(stamp=None, data=None)           # comme après un redémarrage
        with open(config.PATH, encoding="utf-8") as fh:
            data = json.load(fh)
        assert (refresh.days(), refresh.state()["on"]) == (data[config.RENEW_DAYS], data[config.RENEW])
        return data[config.RENEW], data[config.RENEW_DAYS]

    told = section()
    assert "encore jamais renouvelés" in told and 'value="30"' in told and "checked" in told, told
    assert "dès que la machine se repose" in told and "disabled" not in told

    # réglé, retenu ; une saisie fausse s'explique ici, reste affichée, et n'enregistre rien
    post(marche="1", jours="7")
    assert on_disk() == (True, 7)
    for wrong in ("0", "366", "-3", "2,5", "vite", ""):
        page = section(post(code=422, marche="1", jours=wrong))
        assert "tous les 1 à 365 jours" in page and page.count('role="alert"') == 1 and f'value="{wrong}"' in page, wrong
    assert on_disk() == (True, 7)
    post(jours="45")
    assert on_disk() == (False, 45)
    told = section()
    assert "checked" not in told and "tant que c’est éteint" in told and "disabled" not in told, "à la main, si"

    # lancé à la main, même éteint ; un second clic est refusé, et le bouton ne répond plus
    began, begun, go = [], threading.Event(), threading.Event()

    def renew():
        began.append(1)
        begun.set()
        assert go.wait(20)
        if len(began) == 2:
            raise RuntimeError("Mistral se repose")
        config.adjust(**{config.RENEWED: "2026-12-28T10:12:00"})
        return "62 gardés, 1 corrigé, 0 retiré, 4 ajoutés"

    def finished():
        for _ in range(200):
            if refresh.state()["kind"] != "running":
                return section()
            time.sleep(0.02)
        raise AssertionError("le renouvellement ne finit pas")

    refresh._renew = renew
    assert client.post("/reglages/faits/renouveler", headers=ok).location == "/reglages#faits"
    told = section()
    assert re.search(r"renouvelle depuis \d+ h \d\d\. Cela", told) and "aucun, tant" in told and re.search(r"<button[^>]*formaction[^>]* disabled>", told), told
    assert 'data-pause="5"' in client.get("/reglages").text
    page = post("/renouveler", 409)
    assert begun.wait(20)
    assert "Elle les renouvelle déjà" in page and len(began) == 1
    assert client.get("/").status_code == 200 and not web._busy.locked(), "le reste de la page répond"
    go.set()
    told = finished()
    assert "a réussi" in told and "62 gardés, 1 corrigé" in told and "28 décembre" in told, told
    assert "disabled" not in told

    # une panne se dit, et la date du dernier succès ne bouge pas
    post("/renouveler")
    told = finished()
    assert "a échoué" in told and "Mistral se repose" in told and "à 10 h 12" in told and "data-panne" in told, told
    assert config.renewed().minute == 12 and len(began) == 2
    # cette date n'est pas un réglage : elle ne se propose pas comme un retour en arrière
    assert not any(web._differing(data, {**data, config.RENEWED: None}) for _, data in config.copies())
    for path in ("/reglages/faits", "/reglages/faits/renouveler"):
        assert client.post(path, headers={"Origin": "http://piege.example.com"}).status_code == 403, path


def password(client, ok):
    """Avec un mot de passe, tout ce qui règle le demande ; voir et demander une fiche, non."""
    with open(config.ENV, "a", encoding="utf-8") as fh:
        fh.write("MOT_DE_PASSE=sésame\n")

    def basic(word):
        return {**ok, "Authorization": "Basic " + base64.b64encode(f"moi:{word}".encode()).decode()}

    before = config.current()
    # toute porte qui écrit est fermée, sauf celles qu'on a voulu laisser ouvertes
    doors = [rule for rule in web.app.url_map.iter_rules() if "POST" in rule.methods]
    assert {rule.endpoint for rule in doors} - web.FREE >= {
        "character", "paper", "words", "pause", "remove", "origin", "voices", "town", "rest", "back",
        "renewal", "renew"}
    pause, web.time.sleep = time.sleep, lambda _: None
    for rule in doors:
        if rule.endpoint not in web.FREE:
            path = re.sub(r"<int:\w+>", "1", rule.rule).replace("<shelf>", "journaux").replace("<identifier>", "rfi")
            for headers in (ok, basic(""), basic("sesame"), {**ok, "Authorization": "Bearer sésame"}):
                page = client.post(path, headers=headers)
                assert page.status_code == 401 and "Basic" in page.headers["WWW-Authenticate"], (path, headers)
                assert "sésame" not in page.text
    web.time.sleep = pause
    assert config.current() == before
    assert client.post("/reglages/ville", data={"sans": "1"}, headers=basic("sésame")).status_code == 302
    assert config.position() == ""
    config.adjust(position="52.5,13.4")
    assert client.get("/reglages").status_code == client.get("/").status_code == 200
    assert client.post("/fiches/99/imprimer", headers=ok).status_code == 404, "sans mot de passe"


def entrance(client):
    """Seule la maison entre. Werkzeug vide `request.host` quand un nom lui déplaît : un site piégé
    dont le nom porte un « _ » ne doit pas y gagner."""
    for host, code in {
            "localhost": 200, "localhost:8000": 200, "192.168.1.20:8000": 200, "[::1]:8000": 200, "": 200,
            "raspberrypi": 200, "ma_machine": 200, "ma_machine.local:8000": 200,
            "piege.example.com": 403, "piege_x.example.com": 403, "piege~.example.com:8000": 403,
            "piege.example.com:99999": 403, "[": 403, "a]b": 403}.items():
        for path in ("/", "/reglages"):
            page = client.get(path, environ_overrides={"HTTP_HOST": host})
            assert page.status_code == code, (host, path, page.status_code)
    # une machine dont le nom porte un « _ » se commande ; un site piégé, non, même anonyme
    for host, origin, code in (("ma_machine.local:8000", "http://ma_machine.local:8000", 404),
                               ("ma_machine.local:8000", "http://piege.example.com", 403),
                               ("piege_x.example.com", "http://piege_x.example.com", 403),
                               ("piege_x.example.com", "null", 403)):
        page = client.post("/fiches/99/imprimer", headers={"Origin": origin},
                           environ_overrides={"HTTP_HOST": host})
        assert page.status_code == code, (host, origin, page.status_code)


def troubles(client, ok):
    """Une base qui se dérobe un instant ne bloque rien ensuite, et la panne va au journal."""
    def locked(*_a, **_k):
        raise sqlite3.OperationalError("database is locked")

    scatter, web._scatter = web._scatter, locked
    assert client.post("/demander", data={"sujet": "perdu"}, headers=ok).status_code == 500
    web._scatter = scatter
    assert not web._busy.locked(), "plus rien ne pourrait être demandé"

    done = threading.Event()
    quiet, news.refresh, refresh.refresh = news.refresh, locked, done.set
    web._sky["read"] = 0
    web._world()
    assert done.wait(5), "une panne des journaux ne prive pas les faits de leur tour"
    news.refresh = refresh.refresh = quiet
    assert "database is locked" in memory.journal(1)[0]["line"]

    for path in ("/fiches/{}", "/fiches/{}.png"):
        assert client.get(path.format("9" * 30)).status_code == 404, path
    assert client.get("/?avant=" + "9" * 30).status_code == 200


def diary(client):
    """Le journal se remonte de page en page sans rien perdre ni répéter, même quand une page
    s'arrête au milieu d'une seconde."""
    kept, memory.DB_PATH = memory.DB_PATH, memory.DB_PATH + ".journal"

    def pages(lines):
        conn = memory.connect()
        with conn:
            conn.execute("DELETE FROM journal")
            conn.executemany("INSERT INTO journal VALUES (?, ?)", lines)
        conn.close()
        path, seen = "/journal", []
        while path:
            page = client.get(path).text
            seen.append(re.findall(r"ligne (\d+)\b", page))
            assert seen[-1], f"{path} est vide"
            path = (re.search(r'href="(/journal\?avant=[^"]+)"', page) or [None, None])[1]
        return seen

    for count, sizes in ((450, [198, 198, 54]), (200, [200]), (201, [198, 3])):
        lines = [(f"2026-01-01T10:{i // 3 // 60:02}:{i // 3 % 60:02}", f"ligne {i:03}") for i in range(count)]
        seen = pages(lines)
        assert sorted(sum(seen, [])) == [f"{i:03}" for i in range(count)], (count, [len(one) for one in seen])
        assert [len(one) for one in seen] == sizes, [len(one) for one in seen]
    assert [len(one) for one in pages([("2026-01-01T10:00:00", f"ligne {i}") for i in range(200)])] == [200]
    memory.DB_PATH = kept


def main():
    folder = tempfile.mkdtemp()
    memory.DB_PATH, config.PATH, config.ENV = (
        os.path.join(folder, name) for name in ("essai.db", "config.json", ".env"))
    memory.ART_DIR, facts.PATH, refresh.TOKEN = (
        os.path.join(folder, name) for name in ("art", "facts.json", "jeton"))
    open(refresh.TOKEN, "w").close()
    for name in ("MOT_DE_PASSE", *(one.variable for one in llm.PROVIDERS.values())):
        os.environ.pop(name, None)
    with open(config.ENV, "w", encoding="utf-8") as fh:
        fh.write("MISTRAL_API_KEY=clé-secrète\nOPENAI_API_KEY=autre-secrète\nOPENROUTER_API_KEY=secrète\n")
    sky = {"lever_du_soleil": "08:16", "coucher_du_soleil": "15:55"}
    senses.perceive = lambda: sky
    news.refresh = refresh.refresh = lambda: None
    console.keep = memory.note
    client = web.app.test_client()

    # une mémoire vide se montre, et dit quoi faire
    assert "n’a encore rien dit" in client.get("/").text
    assert "Il est vide" in client.get("/journal").text

    # personne n'entre depuis Internet, ni par un autre site ouvert dans le navigateur
    assert client.get("/", base_url="http://piege.example.com").status_code == 403
    for origin in ("http://piege.example.com", "null", "http://localhost:81"):
        assert client.post("/demander", headers={"Origin": origin}).status_code == 403, origin
    assert client.get("/", base_url="http://192.168.1.20:8000").status_code == 200
    assert client.get("/", base_url="http://atelier.local:8000").status_code == 200
    assert memory.activity()["total"] == 0

    # on lui demande une fiche ; insister ne lui en fait pas écrire deux
    asked = []

    def generate(context, subject="", model=None, avoid=None):
        asked.append(subject)
        time.sleep(0.3)
        if subject == "panne":
            raise RuntimeError("Mistral se repose")
        fact = facts.collection()[0]
        return {**field_note.load_json("sample_artifact.json"),
                "title": "<script>Un parapluie</script>",
                "notes": [{k: fact[k] for k in ("figure", "text", "source") if k in fact}]}
    generator.generate = generate
    ok = {"Origin": HOME}
    for _ in range(3):
        assert client.post("/demander", data={"sujet": " un\nparapluie " + "x" * 500},
                           headers=ok).location == "/attente"
    page = settled(client)
    assert len(asked) == 1 and asked[0].startswith("un parapluie") and len(asked[0]) == 120
    assert memory.activity()["total"] == 1 and page.request.path == "/fiches/1"

    # le titre est rêvé, donc droit, et reste du texte ; le fait penche, avec sa source
    fact = facts.collection()[0]
    assert "<script>Un" not in page.text and '<h1 class="reve">&lt;script&gt;' in page.text
    aside = re.search(r'<aside class="vrai">.*?</aside>', page.text, re.S)[0]
    assert fact["url"] in aside and "reve" not in aside
    assert client.get("/fiches/1.png").mimetype == "image/png"
    assert client.get("/fiches/99").status_code == client.get("/rien").status_code == 404

    # les nouvelles se sèment avec leur résumé et leur lien, sans rien pouvoir glisser dans la page
    memory.keep_news("rfi", [{"url": f"https://a.example/{i}?b=1&c=2", "title": f"<b>Un phare {word}</b>",
                              "summary": "Il était éteint.", "rubrics": "", "published": None}
                             for i, word in enumerate(("rallumé", "repeint", "vendu"))], 60)
    page = client.get("/caractere").text
    assert "&lt;b&gt;Un phare" in page and "<small>Il était éteint.</small>" in page, page
    assert re.search(r'<a href="https://a\.example/\d\?b=1&amp;c=2" rel="noreferrer">RFI, lu', page)
    # une fiche garde le lien de son fait, même quand la nouvelle est oubliée
    row = dict(memory.card(1), content=json.dumps({"title": "x", "notes": [
        {"text": "Un phare.", "source": "RFI", "url": "https://a.example/9"}]}))
    assert web._view(row)["notes"][0]["url"] == "https://a.example/9"

    # l'impression : marquée si elle sort, expliquée sinon
    def refuse(*_a, **_k):
        raise printer.ErreurImprimante("Plus de papier")
    printer.print_image = refuse
    client.post("/fiches/1/imprimer", headers=ok)
    assert "Plus de papier" in settled(client).text and not memory.card(1)["printed"]
    sent = []
    printer.print_image = lambda path, device, baud: sent.append(path)
    client.post("/fiches/1/imprimer", headers=ok)
    assert "sortie de l’imprimante" in settled(client).text and memory.card(1)["printed"]
    assert len(sent) == 1 and os.path.isfile(sent[0])
    client.post("/demander", data={"sujet": "panne"}, headers=ok)
    assert "Mistral se repose" in settled(client).text

    # la machine, elle, note dans le même journal pourquoi une fiche n'est pas sortie
    printer.print_image = refuse
    decider.decide = lambda context, model: decider.Decision(
        should_print=True, reason="", concepts=["un phare"])
    assert agent.run_once(SimpleNamespace(modele="", sans_imprimer=False, port="", vitesse=0))
    assert memory.journal(1)[0]["line"] == "impression échouée, fiche conservée : Plus de papier"
    assert not memory.card(2)["printed"]

    # le journal sépare ce qui est vrai de ce que le modèle a écrit
    assert web._voices("se tait : La nuit : elle « dort ».") == [
        ("true", "se tait : "), ("dream", "La nuit : elle « dort ».")]
    assert [voice for voice, _ in web._voices("imprime la fiche nº 12, « Un pain »")] == [
        "true", "card", "true", "dream"]
    assert 'href="/fiches/1"' in client.get("/journal").text

    # les réglages : bornés, retenus, partagés avec la machine
    form = {"intervalle": "7,5", "par_jour": "3", "personnalite": "Tu es un phare."}
    for wrong in ({"intervalle": "0"}, {"intervalle": "nan"}, {"par_jour": "mille"},
                  {"personnalite": " "}, {"personnalite": "x" * 3001}):
        page = client.post("/caractere", data={**form, **wrong}, headers=ok)
        assert page.status_code == 422 and 'role="alert"' in page.text, wrong
    assert (agent.interval(), agent.per_day()) == (agent.INTERVAL, agent.PER_DAY)
    page = client.post("/caractere", data=form, headers=ok, follow_redirects=True)
    assert "C’est retenu" in page.text and "Tu es un phare." in page.text
    assert (agent.interval(), agent.per_day()) == (7.5, 3)
    # changer son caractère ne lève pas la règle sur les faits
    told = generator.instructions(generator.SYSTEM_PROMPT)
    assert told.startswith("Tu es un phare.") and "aucun nom propre" in told
    client.post("/caractere", data={"origine": "1"}, headers=ok)
    assert generator.instructions("").startswith(generator.PERSONALITY)
    assert agent.interval() == 7.5

    entrance(client)
    troubles(client, ok)
    diary(client)
    readings(client, ok)
    voices(client, ok)
    settings(client, ok)
    renewal(client, ok)
    password(client, ok)

    # la machine se voit depuis la page, et ne se lance pas deux fois
    assert web._next_question()[0] == "asleep"
    token = claim(ROOT)
    assert agent.awake() and claim(ROOT) is None
    memory.adjust(resting_since=time.time())
    assert web._next_question()[0] == "resting"
    memory.adjust(resting_since=None)
    assert web._next_question()[0] == "thinking"
    os.close(token)

    # ni la position ni la clé ne sortent, sur aucune page ; la première se règle sur une seule
    for path in ("/", "/journal", "/caractere", "/fiches/1", "/lectures", "/lectures/mots/nouvelle",
                 "/lectures/mots/les_drames", "/lectures/journaux/nouveau", "/lectures/journaux/rfi",
                 "/lectures/journaux/rfi/retirer", "/lectures/origine/mots", "/voix", "/reglages",
                 f"/reglages/retour/{config.copies()[0][0]}"):
        page = client.get(path)
        assert page.status_code == 200 and '<html lang="fr"' in page.text, path
        assert not re.search("secrète|sésame|ne-pas-montrer", page.text + str(page.headers)), path
        assert path == "/reglages" or not re.search("52[.,]5|13[.,]4", page.text), path
    assert not any(re.search("secrète|sésame|52[.,]5", row["line"]) for row in memory.journal(10 ** 6))
    with open(config.PATH, encoding="utf-8") as fh:
        assert "secrète" not in fh.read()
    print("web : tout est bon")


if __name__ == "__main__":
    main()
