#!/usr/bin/env python3
"""
Ce que la fiche sait de vrai.

Le modèle rêve, il ne renseigne pas : un chiffre, une date ou une citation de sa
main ne vaudraient rien. Tout ce qu'une fiche affirme vient donc d'ici, déjà
rédigé, et s'imprime tel quel avec sa source :

    l'instant            ce que mesure `senses.py`, mis en phrases
    les nouvelles        des titres de presse, lus par `news.py`, avec leur date, sauf
                         ceux qu'écartent les mots de `config.py`
    un jour comme lui    l'éphéméride de Wikipédia
    le mot géant         son étymologie, au Wiktionnaire
    `facts.json`         des faits et des citations : ceux du début, vérifiés un par un, et
                         ceux que `refresh.py` y ajoute, recopiés de Wikipédia

Le modèle choisit de quoi partir, il ne réécrit rien. Sans réseau, il reste l'instant,
les nouvelles déjà lues et `facts.json`.

    python -m machine.facts             # ce que la machine pourrait affirmer maintenant
"""
import json
import os
import random
import re
import textwrap
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from itertools import cycle, islice, zip_longest
from unicodedata import normalize

from machine import ROOT, config, console, memory, news, senses
from machine.field_note import HOLLOW, _true, french, span

# le recueil du début, publié avec le programme, et celui de cette machine, qui se renouvelle
ORIGIN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "facts.json")
PATH = os.path.join(ROOT, "facts.json")
MONTHS = ("janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août",
          "septembre", "octobre", "novembre", "décembre")

# échelle de Beaufort : vitesse maximale en km/h, nom, effets à terre
WIND = (
    (0, "calme", "la fumée monte tout droit"),
    (5, "très légère brise", "la fumée penche, les girouettes ne bougent pas"),
    (11, "légère brise", "on le sent sur le visage, les feuilles s'agitent"),
    (19, "petite brise", "les drapeaux flottent, les feuilles remuent sans cesse"),
    (28, "jolie brise", "les poussières s'envolent, les petites branches plient"),
    (38, "bonne brise", "la cime des arbres s'agite, les arbustes balancent"),
    (49, "vent frais", "on l'entend siffler, les parapluies se retournent"),
    (61, "grand frais", "tous les arbres balancent, on marche mal contre lui"),
    (74, "coup de vent", "des branches cassent"),
    (88, "fort coup de vent", "des tuiles s'envolent"),
    (102, "tempête", "les dégâts sont importants"),
    (117, "violente tempête", "les dégâts sont très importants"),
    (999, "ouragan", "c'est une catastrophe"),
)

# L'éphéméride compte surtout des batailles et des élections. On garde ce qui a
# été trouvé, montré ou envoyé quelque part, et jamais un drame : une fiche est
# trop légère pour en porter un.
WONDER = re.compile(
    r"découv|invent|premi|observ|publi|inaugur|lanc|sonde|fusée|éclips|comète|expédi"
    r"|représentation|brevet|photograph|opéra|symphon|roman|théâtre|film|cinéma|radio"
    r"|télé|vol |ballon|musée|jardin|biblioth|atterri|astéro|étoile|planète|satellite"
    r"|\blune\b|\bmars\b|horlog|calendrier|heure|record|ascension|pôle|paru|concert"
    r"|peint|statue|molière", re.I)
GRIM = re.compile(
    r"guerre|batail|attent|massac|mort|mour|décè|tué|tuent|assass|exécut|siège|armé"
    r"|bomb|terror|otage|génocid|nazi|hitler|\bss\b|pend[ua]|incend|catastroph|accident"
    r"|écras|séism|tremblement|victim|bless|condamn|prison|procès|esclav|invasion|envah"
    r"|troupe|milit|soldat|opération|général |révolt|révolution|insurr|émeute|républi"
    r"|parti |élect|président|ministre|\broi\b|reine|emper|empire|\bpape|traité|accord"
    r"|union|commission|gouvern|indépendan|annex|capitul|arrest|crim|meurt|suicid|viol"
    r"|juif|coloni|naufrag|épidém|séques|abdi|constitution|dissol|dissou|proclam"
    r"|manifest|grève|champion|match|équipe|vassal|attaque|squelette|ré[ff]\.", re.I)


def _get(url, **query):
    """Lit une réponse JSON de Wikimedia."""
    if query:
        url += "?" + urllib.parse.urlencode({"format": "json", "formatversion": 2,
                                             **query})
    request = urllib.request.Request(url, headers={"User-Agent": "machine-a-fiches/1.0"})
    with urllib.request.urlopen(request, timeout=15) as response:
        return json.load(response)


def _extract(site, title):
    """Le texte nu d'un article, chaîne vide s'il n'existe pas."""
    data = _get(f"https://{site}.org/w/api.php", action="query", prop="extracts",
                explaintext=1, redirects=1, titles=title)
    return data["query"]["pages"][0].get("extract", "")


# --------------------------------------------------------------------------
# l'instant
# --------------------------------------------------------------------------

def day_name(day):
    """« 1er janvier », « 24 décembre »."""
    return f"{'1er' if day.day == 1 else day.day} {MONTHS[day.month - 1]}"


def _minutes(clock):
    hours, minutes = clock.split(":")
    return int(hours) * 60 + int(minutes)


def sun(context):
    """Où en est le jour, à écrire sur la limite de la nuit. Vide sans la météo."""
    if "lever_du_soleil" not in context:
        return ""
    now, rise, set_ = (_minutes(context[key]) for key in
                       ("heure", "lever_du_soleil", "coucher_du_soleil"))
    if now < rise:
        return f"le soleil se lève dans {span(rise - now)}."
    if now < set_:
        return f"encore {span(set_ - now)} de jour."
    return f"soleil couché depuis {span(now - set_)}."


def measured(context):
    """Ce que la machine perçoit, mis en phrases. Ce qui manque est tu."""
    out = []

    def add(key, figure, text, source):
        if key in context:
            found = re.search(r"-?\d+", str(context[key]))
            out.append({"figure": figure(int(found[0]) if found else 0),
                        "text": text(int(found[0]) if found else 0), "source": source})

    def beaufort(speed):
        force = next(i for i, (top, *_) in enumerate(WIND) if speed <= top)
        _, name, effect = WIND[force]
        return f"Le vent, dehors. Force {force}, {name} : {effect}."

    add("vent", lambda n: f"{n} km/h", beaufort, "Open-Meteo, échelle de Beaufort")
    add("température_dehors", lambda n: f"{n} °C",
        lambda n: f"La température dehors, à cet instant. Ciel : {context['ciel']}.", "Open-Meteo")
    add("pression", lambda n: f"{n} hPa",
        lambda n: "La pression de l'air, ramenée au niveau de la mer. La moyenne est "
                  "de 1013.", "Open-Meteo")
    add("coucher_du_soleil",
        lambda n: span(_minutes(context["coucher_du_soleil"])
                       - _minutes(context["lever_du_soleil"])),
        lambda n: "La durée du jour, aujourd'hui, du lever au coucher du soleil.",
        "Open-Meteo")
    add("lune", lambda n: f"{n} %",
        lambda n: f"La part éclairée de la Lune. Phase : {context['lune'].split(',')[0]}.",
        "calcul de la machine")
    add("température_de_ton_processeur", lambda n: f"{n} °C",
        lambda n: "La température de la machine au moment d'écrire. Le papier, lui, "
                  "noircit à partir de 70.", "mesure de la machine")
    parts = _minutes(context["heure"]) * 1000 // 1440      # dix heures de cent minutes
    add("heure", lambda n: f"{parts // 100} h {parts % 100:02}",
        lambda n: "L'heure qu'il est, comptée comme sous la Révolution : dix heures par "
                  "jour, cent minutes par heure.", "Wikipédia, « Temps décimal »")
    return out


# --------------------------------------------------------------------------
# Wikipédia et le Wiktionnaire
# --------------------------------------------------------------------------

def _wonders(events):
    """Parmi les événements d'un jour, ceux qui valent d'être racontés."""
    kept = {}
    for event in events:
        text = re.sub(r"\s+", " ", event["text"]).strip(" .")
        if (event.get("year") and 25 <= len(text) <= 125 and "[" not in text
                and "(photo" not in text and WONDER.search(text)
                and not GRIM.search(text)):
            kept.setdefault(event["year"], text)
    return kept


def that_day(today):
    """Ce qui est arrivé un jour comme celui-ci, une autre année."""
    data = _get("https://api.wikimedia.org/feed/v1/wikipedia/fr/onthisday/all/"
                f"{today:%m/%d}")
    date = day_name(today)
    return [{"figure": str(year), "text": f"Un {date} : {text}.",
             "source": f"Wikipédia, « {date} »"}
            for year, text in _wonders(data["selected"] + data["events"]).items()]


def _republican(page):
    """« du soufre », lu dans « officiellement dénommé jour du soufre »."""
    found = re.search(r"officiellement dénommée?\W+jour ((?:du |de la |de l['’]|des )"
                      r"[^\W\d][\w -]{1,24}\w)", page)
    return found[1] if found else None


def republican_day(today):
    """Le calendrier révolutionnaire dédiait chaque jour à une plante ou un outil."""
    date = day_name(today)
    name = _republican(_extract("fr.wikipedia", date))
    return [{"text": f"Au calendrier républicain, le {date} était d'ordinaire le jour "
                     f"{name}.", "source": f"Wikipédia, « {date} »"}] if name else []


def _origin(page, limit=120):
    """La première phrase de l'étymologie française, coupée où elle respire."""
    french = page.partition("== Français ==")[2]
    line = french.partition("=== Étymologie ===")[2].strip().split("\n")[0]
    line = re.sub(r"\((Nom|Verbe|Adjectif|Adverbe|Date|Siècle)[^)]*\)\s*", "", line)
    dated = re.match(r"\((\d{3,4}|[XVI]+e siècle)\)\s*", line)
    line = re.sub(r"^(\([^)]*\)\s*)+", "", line)      # date, registre, domaine
    if not line or line.startswith("=") or "manquante" in line:
        return None
    # ni parenthèse ni guillemet laissés ouverts
    cuts = [m.start() for m in re.finditer(r"[.,;:](?= |$)|$", line)
            if m.start() <= limit and all(line[:m.start()].count(a) == line[:m.start()].count(b)
                                          for a, b in ("()", "«»"))]
    # une seule phrase : la suite discute, elle ne raconte plus
    stop = [cut for cut in cuts if line[cut:cut + 1] in (".", "")]
    if not cuts or max(cuts) < 8:
        return None
    line = line[:min(stop) if stop else max(cuts)]
    return (f", {dated[1]}" if dated else "") + f" : {line[0].lower()}{line[1:]}."


def etymology(word):
    """L'origine du mot crié sur la fiche, ou chaîne vide."""
    word = word.lower()
    for form in dict.fromkeys((word, re.sub("[sx]$", "", word))):
        origin = _origin(_extract("fr.wiktionary", form))
        if origin:
            return form.capitalize() + origin
    return ""


# --------------------------------------------------------------------------
# les nouvelles
# --------------------------------------------------------------------------

def roots(text):
    """Les mots d'un texte, réduits à ce qui ne change pas : « gelée » vaut « gelés »."""
    words = [w for w in re.findall(r"\w{4,}", text.lower()) if w not in HOLLOW]
    return {re.sub(r"[^a-z]", "", normalize("NFD", w)).rstrip("esx")[:5] for w in words} - {""}


def _alike(one, other):
    """Vrai si deux titres, réduits à leurs racines, racontent la même chose."""
    shared = len(one & other)
    return one == other or shared >= 3 and 2 * shared >= min(len(one), len(other))


def _watched(one, row):
    """Ce qu'une liste de mots regarde dans une nouvelle."""
    parts = ("title", "summary", "rubrics") if one["where"] == "all" else ("title",)
    return config.fold("\n".join(row[part] for part in parts))


def refused(row, filters):
    """La liste et le mot qui écartent une nouvelle, ou None."""
    for one in filters:
        if one["on"]:
            text = _watched(one, row)
            for word in one["words"]:
                key, pattern = config.pattern(word)
                if key in text and pattern.search(text):
                    return one["name"], word
    return None


def sift(rows, one):
    """Ce que chaque mot d'une liste reconnaît parmi ces nouvelles : {mot: rangs}. Même les
    mots en pause, pour savoir ce qu'ils arrêteraient."""
    texts, stopped = [_watched(one, row) for row in rows], {}
    for word in (*one["words"], *one["off"]):
        key, pattern = config.pattern(word)
        stopped[word] = {i for i, text in enumerate(texts) if key in text and pattern.search(text)}
    return stopped


def _dated(name, row):
    """D'où vient une nouvelle, et quand. Sans date, on dit quand on l'a lue."""
    when = datetime.fromisoformat(row["published"] or row["seen"])
    return (f"{name}, {'' if row['published'] else 'lu le '}{day_name(when)} à "
            f"{when.hour} h {when.minute:02}")


def headlines(count, avoid=()):
    """Des nouvelles à affirmer, une sur deux venue de la région (`config.SCOPES`). Celles
    que racontent plusieurs journaux ne comptent qu'une fois."""
    papers, filters = {one["id"]: one for one in config.papers() if one["on"]}, config.filters()
    rows = [(datetime.fromisoformat(row["published"] or row["seen"]), row)
            for row in memory.news() if row["paper"] in papers]
    shelves = {}
    for when, row in rows:
        # hors ligne tout vieillit ensemble, et reste ; un journal qui s'est tu s'efface
        if when > rows[0][0] - timedelta(days=7):
            shelves.setdefault(row["paper"], []).append(row)

    hands = {}
    for name, shelf in shelves.items():
        # un titre de chaque journal à tour de rôle, parmi ses huit derniers
        hand = list(islice((row for row in shelf if not refused(row, filters)), 8))
        hands.setdefault(papers[name]["scope"], []).append(random.sample(hand, len(hand)))
    piles = {scope: iter([row for turn in zip_longest(*random.sample(held, len(held)))
                          for row in turn if row]) for scope, held in hands.items()}

    chosen, told = [], [roots(text) for text in avoid]
    shares = {scope: share for scope, (*_, share) in config.SCOPES.items()}
    turns = [scope for i in range(max(shares.values())) for scope in shares if shares[scope] > i]
    turns = islice(cycle(turns), random.randrange(len(turns)), None)
    while piles and len(chosen) < count:
        scope = next(turns)
        for row in piles.get(scope, ()):
            words = roots(row["title"])
            if not any(_alike(words, other) for other in told):
                told.append(words)
                summary = textwrap.shorten(row["summary"], 220, placeholder="…")
                again = config.fold(summary).startswith(config.fold(row["title"].rstrip(".…")))
                chosen.append({"text": row["title"], "url": row["url"],
                               "source": _dated(papers[row["paper"]]["name"], row),
                               "summary": "" if again else summary})
                break
        else:
            piles.pop(scope, None)
    return chosen


# --------------------------------------------------------------------------
# le choix
# --------------------------------------------------------------------------

def origin():
    """Les faits du début, vérifiés à la main. Le programme n'y écrit jamais."""
    with open(ORIGIN, encoding="utf-8") as fh:
        return json.load(fh)


def own():
    """Les faits de cette machine. FileNotFoundError si rien n'a encore été renouvelé ; ValueError
    ou RuntimeError si une retouche à la main les a abîmés."""
    with open(PATH, encoding="utf-8") as fh:
        ones = json.load(fh)
    check(ones)
    return ones


def collection():
    """Les faits où puiser : les siens, ou ceux du début. Des faits abîmés n'arrêtent pas la
    machine ; le renouvellement suivant le signale, et n'y touche pas."""
    try:
        return own()
    except (FileNotFoundError, ValueError, RuntimeError):
        return origin()


def flaw(fact):
    """Ce qui empêche un fait d'entrer dans le recueil, ou chaîne vide."""
    if (not isinstance(fact, dict) or not {"text", "source", "url"} <= set(fact) <= {
            "figure", "text", "source", "url"} or not all(isinstance(v, str) for v in fact.values())):
        return "il n'a pas la bonne forme"
    if not fact["source"] or not fact["url"].startswith("https://"):
        return "il n'a pas de source"
    if not 0 < len(fact["text"]) <= news.LONGEST or fact["text"][-1] not in ".?!»":
        return "il est trop long, ou inachevé"
    shown = french(fact.get("figure", "") + fact["text"] + fact["source"])
    if not {ord(c) for c in shown} <= _true(24).coverage:
        return "l'imprimante ne sait pas l'écrire"
    return ""


def check(ones):
    """Lève une RuntimeError si ce recueil ne peut pas servir."""
    if not isinstance(ones, list) or not ones:
        raise RuntimeError("le recueil de faits est vide")
    for fact in ones:
        if why := flaw(fact):
            raise RuntimeError(f"un fait ne convient pas, {why} : {fact}")
    if len({fact["text"] for fact in ones}) < len(ones):
        raise RuntimeError("un fait figure deux fois dans le recueil")


def gather(context, avoid=()):
    """Une quinzaine d'informations où le modèle choisira ses points de départ.

    `context` vient de `decider.gather_context()` ; `avoid`, ce qui a déjà été
    imprimé récemment.
    """
    now, today = _minutes(context["heure"]), datetime.now()
    # ce qui parle du ciel ou de l'heure qu'il est passe devant
    here = re.findall(r"\w{4,}", context.get("ciel", ""))
    here += ["nuit"] * (not 360 <= now < 1260) + ["minuit"] * (now < 60)
    here += ["neuf heures"] * (1260 <= now < 1320)

    senses.attempt("l'actualité", news.refresh, None)
    fresh = headlines(8, avoid)
    # les nouvelles passent devant ; s'il n'y en a pas, le reste reprend toute la place
    few = 2 if len(fresh) > 4 else 4

    known = [fact for fact in collection() if fact["text"] not in avoid]
    random.shuffle(known)
    apt = [fact for fact in known if any(w in fact["text"].lower() for w in here)][:3]
    known = (apt + [fact for fact in known if fact not in apt][:6])[:3 if few == 2 else None]
    live = measured(context)
    past = senses.attempt("l'éphéméride", lambda: that_day(today), [])
    past = [fact for fact in past if fact["text"] not in avoid]
    old = senses.attempt("le calendrier", lambda: republican_day(today), [])
    return (fresh + random.sample(live, min(few, len(live)))
            + random.sample(past, min(few, len(past))) + old + known)


def main():
    from machine import decider

    console.parser(__doc__).parse_args()
    context = decider.gather_context()
    print(sun(context) or "Le soleil : on ne sait pas.")
    for fact in gather(context):
        print("-", fact.get("figure", "·"), "|", fact["text"], f"({fact['source']})")


if __name__ == "__main__":
    console.run(main)
