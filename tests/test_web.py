#!/usr/bin/env python3
"""
Contrôle de la page, sans réseau, sans modèle ni imprimante, sur une mémoire vide
faite pour l'occasion.

    python -m tests.test_web
"""
import json
import os
import re
import tempfile
import time
from types import SimpleNamespace

from machine import (agent, config, console, decider, facts, field_note, generator, memory,
                     news, printer, senses, web)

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


def main():
    folder = tempfile.mkdtemp()
    memory.DB_PATH, config.PATH = (os.path.join(folder, name) for name in ("essai.db", "config.json"))
    memory.ART_DIR = os.path.join(folder, "art")
    os.environ["LIEU"] = "52.5,13.4"
    os.environ["MISTRAL_API_KEY"] = "clé-secrète"
    sky = {"lever_du_soleil": "08:16", "coucher_du_soleil": "15:55"}
    senses.perceive = lambda: sky
    news.refresh = lambda: None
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
    assert agent.run_once(SimpleNamespace(mistral="", sans_imprimer=False, port="", vitesse=0))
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

    readings(client, ok)

    # la machine se voit depuis la page, et ne se lance pas deux fois
    assert web._next_question()[0] == "asleep"
    token = agent._claim()
    assert agent.awake() and agent._claim() is None
    memory.adjust(resting_since=time.time())
    assert web._next_question()[0] == "resting"
    memory.adjust(resting_since=None)
    assert web._next_question()[0] == "thinking"
    os.close(token)

    # ni la position ni la clé ne sortent, sur aucune page
    for path in ("/", "/journal", "/caractere", "/fiches/1", "/lectures", "/lectures/mots/nouvelle",
                 "/lectures/mots/les_drames", "/lectures/journaux/nouveau", "/lectures/journaux/rfi",
                 "/lectures/journaux/rfi/retirer", "/lectures/origine/mots"):
        page = client.get(path)
        assert page.status_code == 200 and '<html lang="fr"' in page.text, path
        assert not re.search("52[.,]5|13[.,]4|secrète", page.text), path
    print("web : tout est bon")


if __name__ == "__main__":
    main()
