#!/usr/bin/env python3
"""
La page de la machine : son rouleau, son journal, et tout ce qui se règle chez elle.

On y voit ses fiches, on lui en demande une, on l'imprime, on lit ce qui s'est passé, on
choisit ses journaux et les mots qu'elle écarte, les modèles qui la font parler, son
caractère, son rythme et sa ville.
La machine elle-même (`agent.py`) tourne à côté : fermer la page ne l'endort pas.

    python -m machine.web                          # sur cet ordinateur seulement
    python -m machine.web -a 0.0.0.0:8000          # depuis tous les appareils de la maison

Qui ouvre la page peut imprimer. Une ligne `MOT_DE_PASSE=…` dans `.env` réserve les
réglages à qui le connaît. Ne jamais la rendre accessible depuis Internet.
"""
import hmac
import ipaddress
import json
import logging
import math
import os
import random
import re
import socket
import threading
import time
from collections import Counter
from datetime import datetime
from urllib.parse import urlsplit

from flask import (Flask, abort, redirect, render_template, request, send_file,
                   send_from_directory, url_for)
from PIL import Image
from werkzeug.exceptions import HTTPException
from werkzeug.serving import make_server

from machine import (ROOT, agent, config, console, decider, facts, field_note, generator, llm,
                     memory, news, printer, refresh, senses)

BY_PAGE = 12
SUBJECT_MAX, PERSONALITY_MAX = 120, 3000

app = Flask(__name__)
app.jinja_env.filters["fr"] = field_note.french
app.jinja_env.trim_blocks = app.jinja_env.lstrip_blocks = True
app.config.update(port=printer.DEFAULT_DEVICE, vitesse=printer.DEFAULT_BAUD,
                  modele="")


# --------------------------------------------------------------------------
# qui a le droit d'entrer
# --------------------------------------------------------------------------

def _at_home(host):
    """Vrai pour une adresse chiffrée ou un nom de la maison. Un site d'Internet qui se
    ferait passer pour la machine (« DNS rebinding ») arriverait avec un vrai nom."""
    try:
        name = urlsplit("//" + host).hostname or ""
    except ValueError:                          # un crochet de travers
        return False
    try:
        return bool(ipaddress.ip_address(name))
    except ValueError:
        return "." not in name or name.endswith((".local", ".lan", ".home"))


# ce qui reste ouvert à toute la maison quand il y a un mot de passe ; le reste le demande
FREE = {"ask", "print_it"}


@app.before_request
def _guard():
    origin = request.headers.get("Origin")
    # Werkzeug vide `request.host` quand un nom lui déplaît, comme « a_b.example.com »
    host = request.host or request.headers.get("Host", "")
    if not _at_home(host) or (
            request.method == "POST" and origin and urlsplit(origin).netloc != host):
        abort(403)
    if request.method == "POST" and request.endpoint not in FREE and (
            word := config.secret("MOT_DE_PASSE")):
        told = request.authorization
        given = told.password if told and told.type == "basic" else None
        if given is None or not hmac.compare_digest(given.encode(), word.encode()):
            if given:
                time.sleep(1)                   # essayer tous les mots serait long
            return (render_template("word.html", title="Il faut le mot de passe.",
                                    text="Les réglages sont réservés à qui le connaît."), 401,
                    {"WWW-Authenticate": 'Basic realm="machine", charset="UTF-8"'})


@app.after_request
def _shield(response):
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'")
    return response


# --------------------------------------------------------------------------
# un travail à la fois
# --------------------------------------------------------------------------

_busy = threading.Lock()
_work = {"told": "", "since": "", "then": "/", "failure": "", "fact": None}


def _start(told, task):
    """Lance `task` à part et renvoie vers l'attente. Pendant ce temps, une autre demande
    ne lance rien : deux clics n'impriment pas deux fiches."""
    fact = _scatter(1)[0]        # lit la base : une panne ici ne doit pas laisser le verrou pris
    if _busy.acquire(blocking=False):
        _work.update(told=told, since=datetime.now().isoformat(timespec="seconds"),
                     failure="", fact=fact)

        def run():
            try:
                _work["then"] = task()
            except Exception as exc:
                console.log(f"demande abandonnée : {console.report(exc)}")
                _work["failure"] = console.why(exc)
            finally:
                _busy.release()
        threading.Thread(target=run, daemon=True).start()
    return redirect(url_for("waiting"))


# --------------------------------------------------------------------------
# ce que montrent les pages
# --------------------------------------------------------------------------

_sky = {"read": 0, "seen": {}}


def _world():
    """Ce que la machine perçoit. Relu tous les quarts d'heure, à part, avec les journaux
    dont c'est l'heure, et les faits s'ils doivent se renouveler : la page n'attend jamais."""
    def look():
        _sky.update(seen=senses.perceive())
        senses.attempt("l'actualité", news.refresh, None)
        senses.attempt("les faits", refresh.refresh, None)

    if time.time() - _sky["read"] > 900:
        _sky["read"] = time.time()
        threading.Thread(target=look, daemon=True).start()
    return {"heure": f"{datetime.now():%H:%M}", **_sky["seen"]}


def _hour(when):
    return f"{when.hour} h {when.minute:02}"


def _sentence(text):
    return text[:1].upper() + text[1:] + ("" if text[-1:] in ".!?" else ".")


def _day(when):
    year = "" if when.year == datetime.now().year else f" {when.year}"
    return facts.day_name(when) + year


@app.context_processor
def _common():
    """La nuit couvre l'écran comme elle couvre une fiche : même limite, même pente."""
    now, day = datetime.now(), (datetime.now().hour * 60 + datetime.now().minute) / 1440
    return {"hour": _hour(now), "sun": facts.sun(_world()) or "la nuit en est là.",
            "level": 2 * day % 1, "dusk": day >= 0.5,
            "tilt": field_note.lean(now.minute) / 2}


def _scatter(count, avoid=()):
    """Des faits à semer entre les sections, avec leur source : deux nouvelles sur trois
    tant qu'il y en a."""
    fresh = facts.headlines(-(-2 * count // 3), avoid)
    known = [fact for fact in facts.collection() if fact["text"] not in avoid]
    seeds = fresh + random.sample(known, min(count - len(fresh), len(known)))
    return random.sample(seeds, len(seeds))


def _paper(row):
    """L'image d'une fiche : sa largeur et sa hauteur en points, et sa longueur en centimètres."""
    path = os.path.join(ROOT, row["image_path"] or "")
    width, height = Image.open(path).size if os.path.isfile(path) else (0, 0)
    # l'ancienne imprimante, plus étroite, avait des points plus petits
    return width, height, height / (70.87 if width == field_note.PRINT_WIDTH else 79.9)


def _view(row):
    """Une fiche de la mémoire, prête à être montrée."""
    data, when = json.loads(row["content"]), datetime.fromisoformat(row["created_at"])
    width, height, cm = _paper(row)
    ruin = width == field_note.PRINT_WIDTH
    # les fiches d'avant le 27 décembre 2026 ne portent pas l'adresse de leurs faits, tous du début
    sources = {fact["text"]: fact["url"] for fact in facts.origin()}
    return {
        "id": row["id"], "title": row["title"], "printed": row["printed"], "when": when,
        "day": _day(when), "hour": _hour(when), "width": width, "height": height,
        # l'ancienne imprimante sortait des bandes plus étroites, de 48 mm au lieu de 72
        "scale": 1 if ruin else 2 / 3, "cm": cm,
        "word": field_note.giant(data) if ruin else "",
        "dreams": [*field_note._as_paragraphs(data.get("text")), data.get("emphasis"),
                   data.get("closing")],
        "notes": [{**note, "url": note.get("url") or sources.get(note["text"])}
                  for note in data.get("notes") or []],
        "etymology": data.get("etymology"),
    }


def _refusals(since, before="~"):
    """Pourquoi la machine s'est tue, la dernière raison d'abord."""
    return [row["line"].partition(" : ")[2] for row in memory.journal(10 ** 6, since, before)
            if row["line"].startswith("se tait : ")]


def _voices(line):
    """Une ligne du journal en morceaux [(voix, texte)]. Ce que la machine note est vrai ;
    les titres et les raisons que le modèle a écrits sont rêvés."""
    told = re.match(r"(se tait :|crée :) (.*)", line, re.S)
    if told:
        return [("true", told[1] + " "), ("dream", told[2])]
    return [("card" if part.startswith("fiche nº") else "dream" if part[0] == "«" else "true",
             part) for part in re.split(r"(« [^»]+ »|fiche nº \d+)", line) if part.strip()]


def _next_question():
    """Où en est la machine : endormie, en train de réfléchir, ou au repos jusqu'à…"""
    if not agent.awake():
        return "asleep", ""
    due = memory.setting("resting_since", 0.0) + agent.interval() * 60
    return ("resting", _hour(datetime.fromtimestamp(due))) if due > time.time() else (
        "thinking", "")


# --------------------------------------------------------------------------
# les pages
# --------------------------------------------------------------------------

@app.get("/")
def roll():
    before = request.args.get("avant", type=int)
    rows = memory.recent(BY_PAGE + 1, before)
    cards = [_view(row) for row in rows[:BY_PAGE]]
    seeds = _scatter(len(cards), memory.recent_notes())
    for i, card in enumerate(cards):
        older = rows[i + 1] if i + 1 < len(rows) else None
        card["fact"] = seeds[i] if i < len(seeds) else None
        if older:
            quiet = card["when"] - datetime.fromisoformat(older["created_at"])
            minutes = max(0, int(quiet.total_seconds() // 60))
            card.update(quiet=field_note.span(minutes), gap=field_note._growth(minutes),
                        refusals=_refusals(older["created_at"], card["when"].isoformat()))
    activity = memory.activity()
    end = None
    if len(rows) <= BY_PAGE:
        paper = [_paper(row)[2] for row in memory.recent(1 << 30) if row["printed"]]
        end = {"printed": len(paper), "cm": sum(paper)}
    state, due = _next_question()
    since = memory.recent(1)
    return render_template(
        "roll.html", cards=cards, first=before is None, end=end, state=state, due=due,
        busy=_busy.locked(), subject_max=SUBJECT_MAX,
        quiet=None if activity["minutes_since_last"] is None else
        field_note.span(max(0, activity["minutes_since_last"])),
        refusals=_refusals(since[0]["created_at"]) if since else [],
        readings=random.sample(live := facts.measured(_world()), min(2, len(live))))


@app.get("/fiches/<int:artifact_id>")
def card(artifact_id):
    row = memory.card(artifact_id) or abort(404)
    older, newer = memory.recent(1, artifact_id), memory.card(artifact_id + 1)
    return render_template("card.html", card=_view(row), older=older[0] if older else None,
                           newer=newer)


@app.get("/fiches/<int:artifact_id>.png")
def picture(artifact_id):
    row = memory.card(artifact_id) or abort(404)
    path = os.path.join(ROOT, row["image_path"] or "")
    return send_file(path, max_age=86400) if os.path.isfile(path) else abort(404)


@app.get("/polices/<path:name>")
def font(name):
    return send_from_directory("fonts", name, max_age=30 * 86400)


@app.post("/demander")
def ask():
    subject = " ".join(request.form.get("sujet", "").split())[:SUBJECT_MAX]

    def write():
        console.log("quelqu'un lui demande une fiche" + (f" sur : {subject}" if subject else ""))
        number = agent.create(decider.gather_context(), subject, app.config["modele"])
        return f"/fiches/{number}"
    return _start("Elle écrit.", write)


@app.post("/fiches/<int:artifact_id>/imprimer")
def print_it(artifact_id):
    row = memory.card(artifact_id) or abort(404)
    if not row["image_path"]:
        abort(404)

    def send():
        agent.print_card(artifact_id, app.config["port"], app.config["vitesse"])
        return f"/fiches/{artifact_id}"
    return _start("Elle imprime.", send)


@app.get("/attente")
def waiting():
    if _busy.locked():
        lines = memory.journal(8, _work["since"])
        return render_template("waiting.html", told=_work["told"], fact=_work["fact"],
                               lines=[_voices(row["line"]) for row in reversed(lines)])
    if _work["failure"]:
        return render_template("word.html", title="Elle n'a pas pu.",
                               text=_sentence(_work["failure"]))
    return redirect(_work["then"])


@app.get("/journal")
def journal():
    before = request.args.get("avant", "~")
    rows = memory.journal(201, before=before)
    cut = rows[200]["at"] if len(rows) > 200 else None
    if cut:
        # la page suivante repart d'une seconde : celle où l'on s'arrête y passe tout entière
        rows = [row for row in rows[:200] if row["at"] != cut] or rows[:200]
    days = {}
    for row in rows:
        when = datetime.fromisoformat(row["at"])
        days.setdefault(_day(when), []).append(
            {"hour": _hour(when), "place": (when.hour * 60 + when.minute) / 1440,
             "voices": _voices(row["line"])})
    return render_template("journal.html", days=days, seeds=_scatter(len(days)),
                           older=rows[-1]["at"] if cut else None)


@app.route("/caractere", methods=["GET", "POST"])
def character():
    told, wrong = "", ""
    form = {"personnalite": config.setting("personality", generator.PERSONALITY),
            "intervalle": f"{agent.interval():g}".replace(".", ","), "par_jour": agent.per_day()}
    if request.method == "POST" and "origine" in request.form:
        config.adjust(personality=None)
        return redirect(url_for("character", retenu=1))
    if request.method == "POST":
        form = {name: request.form.get(name, "").replace("\r\n", "\n").strip() for name in form}
        try:
            interval, per_day = float(form["intervalle"].replace(",", ".")), int(form["par_jour"])
        except ValueError:
            interval = per_day = -1
        if not 1 <= interval <= 1440:
            wrong = "L'intervalle va de 1 à 1 440 minutes, soit un jour entier."
        elif not 0 <= per_day <= 200:
            wrong = "Le nombre de fiches par jour va de 0 à 200."
        elif not 0 < len(form["personnalite"]) <= PERSONALITY_MAX:
            wrong = f"Son caractère tient en {PERSONALITY_MAX} signes, et ne peut pas être vide."
        else:
            own = form["personnalite"] != generator.PERSONALITY
            try:
                config.adjust(interval=interval, per_day=per_day,
                              personality=form["personnalite"] if own else None)
            except RuntimeError as exc:
                wrong = str(exc)
            else:
                console.log(f"réglée : un cycle toutes les {form['intervalle']} min, {per_day} fiches "
                            f"par jour au plus, caractère {'réécrit' if own else 'd’origine'}")
                return redirect(url_for("character", retenu=1))
    elif "retenu" in request.args:
        told = "C'est retenu. Elle s'y tient dès maintenant."
    page = render_template("character.html", form=form, told=told, wrong=wrong,
                           longest=PERSONALITY_MAX, fact=_scatter(1)[0],
                           own=form["personnalite"] != generator.PERSONALITY)
    return page, 422 if wrong else 200


# --------------------------------------------------------------------------
# ses lectures : les journaux et les mots écartés
# --------------------------------------------------------------------------

SHELVES = {"journaux": "papers", "mots": "filters"}
NEW = {"papers": {"id": "", "name": "", "scope": "local", "minutes": 120, "on": True, "feeds": []},
       "filters": {"id": "", "name": "", "where": "title", "on": True, "words": [], "off": []}}


def _held(shelf, identifier):
    """Un journal ou une liste, et tous les autres."""
    ones = config.current()[SHELVES.get(shelf) or abort(404)]
    one = next((one for one in ones if one["id"] == identifier), None) or abort(404)
    return one, [other for other in ones if other is not one]


def _changed(what, reread=""):
    """Après un réglage : oublie ce qui ne sert plus, relit à part les flux dont c'est
    l'heure, et tout de suite ceux du journal `reread`."""
    papers = config.papers()
    memory.forget_news([one["id"] for one in papers],
                       [url for one in papers if one["id"] != reread for url in one["feeds"]])
    console.log(f"ses lectures, {what}")
    threading.Thread(target=senses.attempt, args=("l'actualité", news.refresh, None),
                     daemon=True).start()
    return redirect(url_for("readings", retenu=1))


def _sorted(rows):
    """Des nouvelles, séparées entre celles qu'elle peut dire et celles qu'un mot arrête."""
    filters, fit, stopped = config.filters(), [], []
    for row in rows:
        cause = facts.refused(row, filters)
        stopped.append((row, *cause)) if cause else fit.append(row)
    return {"fit": fit, "stopped": stopped}


def _listed(words):
    """« a, b et c »"""
    return ", ".join(words[:-1]) + (" et " if len(words) > 1 else "") + "".join(words[-1:])


@app.get("/lectures")
def readings():
    rows, filters, state = memory.news(), config.filters(), memory.feeds()
    lists, out = [], set()
    for one in filters:
        stopped = facts.sift(rows, one)
        lists.append({**one, "stopped": {word: len(ranks) for word, ranks in stopped.items()},
                      "count": len(set().union(*(stopped[word] for word in one["words"])))})
        if one["on"]:
            out.update(*(stopped[word] for word in one["words"]))
    most = max([1, *(count for one in lists for count in one["stopped"].values())])

    kept, fit = Counter(row["paper"] for row in rows), Counter(
        row["paper"] for i, row in enumerate(rows) if i not in out)
    papers = []
    for one in config.papers():
        feeds = [state[url] for url in one["feeds"] if url in state]
        due = min((feed["due"] for feed in feeds), default=0)
        papers.append({**one, "kept": kept[one["id"]], "fit": fit[one["id"]],
                       "weight": fit[one["id"]] / max([1, *fit.values()]),
                       "failures": max((feed["failures"] for feed in feeds), default=0),
                       "due": _hour(datetime.fromtimestamp(due)) if due > time.time() else ""})
    return render_template(
        "readings.html", scopes=config.SCOPES, papers=papers, lists=lists, most=most,
        kept=sum(one["kept"] for one in papers if one["on"]),
        fit=sum(one["fit"] for one in papers if one["on"]), wrong=config.fault(),
        told="C'est retenu. Elle s'y tient dès maintenant." if "retenu" in request.args else "",
        seeds=_scatter(2))


@app.route("/lectures/journaux/nouveau", methods=["GET", "POST"])
@app.route("/lectures/journaux/<identifier>", methods=["GET", "POST"])
def paper(identifier=""):
    one, others = _held("journaux", identifier) if identifier else (NEW["papers"], config.papers())
    known, trials, wrong, stuck = one["feeds"], [], "", False
    if request.method == "POST":
        form = request.form
        minutes = form.get("minutes", "").strip()[:6]
        feeds = [url if "://" in url else f"https://{url}" for url in form.get("flux", "").split()]
        if "prendre" in form:                # le flux qu'annonçait une page web prend sa place
            page, _, feed = form["prendre"].partition(" ")
            feeds = [feed if url == page else url for url in feeds]
        one = {**one, "name": " ".join(form.get("nom", "").split()), "scope": form.get("portee", ""),
               "minutes": int(minutes) if minutes.isdecimal() else 0,
               "feeds": list(dict.fromkeys(feeds))}
        try:
            config.check_paper(one, others)
            keep = "retenir" in form or "quand_meme" in form
            if "quand_meme" not in form:
                trials = news.peek([url for url in one["feeds"] if not keep or url not in known])
            stuck = keep and any(trial["fault"] for trial in trials)
            if keep and not stuck:
                config.put("papers", one)
                return _changed(f"{'réglage' if identifier else 'ajout'} : {one['name']}", one["id"])
        except RuntimeError as exc:
            wrong = str(exc)
    state = memory.feeds()
    page = render_template(
        "paper.html", one=one, new=not identifier, wrong=wrong, stuck=stuck, scopes=config.SCOPES,
        minutes=config.MINUTES, name_max=config.NAME_MAX,
        trials=[{**trial, **_sorted(trial["items"])} for trial in trials],
        deaf=[url for url in one["feeds"] if url in state and state[url]["failures"]],
        kept=None if trials or not identifier else
        _sorted([row for row in memory.news() if row["paper"] == identifier]))
    return page, 422 if wrong or stuck else 200


@app.route("/lectures/mots/nouvelle", methods=["GET", "POST"])
@app.route("/lectures/mots/<identifier>", methods=["GET", "POST"])
def words(identifier=""):
    one, others = _held("mots", identifier) if identifier else (NEW["filters"], config.filters())
    lines = [(word, word, True) for word in one["words"]] + [(word, word, False) for word in one["off"]]
    form, wrong, gone = request.form, "", []
    if request.method == "POST":
        active = set(form.getlist("actif"))
        lines = [(before, " ".join(word.split()), str(i) in active) for i, (before, word) in
                 enumerate(zip(form.getlist("avant"), form.getlist("mot")))]
        gone = [before for before, word, _ in lines if not word]
        added = [" ".join(word.split()) for word in re.split(r"[,;\n]", form.get("ajout", ""))]
        kept = {}                            # un mot écrit deux fois ne compte qu'une fois
        for word, on in [line[1:] for line in lines] + [(word, True) for word in added]:
            if word:
                first, was = kept.get(config.fold(word), (word, False))
                kept[config.fold(word)] = first, on or was
        one = {**one, "name": " ".join(form.get("nom", "").split()), "where": form.get("ou", ""),
               "words": [word for word, on in kept.values() if on],
               "off": [word for word, on in kept.values() if not on]}
        try:
            config.check_filter(one, others)
            if not gone or "confirme" in form:
                config.put("filters", one)
                return _changed(f"{'réglage' if identifier else 'ajout'} : {one['name']}, "
                                f"{len(one['words'])} mots en service")
        except RuntimeError as exc:
            wrong = str(exc)
    rows = memory.news()
    stopped = {} if wrong else facts.sift(rows, one)
    page = render_template(
        "words.html", one=one, new=not identifier, lines=lines, wrong=wrong, places=config.PLACES,
        stopped={word: len(ranks) for word, ranks in stopped.items()}, gone=gone,
        names=_listed([f"« {word} »" for word in gone]), added=form.get("ajout", ""),
        name_max=config.NAME_MAX, word_max=config.WORD_MAX,
        caught=[] if wrong else [(row, "", cause[1]) for row in rows
                                 if (cause := facts.refused(row, [{**one, "on": True}]))])
    return page, 422 if wrong else 200


@app.post("/lectures/<shelf>/<identifier>/pause")
def pause(shelf, identifier):
    one, _ = _held(shelf, identifier)
    on = request.form.get("marche") == "1"
    config.put(SHELVES[shelf], {**one, "on": on})
    return _changed(f"{'reprise' if on else 'pause'} : {one['name']}")


@app.route("/lectures/<shelf>/<identifier>/retirer", methods=["GET", "POST"])
def remove(shelf, identifier):
    one, _ = _held(shelf, identifier)
    if request.method == "POST":
        config.drop(SHELVES[shelf], identifier)
        return _changed(f"retrait : {one['name']}")
    if shelf == "journaux":
        count = sum(row["paper"] == identifier for row in memory.news())
        text = (f"{count} nouvelles gardées disparaissent avec lui" if count > 1 else
                "Elle n'a presque rien gardé de lui") + ". Les fiches déjà écrites n'y perdent rien."
    else:
        text = f"{len(one['words']) + len(one['off'])} mots disparaissent avec elle."
    return render_template(
        "confirm.html", title=f"Retirer {one['name']} ?", go="Retirer", back="Ne rien changer",
        text=text + " Pour t'en passer un moment, mets-" + ("le" if shelf == "journaux" else "la")
        + " plutôt en pause.")


@app.route("/lectures/origine/<shelf>", methods=["GET", "POST"])
def origin(shelf):
    kind, fault = SHELVES.get(shelf) or abort(404), config.fault()
    if request.method == "POST":
        config.restore(kind)
        return _changed("retour à l'origine : " + ("journaux" if shelf == "journaux" else "mots écartés"))
    back = {one["id"] for one in config.origin()[kind]}
    lost = [one["name"] for one in config.current()[kind] if one["id"] not in back]
    text = {"journaux": "Les journaux du début reviennent comme ils étaient.",
            "mots": "Les listes du début reviennent, mot pour mot."}[shelf]
    if lost:
        text += f" Tu perds ce que tu as ajouté : {_listed(lost)}."
    if fault:
        text = ("Toute la configuration repart du début, ses voix, son caractère et sa ville compris. Le "
                "fichier abîmé reste à côté, sous le nom config.json.abime.")
    return render_template("confirm.html", title="Revenir à l'origine ?", text=text,
                           go="Revenir à l'origine", back="Ne rien changer")


# --------------------------------------------------------------------------
# ses voix : les fournisseurs de modèles
# --------------------------------------------------------------------------

def _moment(stamp):
    when = datetime.fromtimestamp(stamp)
    return f"le {_day(when)} à {_hour(when)}"


def _health(one, found, exc):
    """Ce qu'on sait d'un fournisseur, en quelques phrases, et s'il y a de quoi s'inquiéter."""
    if exc:
        return [_sentence(str(exc))], True
    told, bad = [f"{len(found)} modèles possibles."], False
    for model in dict.fromkeys(filter(None, (one["model"], one["decider"]))):
        last = llm.state(one["id"], model)
        if model not in found:
            told.append(f"{model} n'est pas dans sa liste, il a peut-être été retiré.")
        if last and last["kind"]:
            told.append(f"{model} n'a pas répondu {_moment(last['at'])} : {last['fault']}.")
        elif last:
            told.append(f"{model} a répondu {_moment(last['at'])}.")
        bad = bad or model not in found or bool(last and last["kind"])
    return told, bad


def _shelves(one, found):
    """Les modèles à proposer, celui qui est retenu compris, rangés par maison quand leur nom la
    dit : {maison: [modèles]}."""
    kept = [model for model in dict.fromkeys((one["model"], one["decider"])) if model and model not in found]
    shelves = {}
    for model in kept + found:
        shelves.setdefault(model.partition("/")[0] if "/" in model else "", []).append(model)
    return shelves


@app.route("/voix", methods=["GET", "POST"])
def voices():
    form, told, wrong, trials = request.form, "", "", []
    held = [one for one in llm.voices() if llm.key(one["id"])]
    known = {one["id"]: one for one in held}
    lists = llm.look(list(known), fresh="relire" in form)
    if request.method == "POST":
        order = form.getlist("voix")
        try:
            if sorted(order) != sorted(known):
                raise RuntimeError("Les clés ont changé entre-temps. Voici les voix à jour.")
            held = [{**known[name], "on": name in form.getlist("marche"),
                     "model": form.get(f"modele_{name}", ""),
                     "decider": form.get(f"decision_{name}", "")} for name in order]
            for gesture, step in (("monter", -1), ("descendre", 1)):
                if form.get(gesture) in known:
                    rank = order.index(form[gesture])
                    one = held.pop(rank)
                    held.insert(max(0, rank + step), one)
            for one in held:
                # ce qui est déjà retenu reste permis, même quand la liste ne se lit pas
                was = known[one["id"]]
                if not {one["model"], one["decider"]} <= {"", was["model"], was["decider"], *lists[one["id"]][0]}:
                    raise RuntimeError(f"{llm.PROVIDERS[one['id']].name} ne propose pas ce modèle.")
            if "retenir" in form:
                for one in held:
                    if one["on"] and not one["model"]:
                        raise RuntimeError(f"Choisis un modèle de {llm.PROVIDERS[one['id']].name} avant de "
                                           "le mettre en service.")
                if not any(one["on"] for one in held):
                    raise RuntimeError("Il faut au moins une voix en service, sinon elle ne peut plus écrire.")
                turn = iter(held)                # ceux qui n'ont pas de clé gardent leur place
                config.adjust(llm=[next(turn) if one["id"] in known else one for one in config.voices()])
                console.log("ses voix : " + ", puis ".join(
                    f"{llm.PROVIDERS[one['id']].name} ({one['model']})" for one in held if one["on"]))
                return redirect(url_for("voices", retenu=1))
            if form.get("essayer") in known:
                one = next(one for one in held if one["id"] == form["essayer"])
                if not one["model"]:
                    raise RuntimeError("Choisis d'abord un modèle à essayer.")
                for model in dict.fromkeys(filter(None, (one["model"], one["decider"]))):
                    trial = {"id": one["id"], "model": model, "phrase": "", "fault": ""}
                    try:
                        trial["phrase"] = llm.try_out(one["id"], model)
                    except llm.Fault as exc:
                        trial["fault"] = str(exc)
                    trials.append(trial)
            told = "Rien n'est encore retenu."
        except RuntimeError as exc:
            wrong = str(exc)
    elif "retenu" in request.args:
        told = "C'est retenu. Elle s'y tient dès maintenant."
    shown = []
    for one in held:
        found, exc = lists[one["id"]]
        notes, bad = _health(one, found, exc)
        shown.append({**one, "name": llm.PROVIDERS[one["id"]].name, "notes": notes, "bad": bad,
                      "shelves": _shelves(one, found)})
    page = render_template(
        "voices.html", ones=shown, told=told, wrong=wrong, trials=trials, fault=config.fault(),
        mute=[one for one in llm.PROVIDERS.values() if one.id not in known], fact=_scatter(1)[0])
    return page, 422 if wrong else 200


# --------------------------------------------------------------------------
# ses réglages : tout config.json
# --------------------------------------------------------------------------

LABELS = {"papers": "ses journaux", "filters": "les mots écartés", "llm": "ses voix",
          "personality": "son caractère", "interval": "l'intervalle", "per_day": "les fiches par jour",
          "position": "sa ville", config.RENEW: "le renouvellement de ses faits",
          config.RENEW_DAYS: "les jours entre deux renouvellements"}


def _differing(one, other):
    """Les réglages qui changent d'une version à l'autre. La date du dernier renouvellement n'en
    est pas un, et ne recule pas."""
    return [name for name in {**one, **other}
            if one.get(name) != other.get(name) and name != config.RENEWED]


def _renewal(form=None):
    """Où en sont ses faits, en phrases, avec ce qui vient d'être saisi s'il faut le corriger."""
    now = refresh.state()
    at, told, since = _moment(now["at"]), now["told"], _hour(datetime.fromtimestamp(now["at"]))
    many = "un jour" if now["days"] == 1 else f"{now['days']} jours"
    said = {"": "Elle ne les a encore jamais renouvelés.",
            "running": f"Elle les renouvelle depuis {since}. Cela prend quelques minutes, et ne se fait pas "
                       "deux fois à la fois.",
            "done": f"Le dernier renouvellement a réussi, {at} : {told}.",
            "failed": f"Le dernier essai a échoué, {at} : {told.rstrip('.')}. Ses faits n'ont pas bougé."}
    due = ("aucun, tant que c'est éteint" if not now["on"] else f"{many} après celui-ci"
           if now["kind"] == "running" else _moment(now["next"].timestamp())
           if now["next"] > datetime.now() else "dès que la machine se repose")
    return {"running": now["kind"] == "running", "failed": now["kind"] == "failed", "said": said[now["kind"]],
            "last": _moment(now["last"].timestamp()) if now["last"] else "aucun", "due": due,
            "count": len(facts.collection()), "on": now["on"], "days": now["days"], **(form or {})}


def _field(path, value):
    """Un réglage que le programme ne connaît pas, prêt à être montré selon son type."""
    kind = ("bool" if isinstance(value, bool) else "number" if isinstance(value, (int, float)) else
            "text" if isinstance(value, str) else
            "list" if isinstance(value, list) and value and all(isinstance(one, str) for one in value)
            else "json")
    shown = {"list": lambda: "\n".join(value), "number": lambda: f"{value}".replace(".", ","),
             "json": lambda: json.dumps(value, ensure_ascii=False)}.get(kind, lambda: value)()
    return {"key": json.dumps(path), "name": " › ".join(path), "kind": kind, "value": shown}


def _typed(field, value, text):
    """Ce qui a été saisi, du même type que la valeur qu'il remplace."""
    wrong = RuntimeError(f"« {field['name']} » : cette valeur ne convient pas.")
    if len(text) > 20_000:
        raise wrong
    if field["kind"] == "bool":
        return text == "1"
    if field["kind"] == "text":
        return text
    if field["kind"] == "list":
        return [line.strip() for line in text.split("\n") if line.strip()]
    try:
        if field["kind"] == "number":
            found = type(value)(text.replace(",", ".").strip())
            return found if math.isfinite(found) else 1 / 0
        found = json.loads(text)
    except (ValueError, ZeroDivisionError, RecursionError):
        raise wrong from None
    if value is not None and type(found) is not type(value):
        raise wrong
    return found


def _settings(wrong="", town="", towns=(), typed=None, form=None):
    """La page des réglages, avec ce qui vient d'être saisi s'il y a quelque chose à corriger."""
    now, minutes = config.current(), f"{agent.interval():g}".replace(".", ",")
    live = [llm.PROVIDERS[one["id"]].name for one in llm.voices() if one["on"] and llm.key(one["id"])]
    doors = [
        ("voices", "Ses voix", ", puis ".join(live) or "aucune n'a de clé"),
        ("readings", "Ses lectures", f"{len(now['papers'])} journaux, {len(now['filters'])} listes de "
                                     "mots écartés"),
        ("character", "Son caractère", f"un cycle toutes les {minutes} min, {agent.per_day()} fiches par "
                                       "jour au plus, caractère "
                                       + ("réécrit" if now.get("personality") else "d'origine"))]
    older = []
    for stamp, data in config.copies():
        names = _differing(now, data)
        if names:
            older.append({"stamp": stamp, "when": _moment(stamp / 1e9),
                          "names": _listed([LABELS.get(name, name) for name in names])})
    fields = [_field(path, value) for path, value in config.others()]
    for field in fields:
        field["value"] = (typed or {}).get(field["key"], field["value"])
    page = render_template(
        "settings.html", wrong=wrong, fault=config.fault(), doors=doors, older=older, fields=fields,
        position=config.position(), town=town, towns=towns, typed=typed, misplaced=config.misplaced(),
        renewal=_renewal(form), astray=form is not None, longest=config.DAYS[1],
        told="C'est retenu. Elle s'y tient dès maintenant." if "retenu" in request.args else "",
        fact=_scatter(1)[0])
    return page, 422 if wrong else 200


@app.get("/reglages")
def settings():
    return _settings()


@app.post("/reglages/ville")
def town():
    form = request.form
    text = "" if "sans" in form else " ".join(form.get("lieu", form.get("ville", "")).split())[:100]
    try:
        if text and not re.fullmatch(r"[-+\d.,\s]+", text):
            try:
                found = senses.towns(text)
            except Exception as exc:
                raise RuntimeError(f"Recherche impossible : {console.why(exc)}.") from exc
            if not found:
                raise RuntimeError("Aucune ville de ce nom.")
            return _settings(town=text, towns=found)
        if not text and "sans" not in form:
            raise RuntimeError("Il faut le nom d'une ville, ou sa latitude et sa longitude.")
        config.check_position(text)
        config.adjust(position=text.replace(" ", ""))
    except RuntimeError as exc:
        return _settings(str(exc), town=text)
    _sky.update(read=0, seen={})                 # le ciel n'est plus le même
    console.log("réglée : " + ("sa ville a changé" if text else "elle se passe du ciel"))
    return redirect(url_for("settings", retenu=1))


@app.post("/reglages/faits")
def renewal():
    """Le renouvellement de ses faits : en marche ou non, et tous les combien."""
    on, days = request.form.get("marche") == "1", request.form.get("jours", "").strip()[:6]
    try:
        config.check_days(number := int(days) if days.isdecimal() else 0)
        config.adjust(**{config.RENEW: on, config.RENEW_DAYS: number})
    except RuntimeError as exc:
        return _settings(str(exc), form={"on": on, "days": days})
    console.log("réglée : " + (f"ses faits se renouvellent tous les {f'{number} ' if number > 1 else ''}jours" if on else
                               "ses faits ne se renouvellent plus d'eux-mêmes"))
    return redirect(url_for("settings", retenu=1))


@app.post("/reglages/faits/renouveler")
def renew():
    """Renouvelle ses faits tout de suite, à part : on peut lui demander une fiche pendant ce temps."""
    token = refresh.start()          # pris ici : la page qui suit le voit déjà en cours
    if token is None:
        page, _ = _settings("Elle les renouvelle déjà. Attends qu'elle ait fini.", form={})
        return page, 409
    threading.Thread(target=refresh.run, args=(token,), daemon=True).start()
    return redirect(url_for("settings", _anchor="faits"))


@app.post("/reglages/reste")
def rest():
    """Les réglages que le programme ne connaît pas."""
    form = request.form
    # seulement ce que la page montrait : un réglage arrivé depuis n'est pas vidé
    shown = [(path, value, _field(path, value)) for path, value in config.others()]
    shown = [one for one in shown if one[2]["key"] in form.getlist("vu")]
    typed = {field["key"]: form.get(field["key"], "").replace("\r\n", "\n") for _, _, field in shown}
    try:
        values = {path: _typed(field, value, typed[field["key"]]) for path, value, field in shown}
        config.amend(values)
    except RuntimeError as exc:
        return _settings(str(exc), typed=typed)
    console.log("réglée : " + _listed([" › ".join(path) for path in values]))
    return redirect(url_for("settings", retenu=1))


@app.route("/reglages/retour/<int:stamp>", methods=["GET", "POST"])
def back(stamp):
    data = dict(config.copies()).get(stamp) or abort(404)
    if request.method == "POST":
        config.go_back(stamp)
        _sky.update(read=0, seen={})
        console.log(f"réglages : retour à ceux qui valaient {_moment(stamp / 1e9)}")
        return redirect(url_for("settings", retenu=1))
    now = config.current()
    names = [LABELS.get(name, name) for name in _differing(now, data)]
    return render_template(
        "confirm.html", title="Revenir en arrière ?", go="Y revenir", back="Ne rien changer", door="settings",
        text=f"Les réglages retenus {_moment(stamp / 1e9)} reviennent. Ce qui change : "
             f"{_listed(names) or 'rien'}. Ceux d'aujourd'hui restent dans la liste, pour te raviser.")


MISTAKES = {403: ("Cette porte est fermée.", "La page ne s'ouvre que depuis la maison."),
            404: ("Il n'y a rien ici.", "Ce que tu cherches n'existe pas, ou pas encore.")}


@app.errorhandler(HTTPException)
def _mistake(exc):
    title, text = MISTAKES.get(exc.code, ("Ce n'est pas possible.",
                                          f"Le serveur a répondu {exc.code}."))
    return render_template("word.html", title=title, text=text), exc.code


@app.errorhandler(Exception)
def _breakdown(exc):
    console.log(f"page en panne : {console.report(exc)}")
    return render_template("word.html", title="La page est en panne.",
                           text=_sentence(console.why(exc)) + " Le journal dit où."), 500


def main():
    ap = console.parser(__doc__)
    ap.add_argument("-a", "--adresse", default="127.0.0.1:8000",
                    help="où ouvrir la page (d'ordinaire %(default)s)")
    llm.add_model(ap)
    printer.add_port(ap)
    args = ap.parse_args()
    app.config.update(port=args.port, vitesse=args.vitesse, modele=args.modele)

    host, _, number = args.adresse.rpartition(":")
    try:
        door = socket.create_server((host, int(number)))
    except (OSError, ValueError, OverflowError) as exc:
        raise RuntimeError(f"l'adresse {args.adresse} est déjà prise, ou mal écrite") from exc
    console.keep = memory.note
    config.private()
    logging.getLogger("werkzeug").setLevel(logging.ERROR)     # pas une ligne par visite
    _world()
    name = f"{socket.gethostname()}.local" if host == "0.0.0.0" else host
    print(f"Page ouverte : http://{name}:{number}/ (Ctrl-C pour la fermer)", flush=True)
    # ponytail: le serveur de Werkzeug suffit à une maison ; derrière Internet, non
    make_server(host, int(number), app, threaded=True, fd=door.fileno()).serve_forever()


if __name__ == "__main__":
    console.run(main)
