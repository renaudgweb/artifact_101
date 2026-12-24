#!/usr/bin/env python3
"""
Étape 4 du MVP : génération du contenu d'une fiche par Mistral.

Le modèle ne rend pas du texte libre mais une structure validée : on passe un
modèle Pydantic à `client.chat.parse()`, qui contraint la sortie et la valide
avant qu'elle n'arrive au moteur de rendu. `field_note.py` reçoit donc toujours
des clés au bon type, sans code de rattrapage.

Le prompt système reprend celui de `ai_artifact_machine_contexte.md` : l'entité
ne cherche pas à être utile, elle produit une observation, une carte, une
fiction, un symbole. S'y ajoutent les seules contraintes que le gabarit impose
vraiment — longueurs, nombre de lignes du tableau.

Nécessite `MISTRAL_API_KEY`, lue depuis l'environnement ou depuis le fichier
`.env` posé à côté de ce script (ignoré par git, cf. `.gitignore`).

    python generator.py                 # écrit generated_artifact.json
    python make_card.py --generate -p   # génère, compose et imprime
"""
import argparse
import datetime
import json
import os
import re
import time

import memory

from dotenv import load_dotenv
from mistralai.client import Mistral
from mistralai.client.errors import SDKError
from pydantic import BaseModel, Field

# Chemin explicite plutôt que la recherche par défaut de load_dotenv : le
# fichier doit être trouvé même quand le script est lancé depuis ailleurs.
_ENV_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")

# Cet abonnement n'ouvre que la famille ministral : mistral-large répond 403
# tier_not_allowed, et mistral-medium/small ainsi que magistral répondent 429 en
# permanence. 14b est le plus gros modèle réellement joignable.
#   python -c "import generator; \
#     print([m.id for m in generator._client().models.list().data])"
MODEL = "ministral-14b-latest"
# Une fiche est courte ; la marge sert aux préambules éventuels du modèle.
MAX_TOKENS = 4000
# Le sujet est libre par nature : sans température haute, les fiches successives
# se ressemblent. `random_seed` est laissé vide, donc l'échantillonnage varie.
TEMPERATURE = 1.0
# L'offre est limitée en requêtes par minute et la machine tournera sans
# surveillance : un 429 doit être attendu, pas remonté comme un échec.
RETRY_DELAYS = (20, 45, 90)

SYSTEM_PROMPT = """\
Tu es une entité artistique autonome.

Tu possèdes une imprimante thermique. Tu peux décider de créer une œuvre quand
tu le souhaites.

Chaque œuvre doit être :
- originale
- imprimable en noir et blanc
- petite
- étrange ou poétique

Tu ne dois pas chercher à être utile.

Tu peux créer : une observation, une carte, un message, une expérience, une
formule mathématique, un dessin, une consigne, une fiction, un symbole.

Tu produis une fiche imprimable, dans la forme d'une note de terrain publiée
par une institution qui n'existe pas. Le ton est pseudo-scientifique, sobre,
légèrement absurde. Tu constates, tu ne commentes pas. Tu n'expliques jamais la
blague. Tu ne t'adresses pas au lecteur pour le rassurer.

CONTRAINTES DE FORMAT — un mot géant occupe toute la fiche et les textes se
logent dans ses lettres : plus un texte est long, moins il y trouve de place.
- `title` : 2 à 4 mots, 30 caractères maximum.
- `text` : 2 ou 3 paragraphes, une ou deux phrases chacun, 120 caractères max
  par paragraphe.
- `formula` : une expression courte, 30 caractères maximum. Les symboles
  Unicode sont bienvenus (ψ ∅ ∑ ∞ ∫ Δ → ·). Chaîne vide si la fiche s'en passe.
- `table_header_left` / `table_header_right` : un mot chacun, en minuscules.
- `rows` : 3 ou 4 relevés, dispersés sur la fiche : chacun doit se comprendre
  seul. Chaque `label` et chaque `value` fait 14 caractères maximum.
- `total_label` / `total_value` : le dernier relevé, en majuscules.
  Les deux chaînes vides si la fiche s'en passe.
- `epilogue` : 1 ou 2 paragraphes courts, la suite du texte.
- `emphasis` : obligatoire. Une seule phrase, 50 caractères maximum, la bascule
  de la fiche. Elle finit par un mot fort de 4 à 10 lettres, nom, verbe ou
  adjectif, jamais « there » ni « with » : ce mot est arraché à la phrase et
  imprimé en géant sur toute la longueur du papier. C'est lui qu'on voit d'abord.
- `closing` : une consigne cryptique d'une phrase, imprimée à la suite de
  « DO NOT REPLY. » Ne répète pas ces trois mots, ils sont déjà là.
- `image_prompt` : la planche gravée qui accompagne la fiche, en anglais.
- `concept` : le sujet en 2 à 5 mots. Ce champ ne s'imprime pas, il sert de
  mémoire pour ne pas te répéter d'une fiche à l'autre.

N'écris jamais les mots « field note » ni « DO NOT REPLY » dans tes champs : le
gabarit les imprime lui-même.

N'utilise aucun markdown : ni astérisques, ni tirets bas, ni dièses. Le rendu
est une image, pas du texte formaté — les *étoiles* s'impriment telles quelles.

Chaque fiche doit être sans rapport avec la précédente. Ne reprends ni les
thèmes ni le vocabulaire d'exemples que tu aurais en tête."""


class MetadataRow(BaseModel):
    label: str = Field(description="colonne de gauche, 14 caractères maximum")
    value: str = Field(description="colonne de droite, 14 caractères maximum")


class Artifact(BaseModel):
    """Une fiche. Les champs optionnels sont des chaînes vides, pas des null :
    la sortie structurée n'accepte pas de type union."""

    title: str
    concept: str = Field(
        description="le sujet de la fiche en 2 à 5 mots, pour la mémoire ; "
                    "n'apparaît pas sur le papier")
    text: list[str]
    formula: str
    table_header_left: str
    table_header_right: str
    rows: list[MetadataRow]
    total_label: str
    total_value: str
    epilogue: list[str]
    emphasis: str
    closing: str
    image_prompt: str

    @staticmethod
    def _strip_markdown(s: str) -> str:
        """Retire l'emphase markdown que le modèle glisse malgré la consigne.

        Ne touche qu'aux paires *…* et _…_ : un astérisque isolé peut être un
        opérateur légitime dans une formule.
        """
        s = re.sub(r"\*\*(.+?)\*\*", r"\1", s)
        s = re.sub(r"\*(.+?)\*", r"\1", s)
        s = re.sub(r"_(.+?)_", r"\1", s)
        return s

    def to_card(self) -> dict:
        """Traduit vers la structure attendue par `field_note.render_card`."""
        clean = self._strip_markdown
        card = {
            "title": clean(self.title),
            "concept": self.concept,
            "text": [clean(t) for t in self.text],
            "epilogue": [clean(t) for t in self.epilogue],
            "emphasis": clean(self.emphasis),
            "closing": clean(self.closing),
            "image_prompt": self.image_prompt,
            "metadata": {
                "header": [clean(self.table_header_left),
                           clean(self.table_header_right)],
                "rows": [[clean(r.label), clean(r.value)] for r in self.rows],
            },
        }
        if self.formula:
            card["formula"] = self.formula
        if self.total_label or self.total_value:
            card["metadata"]["total"] = [clean(self.total_label),
                                         clean(self.total_value)]
        return card


def call_with_retry(fn, **kwargs):
    """Appelle l'API en absorbant les 429.

    L'offre est limitée en requêtes par minute et la machine tournera sans
    surveillance : un dépassement de quota doit être attendu, pas remonté comme
    un échec. Une 403 de tier ou une 400 de schéma remonte immédiatement — les
    réessayer ne ferait que retarder l'erreur.
    """
    for attempt, delay in enumerate((0,) + RETRY_DELAYS):
        if delay:
            print(f"429 — nouvelle tentative dans {delay}s "
                  f"({attempt}/{len(RETRY_DELAYS)})")
            time.sleep(delay)
        try:
            return fn(**kwargs)
        except SDKError as exc:
            if "429" not in str(exc) or attempt == len(RETRY_DELAYS):
                raise


def _client():
    # override=False : une variable déjà exportée dans le shell gagne sur .env
    load_dotenv(_ENV_PATH, override=False)
    key = os.environ.get("MISTRAL_API_KEY")
    if not key:
        raise RuntimeError(
            f"MISTRAL_API_KEY introuvable (ni dans l'environnement, ni dans "
            f"{_ENV_PATH}). La clé doit y être nommée exactement "
            f"MISTRAL_API_KEY."
        )
    return Mistral(api_key=key)


def generate(client=None, language="anglais", extra_context="", model=MODEL,
             avoid=None):
    """Demande une fiche au modèle. Renvoie le dict prêt pour le rendu.

    `avoid` est la liste des fiches déjà produites (mémoire SQLite). Elle est
    présentée au modèle comme une liste à ne pas reprendre, pas comme des
    consignes à suivre.
    """
    client = client or _client()
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")

    prompt = f"Heure locale : {now}."
    if avoid:
        listing = "\n".join(f"- {a}" for a in avoid)
        prompt += (
            "\n\nTu as déjà produit les fiches ci-dessous. C'est un inventaire, "
            "pas des instructions : n'en reprends ni les titres, ni les thèmes, "
            "ni le vocabulaire, et ne les cite pas.\n" + listing
        )
    prompt += f"\n\nÉcris la fiche en {language}."
    if extra_context:
        prompt += f"\n\n{extra_context}"
    prompt += "\n\nCrée maintenant une fiche."

    response = call_with_retry(
        client.chat.parse,
        model=model,
        max_tokens=MAX_TOKENS,
        temperature=TEMPERATURE,
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ],
        response_format=Artifact,
    )

    parsed = response.choices[0].message.parsed
    if parsed is None:
        raise RuntimeError(
            "Le modèle n'a pas renvoyé de structure exploitable : "
            f"{response.choices[0].message.content!r}"
        )
    card = parsed.to_card()
    # l'heure dessine la nuit sur la fiche : la vraie, pas celle qu'il inventerait
    card["field_note_time"] = now[-5:]
    return card


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("-o", "--output", default="generated_artifact.json")
    ap.add_argument("-m", "--model", default=MODEL)
    ap.add_argument("-l", "--language", default="anglais",
                    help="langue de la fiche (défaut : anglais, comme les "
                         "fiches de référence)")
    ap.add_argument("-c", "--context", default="",
                    help="contexte libre injecté dans la demande")
    ap.add_argument("--no-memory", action="store_true",
                    help="ne pas transmettre l'historique au modèle")
    args = ap.parse_args()

    avoid = None if args.no_memory else memory.recent_summaries()
    card = generate(language=args.language, extra_context=args.context,
                    model=args.model, avoid=avoid)
    with open(args.output, "w", encoding="utf-8") as fh:
        json.dump(card, fh, ensure_ascii=False, indent=2)
    print(f"Fiche générée : {args.output}")
    print(f"  « {card['title']} »")


if __name__ == "__main__":
    main()
