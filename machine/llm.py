#!/usr/bin/env python3
"""
Ses voix : les fournisseurs de modèles de langue, et ce qu'on fait quand l'un d'eux se tait.

Le reste du programme n'en connaît aucun. Il appelle `ask()`, avec une consigne, une demande et
la forme de la réponse attendue ; la réponse vient du premier fournisseur en service, ou du suivant
s'il tombe en panne. Ordre et modèles se règlent sur la page, « Ses voix » (`config.py`) ; les clés
restent dans `.env`, relu à chaque fois.

Pour en ajouter un : une classe ici, qui ne dit que ses écarts, et une ligne dans `defaults.json`.

    python -m machine.llm               # l'état de chacun
    python -m machine.llm --essayer     # leur pose une vraie question
"""
import http.client
import json
import os
import re
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date

from pydantic import BaseModel, ConfigDict

from machine import config, console, memory

# Un dépassement de quota s'attend : certaines offres n'acceptent que deux demandes par minute.
RETRY_DELAYS = (20, 45, 90)
# Secondes pendant lesquelles un fournisseur en panne passe derrière les autres.
ASIDE = {"busy": 600, "down": 600, "refused": 3600}
# Les modèles qui réfléchissent avant de répondre comptent leur réflexion dans la limite.
THOUGHT = 16000
FRESH, STALE = 86400, 300    # une liste de modèles vaut un jour, une panne cinq minutes
HEAVIEST = 20_000_000        # octets d'une réponse

# Ce qui, dans un refus, dit qu'attendre ne servirait à rien.
SPENT = re.compile(r"insufficient_quota|credit_balance|spend_limit|usage_limit|quota_exceeded|PerDay")


class Fault(RuntimeError):
    """Une panne d'un fournisseur, en français. Elle ne cite jamais le texte du serveur, qui
    peut contenir un bout de la clé. `kind` dit quoi en faire :

        busy        trop de demandes : attendre, puis passer au suivant
        down        injoignable ou en panne : passer au suivant
        refused     clé, droits, crédit, modèle : insister ne changerait rien
        lost        il a répondu, mais rien qui serve
    """

    def __init__(self, kind, text, status=0):
        super().__init__(text)
        self.kind, self.status = kind, status


class Answer(BaseModel):
    """La forme d'une réponse. Aucun fournisseur n'a le droit d'y ajouter un champ."""

    model_config = ConfigDict(json_schema_extra={"additionalProperties": False})


class _Stay(urllib.request.HTTPRedirectHandler):
    """Ne suit aucune redirection : la clé partirait avec."""

    def redirect_request(self, *_):
        return None


_open = urllib.request.build_opener(_Stay).open


# --------------------------------------------------------------------------
# les adaptateurs
# --------------------------------------------------------------------------

class Provider:
    """Un fournisseur au protocole « chat completions », celui de presque tous."""

    id = name = variable = base = keys = ""
    path, listing = "/chat/completions", "/models"

    # ce qui part

    def headers(self, key, path):
        return {"Authorization": f"Bearer {key}"}

    def limits(self, most, temperature):
        """La longueur de la réponse, et ce qui ne se règle pas pareil partout."""
        return {"max_tokens": most + THOUGHT}

    def body(self, model, form, system, prompt, most, temperature):
        return {"model": model, **self.limits(most, temperature),
                "messages": [{"role": "system", "content": system},
                             {"role": "user", "content": prompt}],
                "response_format": {"type": "json_schema", "json_schema": {
                    "name": form.__name__, "schema": self.schema(form), "strict": True}}}

    def schema(self, form):
        return form.model_json_schema()

    # ce qui revient

    def text(self, reply):
        """Le texte de la réponse."""
        choice = reply["choices"][0]
        if choice["message"].get("refusal"):
            raise Fault("lost", "il refuse de répondre")
        if choice.get("finish_reason") == "length":
            raise Fault("lost", "sa réponse est coupée")
        content = choice["message"]["content"]
        if isinstance(content, list):            # la réflexion d'abord, puis la réponse
            content = "".join(part["text"] for part in content if part.get("type") == "text")
        return content

    def sort(self, reply):
        """Les modèles qui savent répondre dans une forme donnée, d'après la liste du fournisseur."""
        return [one["id"] for one in reply["data"]]

    def fault(self, status, raw):
        """Ce que vaut un refus du serveur."""
        kind = ("busy" if status == 429 and not SPENT.search(raw) else
                "down" if status == 408 or status >= 500 else "refused")
        code = _code(raw)
        spent = "crédit ou quota épuisé" if status == 429 and kind == "refused" else ""
        return Fault(kind, console.answered(status, spent) + (f" ({code})" if code else ""), status)

    # les échanges

    def call(self, path, key, body=None, timeout=180):
        """Une demande au serveur. Renvoie sa réponse, ou lève une Fault."""
        if not re.fullmatch("[!-~]+", key):
            raise Fault("refused", f"{self.variable} contient un signe qu'une clé n'a pas", 401)
        request = urllib.request.Request(
            self.base + path, None if body is None else json.dumps(body).encode(),
            {"User-Agent": "machine-a-fiches/1.0", "Content-Type": "application/json",
             **self.headers(key, path)})
        try:
            with _open(request, timeout=timeout) as response:
                reply = json.loads(response.read(HEAVIEST))
        except urllib.error.HTTPError as exc:
            try:
                raw = exc.read(100_000).decode("utf-8", "replace")
            except (OSError, http.client.HTTPException):
                raw = ""
            raise self.fault(exc.code, raw) from None
        except (OSError, http.client.HTTPException):
            raise Fault("down", "injoignable") from None
        except ValueError:
            raise Fault("lost", "sa réponse est illisible") from None
        # une panne en cours de route arrive parfois sous un code 200
        if isinstance(reply, dict) and isinstance(reply.get("error"), dict):
            status = reply["error"].get("code")
            raise self.fault(status if type(status) is int else 502, json.dumps(reply))
        return reply

    def models(self, key):
        """Les modèles que cette clé ouvre."""
        try:
            return self.sort(self.call(self.listing, key, timeout=10))
        except (LookupError, TypeError, AttributeError):
            raise Fault("lost", "sa liste de modèles est illisible") from None

    def answer(self, key, model, form, system, prompt, most, temperature, timeout=180):
        """Une réponse, dans la forme `form`, une classe `Answer`."""
        reply = self.call(self.path, key, self.body(model, form, system, prompt, most, temperature),
                          timeout)
        try:
            text = self.text(reply)
            # certains l'enrobent de quelques mots malgré la consigne
            return form.model_validate_json(text[text.index("{"):text.rindex("}") + 1])
        except (LookupError, TypeError, AttributeError, ValueError):
            raise Fault("lost", "sa réponse n'a pas la forme demandée") from None


def _code(raw):
    """Le nom que le fournisseur donne à une panne, comme `tier_not_allowed`. Rien d'autre de sa
    réponse n'est montré."""
    try:
        reply = json.loads(raw)
        reply = reply[0] if isinstance(reply, list) else reply
        error = reply.get("error", reply)
        details = error.get("details")
        inner = details.get("error_code") if isinstance(details, dict) else None
        names = (inner, error.get("code"), error.get("type"), error.get("status"))
    except (ValueError, LookupError, AttributeError):
        return ""
    return next((name.lower() for name in names if isinstance(name, str)
                 and re.fullmatch(r"[A-Za-z]+(_[A-Za-z]+)+", name) and len(name) < 60), "")


class Mistral(Provider):
    id, name, variable = "mistral", "Mistral", "MISTRAL_API_KEY"
    base, keys = "https://api.mistral.ai/v1", "https://console.mistral.ai/"

    def limits(self, most, temperature):
        # réglée pour lui, sur vingt-cinq fiches ; d'autres la refusent
        return {"max_tokens": most, "temperature": temperature}

    def sort(self, reply):
        return sorted({one["id"] for one in reply["data"]
                       if one["capabilities"]["completion_chat"] and not one.get("deprecation")})


class OpenAI(Provider):
    id, name, variable = "openai", "OpenAI", "OPENAI_API_KEY"
    base, keys = "https://api.openai.com/v1", "https://platform.openai.com/api-keys"

    def limits(self, most, temperature):
        return {"max_completion_tokens": most + THOUGHT}

    def sort(self, reply):
        # ponytail: sa liste ne dit pas ce que sait faire un modèle, on se fie à son nom. S'il en
        # passe un de trop, « Essayer » le dira ; à revoir quand elle donnera ses capacités.
        fit = [one for one in reply["data"] if re.match(r"(gpt-(?!3|4($|-))|o\d)", one["id"]) and not
               re.search(r"audio|realtime|image|tts|transcribe|search|instruct|codex|research|live|-pro",
                         one["id"])]
        return [one["id"] for one in sorted(fit, key=lambda one: -one.get("created", 0))]


class Anthropic(Provider):
    id, name, variable = "anthropic", "Anthropic", "ANTHROPIC_API_KEY"
    base, keys = "https://api.anthropic.com/v1", "https://platform.claude.com/settings/keys"
    path, listing = "/messages", "/models?limit=1000"

    def headers(self, key, path):
        return {"x-api-key": key, "anthropic-version": "2026-10-21"}

    def body(self, model, form, system, prompt, most, temperature):
        # sans température : cette version de l'API la refuse
        return {"model": model, "max_tokens": most + THOUGHT, "system": system,
                "messages": [{"role": "user", "content": prompt}],
                "output_config": {"format": {"type": "json_schema", "schema": self.schema(form)}}}

    def text(self, reply):
        if reply["stop_reason"] == "refusal":
            raise Fault("lost", "il refuse de répondre")
        if reply["stop_reason"] == "max_tokens":
            raise Fault("lost", "sa réponse est coupée")
        return [part["text"] for part in reply["content"] if part["type"] == "text"][-1]

    def sort(self, reply):
        return [one["id"] for one in reply["data"] if one.get("lifecycle", "active") == "active"
                and ((one.get("capabilities") or {}).get("structured_outputs") or {}).get("supported")]


class Gemini(Provider):
    id, name, variable = "gemini", "Google Gemini", "GEMINI_API_KEY"
    base, keys = ("https://generativelanguage.googleapis.com/v1beta",
                  "https://aistudio.google.com/apikey")
    # il écrit par sa porte compatible, mais seule sa propre liste dit ce que sait un modèle
    path, listing = "/openai/chat/completions", "/models?pageSize=1000"

    def headers(self, key, path):
        return {"x-goog-api-key": key} if path == self.listing else super().headers(key, path)

    def limits(self, most, temperature):
        return {}

    def schema(self, form):
        """Le même schéma, sans renvois : sa porte compatible ne promet pas de les suivre."""
        def flat(node):
            if isinstance(node, list):
                return [flat(one) for one in node]
            if not isinstance(node, dict):
                return node
            if "$ref" in node:
                return flat(known[node["$ref"].rpartition("/")[2]])
            return {name: flat(one) for name, one in node.items() if name != "$defs"}
        whole = form.model_json_schema()
        known = whole.get("$defs", {})
        return flat(whole)

    def sort(self, reply):
        names = [one["name"].removeprefix("models/") for one in reply["models"]
                 if "generateContent" in one.get("supportedGenerationMethods", ())]
        return [name for name in names if name.startswith("gemini-") and not
                re.search(r"tts|image|embedding|live|audio|robotics|computer", name)]

    def fault(self, status, raw):
        # une mauvaise clé lui vaut un 400, comme une demande mal faite
        return super().fault(401 if status == 400 and "API key" in raw else status, raw)


class OpenRouter(Provider):
    id, name, variable = "openrouter", "OpenRouter", "OPENROUTER_API_KEY"
    base, keys = "https://openrouter.ai/api/v1", "https://openrouter.ai/settings/keys"
    listing = "/models/user"             # `/models` répond même sans clé

    def body(self, *told):
        # seulement chez ceux qui respectent la forme demandée
        return {**super().body(*told), "provider": {"require_parameters": True}}

    def sort(self, reply):
        today = date.today().isoformat()
        return sorted(one["id"] for one in reply["data"]
                      if "structured_outputs" in (one.get("supported_parameters") or ())
                      and one["architecture"]["output_modalities"] == ["text"]
                      and not one["id"].endswith(":batch")
                      and (one.get("expiration_date") or "9") > today)


PROVIDERS = {one.id: one for one in (Mistral(), OpenAI(), Anthropic(), Gemini(), OpenRouter())}


# --------------------------------------------------------------------------
# ce qu'on sait d'eux
# --------------------------------------------------------------------------

_lists = {}


def key(identifier):
    return config.secret(PROVIDERS[identifier].variable)


def voices():
    """Les fournisseurs que le programme connaît, dans leur ordre."""
    return [one for one in config.voices() if one["id"] in PROVIDERS]


def models(identifier, fresh=False):
    """Les modèles qu'ouvre la clé d'un fournisseur, relus une fois par jour, ou tout de suite avec
    `fresh`. Lève une Fault s'il ne les donne pas."""
    held = key(identifier)
    known = _lists.get(identifier)
    if fresh or not known or known["key"] != held or known["until"] < time.time():
        known = {"key": held, "until": time.time() + FRESH, "models": [], "fault": None}
        try:
            known["models"] = PROVIDERS[identifier].models(held)
        except Fault as exc:
            known.update(until=time.time() + STALE, fault=exc)
        _lists[identifier] = known
    if known["fault"]:
        raise known["fault"]
    return known["models"]


def look(identifiers, fresh=False):
    """Les listes de plusieurs fournisseurs, lues ensemble : {identifiant: (modèles, panne)}."""
    def one(identifier):
        try:
            return models(identifier, fresh), None
        except Fault as exc:
            return [], exc
    with ThreadPoolExecutor(len(PROVIDERS)) as pool:
        return dict(zip(identifiers, pool.map(one, identifiers)))


def _settle(identifier, model, exc=None):
    """Retient comment s'est passé le dernier échange, pour la machine et pour sa page."""
    memory.adjust(**{f"llm {identifier} {model}": json.dumps(
        {"at": time.time(), "kind": exc.kind if exc else "", "fault": str(exc or "")})})


def state(identifier, model):
    """Le dernier échange avec ce modèle : {at, kind, fault}, sans panne si `kind` est vide. None
    s'il n'y en a pas, ou si les clés ont changé depuis."""
    told = memory.setting(f"llm {identifier} {model}", "")
    if not told:
        return None
    told = json.loads(told)
    try:
        return told if told["at"] >= os.stat(config.ENV).st_mtime else None
    except OSError:
        return told


def _aside(identifier, model):
    told = state(identifier, model)
    # une panne à venir ne compte pas : le Raspberry Pi n'est pas à l'heure en démarrant
    return bool(told) and 0 <= time.time() - told["at"] < ASIDE.get(told["kind"], 0)


# --------------------------------------------------------------------------
# lui parler
# --------------------------------------------------------------------------

def ready(task="model", first=""):
    """À qui s'adresser, dans l'ordre : [(fournisseur, modèle)]. Ceux qui viennent de tomber en
    panne passent derrière les autres. `first` passe devant tous, sous la forme
    « fournisseur:modèle », ou le seul nom d'un modèle de Mistral."""
    found = [(one["id"], one[task] or one["model"]) for one in voices() if one["on"]]
    found.sort(key=lambda one: _aside(*one))
    if first:
        identifier, _, model = first.partition(":")
        found.insert(0, (identifier, model) if identifier in PROVIDERS else ("mistral", first))
    return [(PROVIDERS[identifier], model) for identifier, model in dict.fromkeys(found)
            if model and key(identifier)]


def _once(one, model, *told):
    try:
        found = one.answer(key(one.id), model, *told)
    except Fault as exc:
        _settle(one.id, model, exc)
        raise
    _settle(one.id, model)
    return found


def _patiently(one, model, *told):
    """La réponse d'un fournisseur, en attendant s'il a trop de demandes."""
    for attempt, delay in enumerate(RETRY_DELAYS, 1):
        try:
            return _once(one, model, *told)
        except Fault as exc:
            if exc.kind != "busy":
                raise
        console.log(f"Trop de demandes à {one.name} : nouvel essai dans {delay} s "
                    f"({attempt} sur {len(RETRY_DELAYS)})")
        time.sleep(delay)
    return _once(one, model, *told)


def ask(form, system, prompt, most, temperature, task="model", first=""):
    """Pose une question et renvoie la réponse, dans la forme `form`, une classe `Answer`.

    `most` est la longueur de la réponse, en jetons. `task` dit quel modèle prendre chez chacun :
    « model », ou « decider » pour celui de la décision. Le premier qui répond l'emporte.
    """
    able = ready(task, first)
    if not able:
        raise RuntimeError("aucune voix en service n'a de clé et de modèle : en choisir une sur la page, "
                           "« Ses voix », et mettre sa clé dans .env, comme MISTRAL_API_KEY=…")
    faults = []
    for rank, (one, model) in enumerate(able, 1):
        try:
            return _patiently(one, model, form, system, prompt, most, temperature)
        except Fault as exc:
            faults.append(f"{one.name} : {exc}")
            if rank < len(able):
                console.log(f"{one.name} ({model}) : {exc}. Elle s'adresse à {able[rank][0].name}")
    raise RuntimeError(faults[0] if len(faults) == 1 else
                       "aucune voix n'a répondu. " + " ; ".join(faults))


class Presence(Answer):
    phrase: str


def try_out(identifier, model):
    """Pose une petite question à un modèle, une seule fois. Renvoie sa phrase, ou lève une Fault.
    C'est le seul moyen de savoir : un fournisseur liste aussi des modèles que l'abonnement refuse."""
    return _once(PROVIDERS[identifier], model, Presence, "Tu es une machine qui rêve. Tu réponds en français.",
                 "Dis en une phrase, de moins de douze mots, que tu es là.", 200, 0.7, 60).phrase.strip()[:300]


def add_model(ap):
    """L'option d'une commande qui interroge un modèle."""
    ap.add_argument("-m", "--modele", "--mistral", default="", metavar="NOM",
                    help="modèle à essayer d'abord, cette fois : « fournisseur:modèle », ou le nom d'un "
                         "modèle de Mistral (d'ordinaire, ceux réglés sur la page)")


def main():
    ap = console.parser(__doc__)
    ap.add_argument("--essayer", action="store_true", help="poser une vraie question à chacun")
    args = ap.parse_args()
    ones = voices()
    lists = look([one["id"] for one in ones if key(one["id"])])
    for one in ones:
        name = PROVIDERS[one["id"]].name
        if one["id"] not in lists:
            print(f"{name} : pas de clé ({PROVIDERS[one['id']].variable} dans .env)")
            continue
        found, exc = lists[one["id"]]
        print(f"{name} : {'en service' if one['on'] else 'éteint'}, {one['model'] or 'aucun modèle choisi'}, "
              + (str(exc) if exc else f"{len(found)} modèles possibles"))
        if args.essayer and one["model"]:
            try:
                print(f"  il répond : {try_out(one['id'], one['model'])}")
            except Fault as exc:
                print(f"  il ne répond pas : {exc}")


if __name__ == "__main__":
    console.run(main)
