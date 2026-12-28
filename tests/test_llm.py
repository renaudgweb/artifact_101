#!/usr/bin/env python3
"""
Contrôle des fournisseurs de modèles, sur un faux serveur local : ce qui part vers chacun, ce qu'on
comprend de ses réponses et de ses pannes, et vers qui l'on se tourne ensuite.

    python -m tests.test_llm
"""
import json
import os
import re
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

from machine import config, console, decider, generator, llm, make_card, memory

KEY = "cle-tres-secrete-42"
GOOD = {"should_print": True, "reason": "Il pleut.", "concepts": ["un phare"]}
seen, answers, slept, said = [], {}, [], []


class Server(BaseHTTPRequestHandler):
    """Répond ce que dit `answers`, par fournisseur : (code, contenu), ou une liste, dans l'ordre."""

    def do_GET(self):
        length = int(self.headers.get("Content-Length") or 0)
        who = self.path.split("/")[1]
        body = json.loads(self.rfile.read(length)) if length else None
        seen.append(SimpleNamespace(who=who, path=self.path.removeprefix("/" + who), body=body,
                                    headers=dict(self.headers)))
        found = answers[who]
        code, reply = found.pop(0) if isinstance(found, list) else found
        if code == "coupe":
            return self.connection.close()
        raw = reply.encode() if isinstance(reply, str) else json.dumps(reply).encode()
        self.send_response(code)
        if code == 302:
            self.send_header("Location", f"/{who}/ailleurs")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    do_POST = do_GET

    def log_message(self, *_):
        pass


def chat(told=None, **more):
    return 200, {"choices": [{"finish_reason": "stop", "message": {
        "role": "assistant", "content": json.dumps(GOOD) if told is None else told}, **more}]}


def message(told=None, stop="end_turn"):
    return 200, {"stop_reason": stop, "content": [
        {"type": "thinking", "thinking": ""},
        {"type": "text", "text": json.dumps(GOOD) if told is None else told}]}


def fresh(*on, **keys):
    """Une machine neuve, où ces fournisseurs sont en service, dans cet ordre, avec leur clé."""
    folder = tempfile.mkdtemp()
    memory.DB_PATH, config.PATH, config.ENV = (
        os.path.join(folder, name) for name in ("essai.db", "config.json", ".env"))
    with open(config.ENV, "w", encoding="utf-8") as fh:
        fh.writelines(f"{llm.PROVIDERS[one].variable}={KEY}\n" for one in on)
    past = time.time() - 60
    os.utime(config.ENV, (past, past))
    if on:
        config.adjust(llm=[{"id": one, "on": True, "model": f"m-{one}", "decider": ""} for one in on])
    llm._lists.clear()
    for one in (seen, slept, said):
        one.clear()


def ask(**more):
    return llm.ask(decider.Decision, "consigne", "demande", 1000, 0.8, **more)


def failure(act, *args, **more):
    try:
        act(*args, **more)
    except RuntimeError as exc:
        return str(exc)
    raise AssertionError("aucune panne")


def test_requests():
    """Chacun reçoit la clé, le modèle et la forme attendue, à sa manière."""
    for one in llm.PROVIDERS:
        fresh(one)
        answers[one] = message() if one == "anthropic" else chat()
        assert ask().concepts == ["un phare"], one
        sent = seen[0]
        body, headers = sent.body, {name.lower(): value for name, value in sent.headers.items()}
        assert len(seen) == 1 and body["model"] == f"m-{one}", one
        if one == "anthropic":
            assert sent.path == "/messages" and headers["x-api-key"] == KEY
            assert headers["anthropic-version"] and body["system"] == "consigne"
            assert body["messages"] == [{"role": "user", "content": "demande"}]
            schema = body["output_config"]["format"]["schema"]
        else:
            assert sent.path.endswith("/chat/completions") and headers["authorization"] == f"Bearer {KEY}"
            assert [part["role"] for part in body["messages"]] == ["system", "user"]
            assert body["response_format"]["json_schema"]["strict"] is True
            schema = body["response_format"]["json_schema"]["schema"]
        assert schema["additionalProperties"] is False and set(schema["required"]) == set(GOOD), one
        # la température n'est réglée que pour Mistral, dont la limite est celle d'avant
        assert ("temperature" in body) == (one == "mistral"), one
        limit = body.get("max_tokens") or body.get("max_completion_tokens")
        assert limit == {"mistral": 1000, "gemini": None}.get(one, 1000 + llm.THOUGHT), one
        assert ("max_completion_tokens" in body) == (one == "openai")
        assert (body.get("provider") == {"require_parameters": True}) == (one == "openrouter")
        assert "machine" in headers["user-agent"]

    # les schémas imbriqués : stricts partout, et sans renvoi chez Gemini
    whole = llm.PROVIDERS["mistral"].schema(generator.Artifact)
    assert whole["$defs"]["Passage"]["additionalProperties"] is False
    flat = llm.PROVIDERS["gemini"].schema(generator.Artifact)
    assert "$" not in json.dumps(flat) and "dream" in flat["properties"]["passages"]["items"]["properties"]


def test_replies():
    """Une réponse enrobée passe ; coupée, refusée ou hors forme, elle ne passe pas."""
    fresh("mistral")
    for told in ("```json\n" + json.dumps(GOOD) + "\n```",
                 [{"type": "thinking", "thinking": []}, {"type": "text", "text": json.dumps(GOOD)}]):
        answers["mistral"] = chat(told)
        assert ask().reason == "Il pleut."
    for reply, why in ((chat("bonjour"), "pas la forme"), (chat('{"reason": 3}'), "pas la forme"),
                       (chat(finish_reason="length"), "coupée"), ((200, {"choices": []}), "pas la forme"),
                       ((200, "<html>"), "illisible"), ((200, [1]), "pas la forme"),
                       ((200, {"choices": [{"message": {"content": None, "refusal": "non"}}]}), "refuse")):
        answers["mistral"] = reply
        assert why in failure(ask), reply
    fresh("anthropic")
    for stop, why in (("refusal", "refuse"), ("max_tokens", "coupée")):
        answers["anthropic"] = message("", stop)
        assert why in failure(ask)


def test_faults():
    """Ce que veut dire chaque refus, chez chacun, sans jamais recopier le texte du serveur."""
    leak = f"Incorrect API key provided: {KEY}"
    for one, code, body, kind, told in (
            ("mistral", 401, {"detail": "Invalid API Key"}, "refused", "clé refusée"),
            ("mistral", 403, {"message": leak, "type": "tier_not_allowed"}, "refused", "(tier_not_allowed)"),
            ("mistral", 429, {"message": "Rate limit exceeded", "type": "rate_limited"}, "busy", "trop de"),
            ("openai", 401, {"error": {"message": leak, "code": "invalid_api_key"}}, "refused", "invalid_api_key"),
            ("openai", 429, {"error": {"code": "rate_limit_exceeded"}}, "busy", "trop de"),
            ("openai", 429, {"error": {"type": "insufficient_quota", "code": "credit_balance_exhausted"}},
             "refused", "quota épuisé"),
            ("openai", 404, {"error": {"code": "model_not_found"}}, "refused", "introuvable"),
            ("anthropic", 529, {"type": "error", "error": {"type": "overloaded_error"}}, "down", "surchargé"),
            ("anthropic", 429, {"error": {"type": "rate_limit_error", "details": {
                "error_code": "enforced_spend_limit_reached"}}}, "refused", "enforced_spend_limit_reached"),
            ("gemini", 400, [{"error": {"message": "Please pass a valid API key",
                                        "status": "INVALID_ARGUMENT"}}], "refused", "401, clé refusée"),
            ("gemini", 400, {"error": {"status": "INVALID_ARGUMENT"}}, "refused", "400, demande refusée"),
            ("gemini", 429, {"error": {"status": "RESOURCE_EXHAUSTED"}}, "busy", "trop de"),
            ("openrouter", 402, {"error": {"code": 402, "message": leak}}, "refused", "crédit insuffisant"),
            ("openrouter", 200, {"error": {"code": 502, "message": leak}}, "down", "502"),
            ("openrouter", 503, "<html>", "down", "503"),
            ("mistral", 302, "", "refused", "302"), ("mistral", "coupe", "", "down", "injoignable")):
        fresh(one)
        answers[one] = code, body
        why = failure(ask)
        assert why.startswith(llm.PROVIDERS[one].name) and told in why, (one, code, why)
        assert llm.state(one, f"m-{one}")["kind"] == kind, (one, code)
        assert len(seen) == (4 if kind == "busy" else 1), "seul un « trop de demandes » s'attend"
        assert not any("ailleurs" in one.path for one in seen), "la clé ne suit pas une redirection"
        with open(memory.DB_PATH, "rb") as fh:
            assert KEY not in why + "".join(said) and KEY.encode() not in fh.read()
    fresh("mistral")
    with open(config.ENV, "w", encoding="utf-8") as fh:
        fh.write("MISTRAL_API_KEY='deux mots'\n")
    assert "contient un signe" in failure(ask) and not seen


def test_fallback():
    # le premier répond : personne d'autre n'est sollicité
    fresh("mistral", "openai", "anthropic")
    answers.update(mistral=chat(), openai=chat(), anthropic=message())
    ask()
    assert [one.who for one in seen] == ["mistral"] and not said

    # l'ordre du fichier fait foi
    config.adjust(llm=config.voices()[::-1])
    seen.clear()
    ask()
    assert seen[0].who == "anthropic", "celui qui n'a pas de clé est passé"

    # trop de demandes : on patiente, puis on passe au suivant, et on s'en souvient
    fresh("mistral", "openai")
    answers.update(mistral=(429, {}), openai=chat())
    ask()
    assert [one.who for one in seen] == ["mistral"] * 4 + ["openai"] and slept == [20, 45, 90]
    assert said[0] == "Trop de demandes à Mistral : nouvel essai dans 20 s (1 sur 3)"
    assert said[-1] == ("Mistral (m-mistral) : le serveur a répondu 429, trop de demandes. "
                        "Elle s'adresse à OpenAI")
    ask()
    assert [one.who for one in seen][5:] == ["openai"] and len(slept) == 3, "laissé de côté"

    # un second essai suffit : pas de bascule
    fresh("mistral", "openai")
    answers.update(mistral=[(429, {}), chat()])
    ask()
    assert [one.who for one in seen] == ["mistral"] * 2 and slept == [20]

    # une panne ou une clé refusée ne s'attend pas
    for code in (500, 401, "coupe"):
        fresh("mistral", "openai")
        answers.update(mistral=(code, {}))
        ask()
        assert [one.who for one in seen] == ["mistral", "openai"] and not slept, code

    # la mise à l'écart a une fin, et tombe si la clé ou le modèle change
    fresh("mistral", "openai")
    answers.update(mistral=(401, {}))
    ask()
    seen.clear()
    ask()
    assert [one.who for one in seen] == ["openai"]
    os.utime(config.ENV)
    seen.clear()
    ask()
    assert [one.who for one in seen] == ["mistral", "openai"], "la clé a peut-être changé"
    config.adjust(llm=[{**config.voices()[0], "model": "autre"}, *config.voices()[1:]])
    seen.clear()
    ask()
    assert seen[0].body["model"] == "autre"
    now = time.time
    llm.time.time = lambda: now() + 3601
    seen.clear()
    ask()
    llm.time.time = now
    assert seen[0].who == "mistral", "une heure après, on lui redonne sa chance"

    # à l'écart, il reste le dernier recours ; et demandé par son nom, il passe devant
    fresh("mistral", "openai")
    ask()
    seen.clear()
    answers.update(mistral=chat())
    memory.adjust(**{"llm openai m-openai": json.dumps({"at": now() + 9999, "kind": "down", "fault": ""})})
    answers.update(openai=(500, {}))
    ask()
    assert [one.who for one in seen] == ["openai", "mistral"], [one.who for one in seen]
    seen.clear()
    ask(first="openai:m-openai")
    assert [one.who for one in seen] == ["openai", "mistral"]

    # tous en panne : on le dit, et la fois suivante on réessaie quand même
    fresh("mistral", "openai")
    answers.update(mistral=(401, {}), openai=(500, {}))
    for _ in range(2):
        seen.clear()
        why = failure(ask)
        assert "aucune voix n'a répondu" in why and "Mistral :" in why and "OpenAI :" in why
        assert len(seen) == 2


def test_alone():
    """Sans autre réglage, tout se passe comme du temps où il n'y avait que Mistral."""
    fresh()
    assert "MISTRAL_API_KEY" in failure(ask) and not seen
    with open(config.ENV, "w", encoding="utf-8") as fh:
        fh.write(f"MISTRAL_API_KEY={KEY}\nOPENAI_API_KEY={KEY}\n")
    past = time.time() - 60
    os.utime(config.ENV, (past, past))
    assert [(one.id, model) for one, model in llm.ready()] == [("mistral", "ministral-14b-latest")], (
        "une clé de plus ne met personne en service")
    answers["mistral"] = 429, {}
    for _ in range(2):
        slept.clear()
        assert "429, trop de demandes" in failure(ask) and slept == [20, 45, 90]

    # le vrai chemin : décider puis écrire, chacun avec son modèle
    config.adjust(llm=[{"id": "mistral", "on": True, "model": "grand", "decider": "petit"}])
    seen.clear()
    answers["mistral"] = [chat(), chat(json.dumps({
        "passages": [{"fact": 1, "draft": "x", "dream": "Le gardien range la clé."}], "title": "La clé",
        "emphasis": "On a perdu la clé.", "closing": "Ranger la mer.", "concept": "une clé"}))]
    context = {"heure": "10:00", "minutes_depuis_la_dernière": 3, "fiches_au_total": 1}
    facts, generator.facts.gather = generator.facts.gather, lambda *_a, **_k: [
        {"text": "Un fait.", "source": "ici"}] * 3
    etymology, generator.facts.etymology = generator.facts.etymology, lambda word: ""
    try:
        assert decider.decide(context).should_print
        assert generator.generate(context, "une clé")["text"] == ["Le gardien range la clé."]
    finally:
        generator.facts.gather, generator.facts.etymology = facts, etymology
    assert [one.body["model"] for one in seen] == ["petit", "grand"]
    assert [one.body["max_tokens"] for one in seen] == [1000, 4000]

    # l'option -m passe devant, et l'ancienne écriture vaut toujours
    assert [(one.id, model) for one, model in llm.ready(first="openai:gpt:libre")][0] == ("openai", "gpt:libre")
    assert [model for _, model in llm.ready(first="ministral-8b")] == ["ministral-8b", "grand"]
    assert [model for _, model in llm.ready(first="grand")] == ["grand"]

    # make_card la transmet aussi
    def told(*_, model="", **__):
        raise RuntimeError(f"demandé à {model}")
    generate, generator.generate = generator.generate, told
    gather, decider.gather_context = decider.gather_context, dict
    argv, sys.argv = sys.argv, ["make_card", "--inventer", "--oublier", "-m", "openai:gpt"]
    try:
        assert failure(make_card.main) == "demandé à openai:gpt"
    finally:
        generator.generate, decider.gather_context, sys.argv = generate, gather, argv


def test_models():
    """La liste de chacun, sans ce qui ne peut pas servir, et relue le moins possible."""
    lists = {
        "mistral": ({"data": [
            {"id": "b", "capabilities": {"completion_chat": True}, "deprecation": None},
            {"id": "a", "capabilities": {"completion_chat": True}},
            {"id": "vieux", "capabilities": {"completion_chat": True}, "deprecation": "2026-01-01T00:00:00Z"},
            {"id": "embed", "capabilities": {"completion_chat": False}}]}, ["a", "b"]),
        "openai": ({"data": [{"id": name, "created": i} for i, name in enumerate((
            "gpt-3.5-turbo", "gpt-4", "gpt-4-turbo", "gpt-4o", "gpt-4.1-mini", "gpt-4o-audio-preview", "o3",
            "gpt-6.2-sol", "gpt-6.2-sol-pro", "gpt-image-2", "whisper-1", "text-embedding-3-small",
            "omni-moderation-latest", "gpt-5.3-codex"))]}, ["gpt-6.2-sol", "o3", "gpt-4.1-mini", "gpt-4o"]),
        "anthropic": ({"data": [
            {"id": "neuf", "lifecycle": "active", "capabilities": {"structured_outputs": {"supported": True}}},
            {"id": "vieux", "lifecycle": "deprecated", "capabilities": {"structured_outputs": {"supported": True}}},
            {"id": "sourd", "lifecycle": "active", "capabilities": {"structured_outputs": {"supported": False}}},
            {"id": "flou", "lifecycle": "active", "capabilities": None}]}, ["neuf"]),
        "gemini": ({"models": [
            {"name": "models/gemini-9-flash", "supportedGenerationMethods": ["generateContent"]},
            {"name": "models/gemini-9-flash-tts", "supportedGenerationMethods": ["generateContent"]},
            {"name": "models/gemini-embedding", "supportedGenerationMethods": ["embedContent"]},
            {"name": "models/veo"}]}, ["gemini-9-flash"]),
        "openrouter": ({"data": [
            {"id": f"x/{name}", "supported_parameters": can, "architecture": {"output_modalities": out},
             "expiration_date": end} for name, can, out, end in (
                 ("bon:free", ["structured_outputs"], ["text"], None), ("lot:batch", ["structured_outputs"], ["text"], None),
                 ("sourd", ["tools"], ["text"], None), ("peintre", ["structured_outputs"], ["image", "text"], None),
                 ("fini", ["structured_outputs"], ["text"], "2020-01-01"), ("muet", None, ["text"], None))]},
            ["x/bon:free"])}
    fresh(*llm.PROVIDERS)
    for one, (reply, expected) in lists.items():
        answers[one] = 200, reply
        assert llm.models(one) == expected, (one, llm.models(one))
    listed = {one.who: one for one in seen}
    assert listed["openrouter"].path == "/models/user", "la liste publique ne dit rien de la clé"
    gemini = {name.lower(): value for name, value in listed["gemini"].headers.items()}
    assert gemini["x-goog-api-key"] == KEY and "authorization" not in gemini

    # une fois par jour, sauf si on insiste ou si la clé change
    assert len(seen) == 5 and llm.models("mistral") == ["a", "b"] and len(seen) == 5
    llm.models("mistral", fresh=True)
    assert len(seen) == 6
    with open(config.ENV, "a", encoding="utf-8") as fh:
        fh.write("MISTRAL_API_KEY=neuve\n")
    llm.models("mistral")
    assert len(seen) == 7 and seen[-1].headers["Authorization"] == "Bearer neuve"

    # une panne s'explique, se retient un moment, et n'empêche pas de lire les autres
    answers.update(openai=(401, {}), gemini=(200, {"models": 3}))
    found = llm.look(list(llm.PROVIDERS), fresh=True)
    assert found["mistral"][0] == ["a", "b"] and "clé refusée" in str(found["openai"][1])
    assert "illisible" in str(found["gemini"][1])
    before = len(seen)
    llm.look(list(llm.PROVIDERS))
    assert len(seen) == before


def test_try_out():
    """« Essayer » pose une seule question, sans attendre, et retient la réponse."""
    fresh("mistral")
    answers["mistral"] = chat('{"phrase": " Je suis là. "}')
    assert llm.try_out("mistral", "m-mistral") == "Je suis là."
    assert llm.state("mistral", "m-mistral")["kind"] == "" and llm.state("mistral", "autre") is None
    answers["mistral"] = 429, {}
    assert "trop de demandes" in failure(llm.try_out, "mistral", "m-mistral") and not slept and len(seen) == 2


def main():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Server)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    for one in llm.PROVIDERS.values():
        assert one.base.startswith("https://") and one.keys.startswith("https://"), one.id
        one.base = f"http://127.0.0.1:{server.server_port}/{one.id}"
        os.environ.pop(one.variable, None)
    assert list(llm.PROVIDERS) == [one["id"] for one in config.origin()["llm"]]
    llm.time.sleep = slept.append
    console.log = said.append
    for name, test in list(globals().items()):
        if re.match("test_", name):
            test()
    print("voix : tout est bon")


if __name__ == "__main__":
    main()
