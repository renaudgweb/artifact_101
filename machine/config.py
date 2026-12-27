"""
Les réglages de cette machine : ses journaux, les mots qu'elle écarte, son caractère, son
rythme, sa position. Tout tient dans `config.json`, à la racine, que la page écrit et qui n'est
pas publié.

S'il n'existe pas, il est créé d'après `defaults.json`. Ensuite il fait seul autorité : une
mise à jour du programme peut changer `defaults.json`, jamais les réglages de quelqu'un.

La machine et sa page le relisent dès qu'il change, et l'écrivent d'un seul coup : une coupure
de courant ne laisse pas un fichier à moitié écrit. Abîmé par une retouche à la main, il n'est
pas écrasé : on suit la dernière configuration lisible, et la page dit ce qui cloche.
"""
import fcntl
import json
import os
import re
import shutil
from contextlib import contextmanager
from copy import deepcopy
from functools import lru_cache
from unicodedata import combining, normalize
from urllib.parse import urlsplit

from machine import ROOT, console, field_note, memory

_HERE = os.path.dirname(os.path.abspath(__file__))
PATH = os.path.join(ROOT, "config.json")
ORIGIN = os.path.join(_HERE, "defaults.json")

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


CHECKS = {"papers": (check_paper, PAPERS_MAX), "filters": (check_filter, FILTERS_MAX)}


def _check(data):
    """Une configuration entière. Ce qui manque ou n'a pas la bonne forme la rend illisible."""
    for name, (check, most) in CHECKS.items():
        ones = data[name]
        if len(ones) > most or len({one["id"] for one in ones} - {""}) < len(ones):
            raise RuntimeError(f"Il y a trop d'éléments, ou deux fois le même, dans « {name} ».")
        for i, one in enumerate(ones):
            check(one, ones[:i])
            bool(one["on"])
    for name, kind in (("personality", str), ("interval", (int, float)), ("per_day", int),
                       ("position", str)):
        if not isinstance(data.get(name, kind() if callable(kind) else 0), kind):
            raise RuntimeError(f"« {name} » est mal écrit.")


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


def _write(data):
    path = PATH + ".tmp"
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=1)
        fh.write("\n")
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(path, PATH)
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


# --------------------------------------------------------------------------
# lire et régler
# --------------------------------------------------------------------------

def papers():
    return current()["papers"]


def filters():
    return current()["filters"]


def setting(name, default):
    """Un réglage simple, du même type que sa valeur d'origine `default`."""
    value = current().get(name)
    return default if value is None else type(default)(value)


def position():
    """Où se trouve la machine, « latitude,longitude » : à défaut, la ville de `defaults.json`.
    Laissée vide, elle se passe du ciel."""
    return setting("position", origin()["position"])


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
            shutil.copyfile(PATH, PATH + ".abime")
            _write(origin())
    else:
        change(lambda data: data.update({kind: origin()[kind]}))
