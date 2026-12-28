#!/usr/bin/env python3
"""
La machine, livrée à elle-même.

À intervalle régulier, elle se demande si elle veut créer. Si oui, elle écrit une
fiche, la compose, la garde en mémoire et l'imprime. Sinon, elle se tait jusqu'à la
fois suivante.

    python -m machine.agent --une-fois --sans-imprimer    # un cycle, pour voir
    python -m machine.agent                               # toutes les 30 minutes
    python -m machine.agent -i 5 --par-jour 4             # retenu pour les prochaines fois

L'intervalle et le nombre de fiches se règlent aussi pendant qu'elle tourne, depuis sa
page (`web.py`).

Une panne ne l'arrête jamais, car elle tournera seule sur un Raspberry Pi : réseau
coupé, quota dépassé, imprimante endormie, elle le note et attend le cycle suivant.
"""
import os
import sys
import tempfile
import time

from machine import (ROOT, claim, config, console, decider, field_note, generator, llm, memory,
                     news, printer, refresh, taken)
from machine.console import log

INTERVAL, PER_DAY = 30.0, 12         # tant que personne n'a réglé autre chose


def interval():
    """Minutes entre deux cycles, une au moins."""
    return max(1.0, config.setting("interval", INTERVAL))


def per_day():
    """Nombre de fiches à ne pas dépasser en un jour."""
    return config.setting("per_day", PER_DAY)


def create(context, subject="", model=""):
    """Écrit une fiche, la compose et la garde. Renvoie son numéro."""
    card = generator.generate(context, subject=subject, model=model,
                              avoid=memory.recent_summaries())
    with tempfile.TemporaryDirectory() as folder:
        path = field_note.render_card(card, os.path.join(folder, "card.png"))
        artifact_id, _ = memory.save(card, image_path=path)
    log(f"« {card['title']} », fiche nº {artifact_id}")
    return artifact_id


def print_card(artifact_id, port, baud):
    """Imprime une fiche gardée en mémoire. Lève RuntimeError si elle n'est pas sortie."""
    row = memory.card(artifact_id)
    log(f"imprime la fiche nº {artifact_id}, « {row['title']} »")
    try:
        printer.print_image(os.path.join(ROOT, row["image_path"]), device=port, baud=baud)
    except printer.ErreurImprimante as exc:
        raise RuntimeError(f"impression échouée, fiche conservée : {exc}") from exc
    memory.mark_printed(artifact_id)
    log("imprimée")


def run_once(args):
    """Un cycle complet. Renvoie True si une fiche a été créée."""
    today, limit = memory.activity()["today"], per_day()
    if today >= limit:
        log(f"plafond du jour atteint : {today} sur {limit}")
        return False

    context = decider.gather_context()
    decision = decider.decide(context=context, model=args.modele)
    if not decision.should_print:
        log(f"se tait : {decision.reason}")
        return False

    log(f"crée : {decision.concept}")

    artifact_id = create(context, decision.concept, args.modele)

    if args.sans_imprimer:
        log("rien n'est imprimé, comme demandé")
        return True

    try:
        print_card(artifact_id, args.port, args.vitesse)
    except RuntimeError as exc:
        # la fiche existe déjà en mémoire, marquée non imprimée : elle pourra
        # être ressortie plus tard sans être régénérée
        log(exc)
    return True


def rest():
    """Attend le cycle suivant. L'intervalle est relu sans cesse : un réglage fait depuis
    la page vaut tout de suite, sans attendre la fin de l'ancien. Les journaux se relisent
    et les faits se renouvellent pendant ce temps-là. Une panne n'écourte pas l'attente : le
    cycle suivant interroge le modèle, et chaque question se paie."""
    began, since, told = time.monotonic(), time.time(), ""
    while True:
        pause = 5
        try:
            if time.monotonic() - began >= interval() * 60:
                return
            if since:
                memory.adjust(resting_since=since)
                since = None
            news.refresh()
            refresh.refresh()
        except Exception as exc:
            pause, why = 60, console.report(exc)
            if why != told:
                log(f"repos troublé : {why}")
                told = why
        time.sleep(pause)


def awake():
    """Vrai si une machine tourne en ce moment, dans ce programme ou un autre. Son jeton est le
    dossier du projet."""
    return taken(ROOT)


def main():
    ap = console.parser(__doc__)
    ap.add_argument("-i", "--intervalle", type=float, metavar="MINUTES",
                    help=f"attente entre deux cycles (à l'origine {INTERVAL:g})")
    ap.add_argument("--une-fois", action="store_true", help="un seul cycle")
    ap.add_argument("--sans-imprimer", action="store_true",
                    help="tout faire, sauf imprimer")
    ap.add_argument("--par-jour", type=int, metavar="FICHES",
                    help=f"nombre de fiches à ne pas dépasser (à l'origine {PER_DAY})")
    llm.add_model(ap)
    printer.add_port(ap)
    args = ap.parse_args()

    for name, value in (("interval", args.intervalle), ("per_day", args.par_jour)):
        if value is not None:
            config.adjust(**{name: value})
    console.keep = memory.note

    if args.une_fois:
        run_once(args)
        return

    if claim(ROOT) is None:
        sys.exit("Une machine tourne déjà.")
    minutes = f"{interval():g}".replace(".", ",")
    log(f"éveillée : un cycle toutes les {minutes} min, {per_day()} fiches par jour au plus")
    config.private()
    memory.adjust(resting_since=None)
    while True:
        try:
            run_once(args)
        except Exception as exc:
            # une panne passagère ne doit pas arrêter la machine
            log(f"cycle en erreur : {console.report(exc)}")
        rest()


if __name__ == "__main__":
    console.run(main)
