#!/usr/bin/env python3
"""
Compose une fiche et l'imprime au besoin.

    python -m machine.make_card --oublier              # la fiche d'exemple, pour voir
    python -m machine.make_card ma_fiche.json -s ma_fiche.png
    python -m machine.make_card --inventer --imprimer  # demande une fiche au modèle
"""
import json
import sys

from machine import console, field_note, llm, memory, printer

DEFAULT_JSON = "sample_artifact.json"


def main():
    ap = console.parser(__doc__)
    ap.add_argument("fiche", nargs="?", default=DEFAULT_JSON,
                    help="contenu de la fiche, en JSON (d'ordinaire %(default)s)")
    ap.add_argument("-i", "--inventer", action="store_true",
                    help="demander une fiche au modèle au lieu de lire un JSON")
    ap.add_argument("--oublier", action="store_true",
                    help="ne rien lire ni écrire dans la mémoire de la machine")
    ap.add_argument("-s", "--sortie", default="artifact_card.png",
                    help="image à écrire (d'ordinaire %(default)s)")
    ap.add_argument("-p", "--imprimer", action="store_true",
                    help="imprimer la fiche")
    ap.add_argument("--seuil", type=int, default=field_note.THRESHOLD,
                    help="de 0 à 255 : plus il est haut, plus les lettres sortent "
                         "grasses (d'ordinaire %(default)s)")
    llm.add_model(ap)
    printer.add_port(ap)
    args = ap.parse_args()

    if args.inventer:
        from machine import decider, generator
        data = generator.generate(
            decider.gather_context(), model=args.modele,
            avoid=None if args.oublier else memory.recent_summaries())
        if args.oublier:
            data["number"] = None        # hors mémoire, elle n'a pas de rang
        with open("generated_artifact.json", "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
        print(f"Fiche inventée : « {data['title']} »")
    else:
        data = field_note.load_json(args.fiche)

    path = field_note.render_card(data, args.sortie, threshold=args.seuil)
    print(f"Fiche composée : {path}")

    # enregistrée avant l'impression : une fiche créée existe, même si
    # l'imprimante ne répond pas. `printed` est mis à jour seulement si l'envoi
    # aboutit.
    artifact_id = None
    if not args.oublier:
        artifact_id, archived = memory.save(data, image_path=path)
        print(f"Gardée en mémoire : fiche nº {artifact_id}, {archived}")

    if args.imprimer:
        try:
            printer.print_image(path, device=args.port, baud=args.vitesse)
        except printer.ErreurImprimante as exc:
            sys.exit(f"Impression échouée : {exc}")
        if artifact_id:
            memory.mark_printed(artifact_id)


if __name__ == "__main__":
    console.run(main)
