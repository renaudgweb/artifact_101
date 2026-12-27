#!/usr/bin/env python3
"""
La page de la machine : son rouleau, son journal, ses lectures, son caractère.

On y voit ses fiches, on lui en demande une, on l'imprime, on lit ce qui s'est passé,
on choisit ses journaux et les mots qu'elle écarte, on règle son caractère et son rythme.
La machine elle-même (`agent.py`) tourne à côté : fermer la page ne l'endort pas.

    python -m machine.web                          # sur cet ordinateur seulement
    python -m machine.web -a 0.0.0.0:8000          # depuis tous les appareils de la maison

Il n'y a pas de mot de passe : qui ouvre la page peut imprimer. Ne jamais la rendre
accessible depuis Internet.
"""
import ipaddress
import json
import logging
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

from machine import (ROOT, agent, config, console, decider, facts, field_note, generator,
                     memory, news, printer, senses)

BY_PAGE = 12
SUBJECT_MAX, PERSONALITY_MAX = 120, 3000

app = Flask(__name__)
app.jinja_env.filters["fr"] = field_note.french
app.jinja_env.trim_blocks = app.jinja_env.lstrip_blocks = True
app.config.update(port=printer.DEFAULT_DEVICE, vitesse=printer.DEFAULT_BAUD,
                  mistral=generator.MODEL)


# --------------------------------------------------------------------------
# qui a le droit d'entrer
# --------------------------------------------------------------------------

def _at_home(host):
    """Vrai pour une adresse chiffrée ou un nom de la maison. Un site d'Internet qui se
    ferait passer pour la machine (« DNS rebinding ») arriverait avec un vrai nom."""
    name = urlsplit("//" + host).hostname or ""
    try:
        return bool(ipaddress.ip_address(name))
    except ValueError:
        return "." not in name or name.endswith((".local", ".lan", ".home"))


@app.before_request
def _guard():
    origin = request.headers.get("Origin")
    if not _at_home(request.host) or (
            request.method == "POST" and origin and urlsplit(origin).netloc != request.host):
        abort(403)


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
    if _busy.acquire(blocking=False):
        _work.update(told=told, since=datetime.now().isoformat(timespec="seconds"),
                     failure="", fact=_scatter(1)[0])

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
    dont c'est l'heure : la page n'attend jamais ni la météo ni les nouvelles."""
    def look():
        _sky.update(seen=senses.perceive())
        news.refresh()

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


def _view(row):
    """Une fiche de la mémoire, prête à être montrée."""
    data, when = json.loads(row["content"]), datetime.fromisoformat(row["created_at"])
    path = os.path.join(ROOT, row["image_path"] or "")
    width, height = Image.open(path).size if os.path.isfile(path) else (0, 0)
    ruin = width == field_note.PRINT_WIDTH
    sources = {fact["text"]: fact["url"] for fact in facts.collection()}
    return {
        "id": row["id"], "title": row["title"], "printed": row["printed"], "when": when,
        "day": _day(when), "hour": _hour(when), "width": width, "height": height,
        # l'ancienne imprimante sortait des bandes plus étroites, de 48 mm au lieu de 72
        "scale": 1 if ruin else 2 / 3, "cm": height / (70.87 if ruin else 79.9),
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
        paper = [_view(row) for row in memory.recent(1 << 30) if row["printed"]]
        end = {"printed": len(paper), "cm": sum(card["cm"] for card in paper)}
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
        number = agent.create(decider.gather_context(), subject, app.config["mistral"])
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
    rows = memory.journal(200, before=before)
    days = {}
    for row in rows:
        when = datetime.fromisoformat(row["at"])
        days.setdefault(_day(when), []).append(
            {"hour": _hour(when), "place": (when.hour * 60 + when.minute) / 1440,
             "voices": _voices(row["line"])})
    return render_template("journal.html", days=days, seeds=_scatter(len(days)),
                           older=rows[-1]["at"] if len(rows) == 200 else None)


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
        text = ("Toute la configuration repart du début, son caractère et son rythme compris. Le "
                "fichier abîmé reste à côté, sous le nom config.json.abime.")
    return render_template("confirm.html", title="Revenir à l'origine ?", text=text,
                           go="Revenir à l'origine", back="Ne rien changer")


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
    generator.add_model(ap)
    printer.add_port(ap)
    args = ap.parse_args()
    app.config.update(port=args.port, vitesse=args.vitesse, mistral=args.mistral)

    host, _, number = args.adresse.rpartition(":")
    try:
        door = socket.create_server((host, int(number)))
    except (OSError, ValueError, OverflowError) as exc:
        raise RuntimeError(f"l'adresse {args.adresse} est déjà prise, ou mal écrite") from exc
    console.keep = memory.note
    logging.getLogger("werkzeug").setLevel(logging.ERROR)     # pas une ligne par visite
    _world()
    name = f"{socket.gethostname()}.local" if host == "0.0.0.0" else host
    print(f"Page ouverte : http://{name}:{number}/ (Ctrl-C pour la fermer)", flush=True)
    # ponytail: le serveur de Werkzeug suffit à une maison ; derrière Internet, non
    make_server(host, int(number), app, threaded=True, fd=door.fileno()).serve_forever()


if __name__ == "__main__":
    console.run(main)
