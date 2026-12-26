#!/usr/bin/env python3
"""
Ce que la fiche sait de vrai.

Le modèle rêve, il ne renseigne pas : un chiffre, une date ou une citation de sa
main ne vaudraient rien. Tout ce qu'une fiche affirme vient donc d'ici, déjà
rédigé, et s'imprime tel quel avec sa source :

    l'instant            ce que mesure `senses.py`, mis en phrases
    un jour comme lui    l'éphéméride de Wikipédia
    le mot géant         son étymologie, au Wiktionnaire
    `facts.json`         des faits et des citations vérifiés un par un

Le modèle choisit de quoi partir, il ne réécrit rien. Sans réseau, il reste la
première ligne et la dernière.

    python -m machine.facts             # ce que la machine pourrait affirmer maintenant
"""
import json
import os
import random
import re
import urllib.parse
import urllib.request
from datetime import datetime

from machine import console, senses
from machine.field_note import span

PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "facts.json")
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
# le choix
# --------------------------------------------------------------------------

def collection():
    with open(PATH, encoding="utf-8") as fh:
        return json.load(fh)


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

    known = [fact for fact in collection() if fact["text"] not in avoid]
    random.shuffle(known)
    apt = [fact for fact in known if any(w in fact["text"].lower() for w in here)][:3]
    known = apt + [fact for fact in known if fact not in apt][:6]
    live = measured(context)
    past = senses.attempt("l'éphéméride", lambda: that_day(today), [])
    past = [fact for fact in past if fact["text"] not in avoid]
    old = senses.attempt("le calendrier", lambda: republican_day(today), [])
    return (random.sample(live, min(4, len(live))) + random.sample(past, min(4, len(past)))
            + old + known)


def main():
    from machine import decider

    console.parser(__doc__).parse_args()
    context = decider.gather_context()
    print(sun(context) or "Le soleil : on ne sait pas.")
    for fact in gather(context):
        print("-", fact.get("figure", "·"), "|", fact["text"], f"({fact['source']})")


if __name__ == "__main__":
    console.run(main)
