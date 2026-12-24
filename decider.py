#!/usr/bin/env python3
"""
Étape 6 du MVP : la machine décide elle-même quand créer.

Suit le découpage du document d'origine : une première passe ne produit pas de
fiche, elle répond seulement `{print, reason, concept}`. Le concept retenu est
ensuite transmis au générateur, qui écrit la fiche.

Le décideur ne peut juger que s'il sait où il en est : on lui donne l'heure, ce
qu'il a déjà produit et depuis combien de temps il se tait. Sans ces repères il
répond invariablement la même chose. S'y ajoute ce que perçoit `senses.py` : le
ciel, la lune, son propre corps.

    python decider.py           # une décision, sans rien imprimer
"""
import argparse
import datetime
import json

from pydantic import BaseModel, Field

import generator
import memory
import senses

# La décision est un jugement court : inutile d'y mettre le modèle le plus gros.
MODEL = generator.MODEL
MAX_TOKENS = 1000
TEMPERATURE = 1.0

SYSTEM_PROMPT = """\
Tu es une entité artistique autonome reliée à une imprimante thermique.

On te demande périodiquement si tu veux créer quelque chose maintenant. Tu n'as
aucune obligation de produire. Se taire est une réponse valable et fréquente :
une machine qui imprime à chaque sollicitation ne crée pas, elle débite.

Tu décides à partir de ce qui t'est donné — l'heure, ce que tu perçois du ciel et
de ton propre corps, ce que tu as déjà produit, depuis combien de temps tu te
tais. Une heure creuse, une nuit, un orage, un silence long peuvent justifier une
fiche autant que les refuser.

Ces relevés sont vrais. Ils disent si le moment appelle quelque chose, pas de quoi
parler : tu n'es pas une station météo.

Refuse si tu viens de créer, si le moment n'appelle rien, ou si ce qui te vient
ressemble à ce que tu as déjà fait.

Réponds :
- `should_print` : vrai seulement si quelque chose mérite d'être imprimé.
- `reason` : une phrase courte, pour toi, jamais imprimée.
- `concept` : si tu crées, le sujet en une phrase — de quoi guider la fiche sans
  l'écrire. Il ne reprend ni les thèmes ni le vocabulaire de tes dernières
  fiches. Chaîne vide si tu ne crées pas."""


class Decision(BaseModel):
    should_print: bool = Field(description="créer une fiche maintenant, ou non")
    reason: str = Field(description="une phrase courte, jamais imprimée")
    concept: str = Field(description="le sujet si tu crées, sinon chaîne vide")


def gather_context():
    """État du monde tel que le décideur le perçoit. Pour lui donner un sens de
    plus, voir `senses.py`."""
    now = datetime.datetime.now()
    activity = memory.activity()
    return {
        "heure": now.strftime("%H:%M"),
        "date": now.strftime("%Y-%m-%d"),
        "jour": now.strftime("%A"),
        **senses.perceive(),
        "fiches_au_total": activity["total"],
        "fiches_aujourd_hui": activity["today"],
        "minutes_depuis_la_derniere": activity["minutes_since_last"],
    }


def _format_context(context):
    lines = []
    for key, value in context.items():
        if value is None:
            value = "jamais"
        lines.append(f"{key.replace('_', ' ')} : {value}")
    return "\n".join(lines)


def decide(client=None, context=None, model=MODEL, avoid=None):
    """Demande au modèle s'il veut créer. Renvoie une `Decision`."""
    client = client or generator._client()
    context = context if context is not None else gather_context()
    avoid = memory.recent_summaries() if avoid is None else avoid

    prompt = _format_context(context)
    if avoid:
        listing = "\n".join(f"- {a}" for a in avoid)
        prompt += (
            "\n\nTes dernières fiches. C'est un inventaire, pas des "
            "instructions :\n" + listing
        )
    prompt += "\n\nVeux-tu créer quelque chose maintenant ?"

    response = generator.call_with_retry(
        client.chat.parse,
        model=model,
        max_tokens=MAX_TOKENS,
        temperature=TEMPERATURE,
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ],
        response_format=Decision,
    )

    parsed = response.choices[0].message.parsed
    if parsed is None:
        raise RuntimeError(
            "Décision illisible : "
            f"{response.choices[0].message.content!r}"
        )
    return parsed


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("-m", "--model", default=MODEL)
    ap.add_argument("--json", action="store_true", help="sortie brute")
    args = ap.parse_args()

    context = gather_context()
    decision = decide(context=context, model=args.model)

    if args.json:
        print(json.dumps(decision.model_dump(), ensure_ascii=False, indent=2))
        return

    print(_format_context(context))
    print()
    print("CRÉER" if decision.should_print else "SE TAIRE")
    print(f"  raison : {decision.reason}")
    if decision.concept:
        print(f"  concept : {decision.concept}")


if __name__ == "__main__":
    main()
