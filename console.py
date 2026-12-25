"""
Ce que les commandes disent à la personne qui les lance : l'aide, les pannes et ce
qui se passe, en français. argparse et Python ne parlent qu'anglais.
"""
import argparse
import os
import sys
import traceback
import urllib.error
from datetime import datetime

_HERE = os.path.dirname(os.path.abspath(__file__))

FRENCH = {
    "usage: ": "usage : ",
    "positional arguments": "arguments\xa0",
    "options": "options\xa0",
    "%(prog)s: error: %(message)s\n": "%(prog)s : erreur : %(message)s\n",
    "unrecognized arguments: %s": "option inconnue : %s",
    "argument %(argument_name)s: %(message)s": "%(argument_name)s : %(message)s",
    "expected one argument": "il manque une valeur",
    "invalid %(type)s value: %(value)r": "valeur incorrecte : %(value)s",
    "ambiguous option: %(option)s could match %(matches)s":
        "%(option)s peut désigner %(matches)s",
    "ignored explicit argument %r": "cette option ne prend pas de valeur : %s",
}
argparse._ = lambda text: FRENCH.get(text, text)

ANSWERS = {401: "clé refusée", 403: "accès refusé", 404: "introuvable",
           429: "trop de demandes"}


# où garder ce qui se passe : la machine et sa page y mettent `memory.note`
keep = None


def log(message):
    """Dit ce qui se passe, à l'heure qu'il est, et le garde s'il y a un journal."""
    print(f"[{datetime.now():%H:%M:%S}] {message}", flush=True)
    if keep:
        try:
            keep(str(message))
        except Exception as exc:         # un journal en panne n'arrête personne
            print(f"journal : {why(exc)}", flush=True)


def parser(doc):
    ap = argparse.ArgumentParser(
        description=doc, add_help=False,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("-h", "--aide", action="help", help="afficher cette aide")
    ap.add_argument("--help", action="help", help=argparse.SUPPRESS)     # par habitude
    return ap


def why(exc):
    """La raison d'une panne, en quelques mots."""
    code = getattr(exc, "status_code", None) or getattr(exc, "code", None)
    if isinstance(code, int):
        return f"le serveur a répondu {code}" + (
            f", {ANSWERS[code]}" if code in ANSWERS else "")
    if (isinstance(exc, (urllib.error.URLError, TimeoutError, ConnectionError))
            or type(exc).__module__.startswith("httpx")):
        return "injoignable"
    if isinstance(exc, FileNotFoundError):
        return f"fichier introuvable, {exc.filename}"
    if isinstance(exc, OSError):
        return f"fichier inaccessible, {exc.filename or exc}"
    if isinstance(exc, (ValueError, LookupError)):
        line = getattr(exc, "lineno", None)
        return "contenu illisible" + (f" à la ligne {line}" if line else "")
    if type(exc) is RuntimeError:
        return str(exc)                          # les nôtres, déjà en français
    return f"erreur inattendue, {type(exc).__name__} {exc}"


def report(exc):
    """La raison, et l'endroit du programme où c'est arrivé."""
    ours = [frame for frame in traceback.extract_tb(exc.__traceback__)
            if os.path.dirname(os.path.abspath(frame.filename)) == _HERE]
    at = f" ({os.path.basename(ours[-1].filename)}, ligne {ours[-1].lineno})" if ours else ""
    return why(exc) + at


def run(main):
    """Lance une commande. Une panne s'explique en une ligne."""
    try:
        main()
    except KeyboardInterrupt:
        sys.exit("\nInterrompu.")
    except Exception as exc:
        sys.exit(f"Échec : {report(exc)}")
