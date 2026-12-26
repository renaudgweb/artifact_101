"""La machine à artefacts. Chaque commande se lance depuis la racine du projet :
`python -m machine.agent`, `python -m machine.web`…"""
import os

# la racine du projet : `.env`, la mémoire (`artifacts.db`, `art/`) et le pilote `TM_88/`
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
