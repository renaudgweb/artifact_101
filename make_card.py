#!/usr/bin/env python3
"""
Compose une fiche « field note » à partir d'un JSON, et l'imprime au besoin.

    python make_card.py                        # JSON d'exemple -> artifact_card.png
    python make_card.py mon.json -o out.png
    python make_card.py --print                # rend puis imprime (TM-T88III)
"""
import argparse
import json
import sys

import field_note
import memory
import printer

DEFAULT_JSON = "sample_artifact.json"


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("json_file", nargs="?", default=DEFAULT_JSON)
    ap.add_argument("-g", "--generate", action="store_true",
                    help="demande une fiche à Mistral au lieu de lire un JSON")
    ap.add_argument("-l", "--language", default="anglais")
    ap.add_argument("--no-memory", action="store_true",
                    help="ne rien lire ni écrire dans la mémoire SQLite")
    ap.add_argument("-o", "--output", default="artifact_card.png")
    ap.add_argument("-p", "--print", dest="do_print", action="store_true",
                    help="imprime la fiche sur la TM-T88III")
    ap.add_argument("-d", "--device", default=printer.DEFAULT_DEVICE,
                    help="port série de l'imprimante (défaut : %(default)s)")
    ap.add_argument("-b", "--baud", type=int, default=printer.DEFAULT_BAUD,
                    help="vitesse du port série (défaut : %(default)s)")
    ap.add_argument("-t", "--threshold", type=int, default=field_note.THRESHOLD,
                    help="seuil de binarisation ; monter pour un rendu plus "
                         "gras sur le papier thermique")
    args = ap.parse_args()

    if args.generate:
        import generator
        avoid = None if args.no_memory else memory.recent_summaries()
        data = generator.generate(language=args.language, avoid=avoid)
        if not args.no_memory:
            data["silence"] = memory.activity()["minutes_since_last"]
        with open("generated_artifact.json", "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
        print(f"Contenu généré : « {data['title']} »")
    else:
        data = field_note.load_json(args.json_file)

    path = field_note.render_card(data, args.output, threshold=args.threshold)
    print(f"Fiche générée : {path}")

    # enregistrée avant l'impression : une fiche créée existe, même si
    # l'imprimante ne répond pas. `printed` est mis à jour seulement si l'envoi
    # aboutit.
    artifact_id = None
    if not args.no_memory:
        artifact_id, archived = memory.save(data, image_path=path)
        print(f"Mémoire : #{artifact_id} → {archived}")

    if args.do_print:
        try:
            printer.print_image(path, device=args.device, baud=args.baud)
        except printer.ErreurImprimante as exc:
            sys.exit(f"Impression échouée : {exc}")
        if artifact_id:
            memory.mark_printed(artifact_id)


if __name__ == "__main__":
    main()
