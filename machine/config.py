"""
Les réglages de cette machine : ses journaux, les mots qu'elle écarte, les fournisseurs de
modèles qui la font parler, son caractère, son rythme, sa position. Tout tient dans `config.json`,
à la racine, que la page écrit et qui n'est pas publié. Seuls les secrets restent dans `.env`.

S'il n'existe pas, il est créé d'après `defaults.json`. Ensuite il fait seul autorité : une
mise à jour du programme peut changer `defaults.json`, jamais les réglages de quelqu'un.

La machine et sa page le relisent dès qu'il change, et l'écrivent d'un seul coup : une coupure
de courant ne laisse pas un fichier à moitié écrit. Abîmé par une retouche à la main, il n'est
pas écrasé : on suit la dernière configuration lisible, et la page dit ce qui cloche.

Avant chaque changement, la version en place est gardée à côté, sous le nom de `config.json.1` ;
les dix dernières restent, pour y revenir. `facts.json` s'écrit de la même façon (`store()`).
"""
import fcntl
import json
import os
import re
import shutil
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime
from functools import lru_cache
from unicodedata import combining, normalize
from urllib.parse import urlsplit

from dotenv import dotenv_values

from machine import ROOT, console, field_note, memory

_HERE = os.path.dirname(os.path.abspath(__file__))
PATH = os.path.join(ROOT, "config.json")
ORIGIN = os.path.join(_HERE, "defaults.json")
ENV = os.path.join(ROOT, ".env")
COPIES = 10                  # versions précédentes gardées à côté du fichier

# Les portées d'un journal : un, plusieurs, et leur part des nouvelles. Une ligne de plus ici
# suffit à en ouvrir une autre.
SCOPES = {"local": ("local", "Journaux locaux", 2),
          "nation": ("national", "Journaux nationaux", 1),
          "world": ("international", "Journaux internationaux", 1)}
# où une liste de mots regarde
PLACES = {"title": "dans le titre", "all": "dans le titre, le résumé ou la rubrique"}

NAME_MAX, URL_MAX, WORD_MAX = 40, 500, 60
PAPERS_MAX, FEEDS_MAX, FILTERS_MAX, WORDS_MAX = 60, 5, 20, 500
MINUTES = 15, 1440
# le renouvellement des faits (`refresh.py`) : en marche ou non, tous les combien, et le dernier
RENEW, RENEW_DAYS, RENEWED = "FACTS_REFRESH_ENABLED", "FACTS_REFRESH_INTERVAL_DAYS", "FACTS_LAST_REFRESH"
DAYS = 1, 365
# ce que le programme connaît ; le reste d'un fichier est gardé, et montré tel quel
KNOWN = {"papers", "filters", "llm", "personality", "interval", "per_day", "position", RENEW,
         RENEW_DAYS, RENEWED}
_SECRET = re.compile(r"(?<![a-z])(cle|key|secret|token|password|mot_?de_?passe)s?(?![a-z])")

_seen = {"stamp": None, "data": None, "fault": "", "adopted": None}


# --------------------------------------------------------------------------
# les mots écartés
# --------------------------------------------------------------------------

@lru_cache(maxsize=8192)
def fold(text):
    """Un texte sans accents ni majuscules, pour comparer."""
    text = normalize("NFD", text.lower().replace("’", "'").replace("œ", "oe").replace("æ", "ae"))
    return "".join(c for c in text if not combining(c))


@lru_cache(maxsize=2048)
def pattern(word):
    """Ce qu'un mot écarté reconnaît, dans un texte passé par `fold()` :

        guerre      le mot, et son pluriel
        bombard*    tout ce qui commence ainsi
        direct…     un titre qui commence par là
        … ?         un titre qui finit par là

    Renvoie (clé, expression). Chercher d'abord la clé, qui y figure toujours, va dix fois
    plus vite que l'expression.
    """
    told, word = word, fold(word).replace("...", "…").strip()
    core = word.strip("… ")
    if not re.search(r"\w\w|[^\w\s*.,;:'’-]", core):
        raise RuntimeError(f"« {told} » est trop court : il écarterait presque tout.")
    if core.count("*") > 2:
        raise RuntimeError(f"« {told} » a trop d'étoiles : une au début, une à la fin.")
    text = r"\s+".join(re.escape(part).replace(r"\*", r"\w*") for part in core.split())
    if core[0].isalnum():
        text = r"\b" + text
    if core[-1].isalnum():
        text += r"[sx]?\b"
    return max(re.split(r"[*\s]+", core), key=len), re.compile(
        (r"^\W*" if word.endswith("…") else "") + text
        + (r"\W*$" if word.startswith("…") else ""), re.M)


# --------------------------------------------------------------------------
# ce qui peut s'enregistrer
# --------------------------------------------------------------------------

def _named(one, others):
    name = one["name"]
    if not isinstance(name, str) or not 0 < len(name.strip()) <= NAME_MAX:
        raise RuntimeError(f"Il faut un nom, de {NAME_MAX} signes au plus.")
    if not {ord(c) for c in field_note.french(name)} <= field_note._true(24).coverage:
        raise RuntimeError("Ce nom contient un signe que l'imprimante ne sait pas écrire.")
    if any(fold(name) == fold(other["name"]) for other in others):
        raise RuntimeError(f"« {name} » existe déjà.")
    if not re.fullmatch(r"\w{0,60}", one["id"]):       # vide tant qu'il n'est pas enregistré
        raise RuntimeError(f"L'identifiant « {one['id']} » est mal écrit.")


def address(url):
    """Vrai pour une adresse que la machine peut demander."""
    try:
        parts = urlsplit(url)
        parts.port
    except (ValueError, AttributeError):
        return False
    return (parts.scheme in ("http", "https") and bool(parts.hostname) and len(url) <= URL_MAX
            and bool(re.fullmatch("[!-~]+", url)))


def check_paper(one, others=()):
    """Lève une RuntimeError, à montrer telle quelle, si ce journal ne peut pas servir."""
    _named(one, others)
    if one["scope"] not in SCOPES:
        raise RuntimeError("Un journal est local, national ou international.")
    if type(one["minutes"]) is not int or not MINUTES[0] <= one["minutes"] <= MINUTES[1]:
        raise RuntimeError("Un journal se relit toutes les 15 à 1 440 minutes, soit un jour entier.")
    if not 0 < len(one["feeds"]) <= FEEDS_MAX:
        raise RuntimeError(f"Il faut l'adresse d'un flux, et {FEEDS_MAX} au plus.")
    for url in one["feeds"]:
        if not address(url):
            raise RuntimeError(f"« {url} » n'est pas une adresse. Elle commence par https:// et ne "
                               "contient ni espace ni accent.")
        for other in others:
            if url in other["feeds"]:
                raise RuntimeError(f"« {other['name']} » lit déjà {url}.")


def check_filter(one, others=()):
    """De même, pour une liste de mots."""
    _named(one, others)
    if one["where"] not in PLACES:
        raise RuntimeError("Une liste regarde dans le titre seul, ou partout.")
    words = [*one["words"], *one["off"]]
    if len(words) > WORDS_MAX:
        raise RuntimeError(f"Une liste tient en {WORDS_MAX} mots.")
    for word in words:
        if len(word) > WORD_MAX:
            raise RuntimeError(f"« {word[:WORD_MAX]}… » est trop long : {WORD_MAX} signes au plus.")
        pattern(word)


def check_voice(one, others=()):
    """De même, pour un fournisseur de modèles. Celui que `llm.py` ne connaît pas est gardé."""
    if not re.fullmatch(r"\w{1,60}", one["id"]):
        raise RuntimeError(f"L'identifiant « {one['id']} » est mal écrit.")
    for model in (one.get("model", ""), one.get("decider", "")):
        if not re.fullmatch(r"[\w./:@+~-]{0,200}", model, re.A):
            raise RuntimeError(f"« {model[:60]} » n'est pas le nom d'un modèle.")


def check_position(text):
    """Vide, ou « latitude,longitude »."""
    try:
        latitude, longitude = (float(part) for part in text.split(",")) if text else (0, 0)
    except ValueError:
        latitude = 99
    if not (abs(latitude) <= 90 and abs(longitude) <= 180):
        raise RuntimeError("Une position s'écrit « 45.4,4.4 » : la latitude, puis la longitude.")


def check_days(days):
    """Le nombre de jours entre deux renouvellements des faits."""
    if type(days) is not int or not DAYS[0] <= days <= DAYS[1]:
        raise RuntimeError(f"Ses faits se renouvellent tous les {DAYS[0]} à {DAYS[1]} jours, en jours entiers.")


CHECKS = {"papers": (check_paper, PAPERS_MAX), "filters": (check_filter, FILTERS_MAX),
          "llm": (check_voice, 60)}


def _check(data):
    """Une configuration entière. Ce qui manque ou n'a pas la bonne forme la rend illisible."""
    for name, (check, most) in CHECKS.items():
        ones = data[name] if name != "llm" else data.get(name, [])     # il est venu plus tard
        if len(ones) > most or len({one["id"] for one in ones} - {""}) < len(ones):
            raise RuntimeError(f"Il y a trop d'éléments, ou deux fois le même, dans « {name} ».")
        for i, one in enumerate(ones):
            check(one, ones[:i])
            bool(one["on"])
    for name, kind in (("personality", str), ("interval", (int, float)), ("per_day", int),
                       ("position", str)):
        if not isinstance(data.get(name, kind() if callable(kind) else 0), kind):
            raise RuntimeError(f"« {name} » est mal écrit.")
    # venus plus tard : absents ou vides, ils valent ceux du début
    if not isinstance(data.get(RENEW), (bool, type(None))):
        raise RuntimeError(f"« {RENEW} » vaut true ou false.")
    if data.get(RENEW_DAYS) is not None:
        check_days(data[RENEW_DAYS])
    if data.get(RENEWED) is not None:
        datetime.fromisoformat(data[RENEWED])


# --------------------------------------------------------------------------
# le fichier
# --------------------------------------------------------------------------

@contextmanager
def _lock():
    """Un seul écrit à la fois, dans ce programme ou un autre."""
    token = os.open(_HERE, os.O_RDONLY)
    try:
        fcntl.flock(token, fcntl.LOCK_EX)
        yield
    finally:
        os.close(token)


def origin():
    """La configuration du début, telle que publiée avec le programme."""
    with open(ORIGIN, encoding="utf-8") as fh:
        return json.load(fh)


def _load():
    """La configuration, relue si le fichier a changé. None s'il n'existe pas."""
    try:
        state = os.stat(PATH)
    except FileNotFoundError:
        return None
    stamp = PATH, state.st_ino, state.st_mtime_ns, state.st_size
    if stamp != _seen["stamp"]:
        same = _seen["stamp"] and _seen["stamp"][0] == PATH
        try:
            with open(PATH, encoding="utf-8") as fh:
                data = json.load(fh)
            _check(data)
            _seen.update(stamp=stamp, data=data, fault="")
        except (ValueError, LookupError, TypeError, AttributeError, RuntimeError) as exc:
            why = console.why(exc if isinstance(exc, (ValueError, RuntimeError)) else ValueError())
            _seen.update(stamp=stamp, data=same and _seen["data"] or origin(), fault=why)
            console.log(f"config.json ne se lit pas ({why}) : la machine s'en tient à la "
                        f"configuration {'précédente' if same else 'd’origine'}")
    return _seen["data"]


def _keep_copy(path):
    """Met de côté la version en place, et pousse les autres d'un rang."""
    if os.path.exists(path):
        for rank in range(COPIES - 1, 0, -1):
            if os.path.exists(f"{path}.{rank}"):
                os.replace(f"{path}.{rank}", f"{path}.{rank + 1}")
        shutil.copy2(path, path + ".1")              # sa date dit de quand elle est
        os.chmod(path + ".1", 0o600)


def store(path, data, check, keep=True):
    """Remplace un fichier JSON d'un seul coup. Le nouveau s'écrit à côté, se relit et passe par
    `check` ; alors seulement l'ancien est mis de côté et cède la place."""
    beside = path + ".tmp"
    with open(os.open(beside, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w",
              encoding="utf-8") as fh:
        os.fchmod(fh.fileno(), 0o600)        # la position ne regarde que son propriétaire
        json.dump(data, fh, ensure_ascii=False, indent=1)
        fh.write("\n")
        fh.flush()
        os.fsync(fh.fileno())
    with open(beside, encoding="utf-8") as fh:
        check(json.load(fh))
    if keep:
        _keep_copy(path)
    os.replace(beside, path)


def _write(data):
    store(PATH, data, _check, keep=not _seen["fault"])
    _load()                  # ce qu'on vient d'écrire est la dernière configuration lisible


def change(edit):
    """Applique `edit` à la configuration et l'enregistre, si le résultat se tient."""
    with _lock():
        data = deepcopy(_load() or origin())
        if os.path.exists(PATH) and _seen["fault"]:
            raise RuntimeError(f"config.json ne se lit pas ({_seen['fault']}). Rien n'est "
                               "enregistré, pour ne pas l'écraser.")
        edit(data)
        _check(data)
        if data != _seen["data"] or not os.path.exists(PATH):
            _write(data)


def _adopt():
    """Avant `config.json`, trois réglages étaient dans la base : ils viennent ici, une fois."""
    old = {name: kind(value) for name, kind in
           (("personality", str), ("interval", float), ("per_day", int))
           if (value := memory.setting(name, ""))}
    if old:
        change(lambda data: data.update({**old, **{k: data[k] for k in old if k in data}}))
        memory.adjust(**dict.fromkeys(old))


def current():
    """La configuration en vigueur. À lire, pas à modifier."""
    if _load() is None:
        with _lock():
            if _load() is None:
                _write(origin())
    if _seen["adopted"] != PATH:
        _seen["adopted"] = PATH
        if not _seen["fault"]:
            _adopt()
    return _load() or origin()


def fault():
    """Ce qui empêche de lire `config.json`, ou chaîne vide."""
    current()
    return _seen["fault"]


def _spare():
    """Garde à côté un fichier abîmé, avant de l'écrire de nouveau."""
    if _seen["fault"]:
        shutil.copyfile(PATH, PATH + ".abime")
        os.chmod(PATH + ".abime", 0o600)


def copies():
    """Les versions précédentes qui se lisent encore, la dernière d'abord : [(instant, contenu)].
    L'instant les désigne : leur rang, lui, change à chaque réglage."""
    found = []
    for rank in range(1, COPIES + 1):
        try:
            with open(f"{PATH}.{rank}", encoding="utf-8") as fh:
                stamp, data = os.fstat(fh.fileno()).st_mtime_ns, json.load(fh)
            _check(data)
            found.append((stamp, data))
        except (OSError, ValueError, LookupError, TypeError, AttributeError, RuntimeError):
            continue
    return found


def go_back(stamp):
    """Revient à une version précédente. Celle en place est gardée : on peut se raviser. La date
    du dernier renouvellement des faits, elle, ne recule pas : il a bien eu lieu."""
    fault()
    with _lock():
        data = dict(copies()).get(stamp)
        if data is None:
            raise RuntimeError("Cette version n'est plus là.")
        if (last := (_load() or {}).get(RENEWED)) != data.get(RENEWED):
            data = {**data, RENEWED: last}
        _spare()
        _write(data)


def private():
    """Réserve à leur propriétaire les fichiers qui portent une clé ou la position."""
    for path in (ENV, PATH, *(f"{PATH}.{rank}" for rank in range(1, COPIES + 1))):
        try:
            if os.stat(path).st_mode & 0o077:
                os.chmod(path, 0o600)
                console.log(f"{os.path.basename(path)} se lisait de tous les comptes : réservé au tien")
        except FileNotFoundError:
            pass
        except OSError as exc:
            console.log(f"{os.path.basename(path)} reste lisible par d'autres : {console.why(exc)}")


# --------------------------------------------------------------------------
# lire et régler
# --------------------------------------------------------------------------

def secret(name):
    """Une clé ou un mot de passe, ou chaîne vide. Une variable du terminal gagne sur `.env`, relu
    à chaque fois : une clé ajoutée vaut tout de suite."""
    return (os.environ.get(name) or dotenv_values(ENV, interpolate=False).get(name) or "").strip()


def papers():
    return current()["papers"]


def filters():
    return current()["filters"]


def voices():
    """Les fournisseurs de modèles, du premier essayé au dernier. Ceux dont le fichier ne parle
    pas encore se rangent à la fin, éteints."""
    first = origin().get("llm", [])
    ones = current().get("llm", first)
    told = {one["id"] for one in ones}
    return [{"model": "", "decider": "", **one, **more} for some, more in (
        (ones, {}), ([one for one in first if one["id"] not in told], {"on": False})) for one in some]


def _leaves(value, path):
    if isinstance(value, dict) and value:
        for name, inside in value.items():
            yield from _leaves(inside, (*path, name))
    else:
        yield path, value


def others():
    """Les réglages que le programme ne connaît pas, jusqu'au bout des branches : [(chemin,
    valeur)]. Ce qui ressemble à une clé n'y est pas : voir `misplaced()`."""
    return [(path, value) for name, inside in current().items() if name not in KNOWN
            for path, value in _leaves(inside, (name,)) if not _is_secret(path, value)]


def _is_secret(path, value):
    if any(_SECRET.search(fold(name)) for name in path):
        return True
    if isinstance(value, dict):
        return any(_is_secret((name,), inside) for name, inside in value.items())
    if isinstance(value, list):
        return any(_is_secret((), inside) for inside in value)
    return isinstance(value, str) and bool(re.match(r"(sk-|AIza)\S{8}", value))


def misplaced():
    """Les entrées qui ressemblent à une clé : leur place est dans `.env`."""
    return [".".join(path) for name, inside in current().items()
            for path, value in _leaves(inside, (name,)) if _is_secret(path, value)]


def amend(values):
    """Change des réglages de `others()` : {chemin: valeur}. Rien ne se crée par là."""
    def edit(data):
        for path, value in values.items():
            inside = data
            for name in path[:-1]:
                inside = inside.get(name)
                if not isinstance(inside, dict):
                    inside = {}
            if path[-1] not in inside:
                raise RuntimeError(f"« {'.'.join(path)} » n'est plus dans le fichier.")
            inside[path[-1]] = value
    current()
    change(edit)


def setting(name, default):
    """Un réglage simple, du même type que sa valeur d'origine `default`."""
    value = current().get(name)
    return default if value is None else type(default)(value)


def position():
    """Où se trouve la machine, « latitude,longitude » : à défaut, la ville de `defaults.json`.
    Laissée vide, elle se passe du ciel."""
    return setting("position", origin()["position"])


def renewed():
    """Quand les faits ont été renouvelés pour la dernière fois, ou None."""
    last = setting(RENEWED, "")
    return datetime.fromisoformat(last).astimezone().replace(tzinfo=None) if last else None


def adjust(**values):
    """Retient des réglages simples. None rend à un réglage sa valeur d'origine."""
    def edit(data):
        data.update(values)
        for name in [name for name, value in values.items() if value is None]:
            del data[name]
    current()
    change(edit)


def put(kind, one):
    """Ajoute un journal (« papers ») ou une liste (« filters »), ou remplace celui du même
    identifiant. Sans identifiant, lui en donne un, tiré de son nom et gardé pour toujours."""
    def edit(data):
        ones = data[kind]
        if not one["id"]:
            slug = memory._slug(one["name"])
            taken = {"nouveau", "nouvelle", *(other["id"] for other in ones)}
            one["id"] = next(name for name in (slug, *(f"{slug}_{n}" for n in range(2, 999)))
                             if name not in taken)
        places = [i for i, other in enumerate(ones) if other["id"] == one["id"]]
        if places:
            ones[places[0]] = one
        else:
            ones.append(one)
    change(edit)


def drop(kind, identifier):
    """Retire un journal ou une liste."""
    change(lambda data: data.update({kind: [one for one in data[kind] if one["id"] != identifier]}))


def restore(kind):
    """Rend les journaux ou les listes d'origine. Si le fichier est abîmé, tout repart de
    l'origine, et il est gardé à côté."""
    if fault():
        with _lock():
            _spare()
            _write(origin())
    else:
        change(lambda data: data.update({kind: origin()[kind]}))
