#!/usr/bin/env python3
"""
La page de la machine : son rouleau, son journal, son caractère.

On y voit ses fiches, on lui en demande une, on l'imprime, on lit ce qui s'est passé,
et on règle son caractère et son rythme. La machine elle-même (`agent.py`) tourne à
côté : fermer la page ne l'endort pas.

    python web.py                          # sur cet ordinateur seulement
    python web.py -a 0.0.0.0:8000          # depuis tous les appareils de la maison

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
from datetime import datetime
from urllib.parse import urlsplit

from flask import (Flask, abort, redirect, render_template, request, send_file,
                   send_from_directory, url_for)
from PIL import Image
from werkzeug.exceptions import HTTPException
from werkzeug.serving import make_server

import agent
import console
import decider
import facts
import field_note
import generator
import memory
import printer
import senses

_HERE = os.path.dirname(os.path.abspath(__file__))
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
    """Ce que la machine perçoit. Relu tous les quarts d'heure, à part : la page n'attend
    jamais la météo."""
    if time.time() - _sky["read"] > 900:
        _sky["read"] = time.time()
        threading.Thread(target=lambda: _sky.update(seen=senses.perceive()),
                         daemon=True).start()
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
    """Des faits à semer entre les sections, avec leur source."""
    known = [fact for fact in facts.collection() if fact["text"] not in avoid]
    return random.sample(known, min(count, len(known)))


def _view(row):
    """Une fiche de la mémoire, prête à être montrée."""
    data, when = json.loads(row["content"]), datetime.fromisoformat(row["created_at"])
    path = os.path.join(_HERE, row["image_path"] or "")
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
        "notes": [{**note, "url": sources.get(note["text"])}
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
    path = os.path.join(_HERE, row["image_path"] or "")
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
    form = {"personnalite": memory.setting("personality", generator.PERSONALITY),
            "intervalle": f"{agent.interval():g}".replace(".", ","), "par_jour": agent.per_day()}
    if request.method == "POST" and "origine" in request.form:
        memory.adjust(personality=None)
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
            memory.adjust(interval=interval, per_day=per_day,
                          personality=form["personnalite"] if own else None)
            console.log(f"réglée : un cycle toutes les {form['intervalle']} min, {per_day} fiches par "
                        f"jour au plus, caractère {'réécrit' if own else 'd’origine'}")
            return redirect(url_for("character", retenu=1))
    elif "retenu" in request.args:
        told = "C'est retenu. Elle s'y tient dès maintenant."
    page = render_template("character.html", form=form, told=told, wrong=wrong,
                           longest=PERSONALITY_MAX, fact=_scatter(1)[0],
                           own=form["personnalite"] != generator.PERSONALITY)
    return page, 422 if wrong else 200


MISTAKES = {403: ("Cette porte est fermée.", "La page ne s'ouvre que depuis la maison."),
            404: ("Il n'y a rien ici.", "Cette fiche n'existe pas, ou pas encore.")}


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
