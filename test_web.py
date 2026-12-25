#!/usr/bin/env python3
"""
Contrôle de la page, sans réseau, sans modèle ni imprimante, sur une mémoire vide
faite pour l'occasion.

    python test_web.py
"""
import os
import re
import tempfile
import time
from types import SimpleNamespace

import agent
import console
import decider
import facts
import field_note
import generator
import memory
import printer
import senses
import web

HOME = "http://localhost"


def settled(client):
    """Attend la fin du travail en cours. Renvoie la page où il mène."""
    for _ in range(300):
        page = client.get("/attente", follow_redirects=True)
        if 'id="suivi"' not in page.text:
            return page
        time.sleep(0.05)
    raise AssertionError("le travail ne finit pas")


def main():
    folder = tempfile.mkdtemp()
    memory.DB_PATH = os.path.join(folder, "essai.db")
    memory.ART_DIR = os.path.join(folder, "art")
    os.environ["LIEU"] = "52.5,13.4"
    os.environ["MISTRAL_API_KEY"] = "clé-secrète"
    sky = {"lever_du_soleil": "08:16", "coucher_du_soleil": "15:55"}
    senses.perceive = lambda: sky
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
    for path in ("/", "/journal", "/caractere", "/fiches/1"):
        page = client.get(path)
        assert page.status_code == 200 and '<html lang="fr"' in page.text, path
        assert not re.search("52[.,]5|13[.,]4|secrète", page.text), path
    print("web : tout est bon")


if __name__ == "__main__":
    main()
