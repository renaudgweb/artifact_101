"""La machine à artefacts. Chaque commande se lance depuis la racine du projet :
`python -m machine.agent`, `python -m machine.web`…"""
import fcntl
import os

# la racine du projet : `.env`, `config.json` et la mémoire (`artifacts.db`, `art/`)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def claim(path):
    """Prend un fichier ou un dossier pour jeton, à rendre avec `os.close()`. None s'il est déjà
    pris, par ce programme ou un autre. Le système le rend de lui-même quand le programme
    s'arrête, même brutalement : un jeton ne peut pas rester pris pour rien."""
    token = os.open(path, os.O_RDONLY)
    try:
        fcntl.flock(token, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return token
    except BlockingIOError:
        os.close(token)
        return None


def taken(path):
    """Vrai si quelqu'un tient ce jeton en ce moment."""
    token = claim(path)
    if token is not None:
        os.close(token)
    return token is None
