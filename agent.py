#!/usr/bin/env python3
"""
La machine, en fonctionnement autonome.

Boucle du document d'origine : à intervalle régulier, demander à l'entité si
elle veut créer. Si oui, générer la fiche, la composer, l'imprimer, la garder
en mémoire. Sinon, ne rien faire et attendre.

    python agent.py --once --dry-run     # un cycle, sans imprimer
    python agent.py                      # toutes les 30 minutes
    python agent.py -i 5 --max-per-day 4

Un cycle ne doit jamais tuer la boucle : la machine est censée tourner seule
sur un Raspberry Pi. Réseau coupé, quota dépassé, imprimante endormie — on
journalise et on attend le cycle suivant.
"""
import argparse
import datetime
import sys
import time
import traceback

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
    activity = memory.activity()
    if activity["today"] >= args.max_per_day:
        log(f"plafond du jour atteint ({activity['today']}/{args.max_per_day})")
        return False

    decision = decider.decide(model=args.model)
    if not decision.should_print:
        log(f"se tait — {decision.reason}")
        return False

    log(f"crée — {decision.concept}")

    card = generator.generate(
        language=args.language,
        # le concept vient du décideur : il oriente la fiche sans l'écrire
        extra_context=f"Le sujet retenu : {decision.concept}",
        model=args.model,
        avoid=memory.recent_summaries(),
    )
    card["silence"] = activity["minutes_since_last"]    # la plante a poussé d'autant
    path = field_note.render_card(card, CARD_PATH)
    artifact_id, archived = memory.save(card, image_path=path)
    log(f"« {card['title']} » → #{artifact_id} {archived}")

    if args.dry_run:
        log("dry-run : pas d'impression")
        return True

    try:
        printer.print_image(path, device=args.device, baud=args.baud)
        memory.mark_printed(artifact_id)
        log("imprimée")
    except Exception as exc:
        # la fiche existe déjà en mémoire, marquée non imprimée : elle pourra
        # être ressortie plus tard sans être régénérée
        log(f"impression échouée, fiche conservée : {exc}")
    return True


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("-i", "--interval", type=float,
                    default=DEFAULT_INTERVAL_MIN,
                    help="minutes entre deux sollicitations (défaut : 30)")
    ap.add_argument("--once", action="store_true", help="un seul cycle")
    ap.add_argument("--dry-run", action="store_true",
                    help="tout faire sauf imprimer")
    ap.add_argument("--max-per-day", type=int, default=DEFAULT_MAX_PER_DAY,
                    help="garde-fou : fiches maximum par jour")
    ap.add_argument("-m", "--model", default=generator.MODEL)
    ap.add_argument("-l", "--language", default="anglais")
    ap.add_argument("-d", "--device", default=printer.DEFAULT_DEVICE,
                    help="port série de l'imprimante (défaut : %(default)s)")
    ap.add_argument("-b", "--baud", type=int, default=printer.DEFAULT_BAUD,
                    help="vitesse du port série (défaut : %(default)s)")
    args = ap.parse_args()

    if args.once:
        run_once(args)
        return

    log(f"démarrage — sollicitation toutes les {args.interval} min, "
        f"plafond {args.max_per_day}/jour")
    while True:
        try:
            run_once(args)
        except KeyboardInterrupt:
            log("arrêt")
            return
        except Exception:
            # une panne passagère ne doit pas arrêter la machine
            log("cycle en erreur :")
            traceback.print_exc(file=sys.stdout)
        time.sleep(args.interval * 60)


if __name__ == "__main__":
    main()
