#!/usr/bin/env python3
"""
La machine, livrée à elle-même.

À intervalle régulier, elle se demande si elle veut créer. Si oui, elle écrit une
fiche, la compose, la garde en mémoire et l'imprime. Sinon, elle se tait jusqu'à la
fois suivante.

    python agent.py --une-fois --sans-imprimer    # un cycle, pour voir
    python agent.py                               # toutes les 30 minutes
    python agent.py -i 5 --par-jour 4

Une panne ne l'arrête jamais, car elle tournera seule sur un Raspberry Pi : réseau
coupé, quota dépassé, imprimante endormie, elle le note et attend le cycle suivant.
"""
import datetime
import time

import console
import decider
import field_note
import generator
import memory
import printer

DEFAULT_INTERVAL_MIN = 30
DEFAULT_MAX_PER_DAY = 12
CARD_PATH = "artifact_card.png"


def log(message):
    stamp = datetime.datetime.now().strftime("%H:%M:%S")
    print(f"[{stamp}] {message}", flush=True)


def run_once(args):
    """Un cycle complet. Renvoie True si une fiche a été créée."""
    today = memory.activity()["today"]
    if today >= args.par_jour:
        log(f"plafond du jour atteint : {today} sur {args.par_jour}")
        return False

    context = decider.gather_context()
    decision = decider.decide(context=context, model=args.mistral)
    if not decision.should_print:
        log(f"se tait : {decision.reason}")
        return False

    log(f"crée : {decision.concept}")

    card = generator.generate(
        context,
        subject=decision.concept,
        model=args.mistral,
        avoid=memory.recent_summaries(),
    )
    path = field_note.render_card(card, CARD_PATH)
    artifact_id, archived = memory.save(card, image_path=path)
    log(f"« {card['title']} », fiche nº {artifact_id}, {archived}")

    if args.sans_imprimer:
        log("rien n'est imprimé, comme demandé")
        return True

    try:
        printer.print_image(path, device=args.port, baud=args.vitesse)
        memory.mark_printed(artifact_id)
        log("imprimée")
    except printer.ErreurImprimante as exc:
        # la fiche existe déjà en mémoire, marquée non imprimée : elle pourra
        # être ressortie plus tard sans être régénérée
        log(f"impression échouée, fiche conservée : {exc}")
    return True


def main():
    ap = console.parser(__doc__)
    ap.add_argument("-i", "--intervalle", type=float,
                    default=DEFAULT_INTERVAL_MIN, metavar="MINUTES",
                    help="attente entre deux cycles (d'ordinaire %(default)s)")
    ap.add_argument("--une-fois", action="store_true", help="un seul cycle")
    ap.add_argument("--sans-imprimer", action="store_true",
                    help="tout faire, sauf imprimer")
    ap.add_argument("--par-jour", type=int, default=DEFAULT_MAX_PER_DAY, metavar="FICHES",
                    help="nombre de fiches à ne pas dépasser (d'ordinaire %(default)s)")
    generator.add_model(ap)
    printer.add_port(ap)
    args = ap.parse_args()

    if args.une_fois:
        run_once(args)
        return

    log(f"éveillée : un cycle toutes les {args.intervalle:g} min, "
        f"{args.par_jour} fiches par jour au plus")
    while True:
        try:
            run_once(args)
        except Exception as exc:
            # une panne passagère ne doit pas arrêter la machine
            log(f"cycle en erreur : {console.report(exc)}")
        time.sleep(args.intervalle * 60)


if __name__ == "__main__":
    console.run(main)
