#!/usr/bin/env python3
"""
La machine décide elle-même quand créer.

Cette première passe ne produit pas de fiche : elle dit seulement oui ou non,
pourquoi, et sur quel sujet. `generator.py` écrit ensuite la fiche.

La machine ne peut juger que si elle sait où elle en est : on lui donne l'heure, ce
qu'elle a déjà produit et depuis combien de temps elle se tait. Sans ces repères,
elle répond invariablement la même chose. S'y ajoute ce que perçoit `senses.py` : le
ciel, la lune, son propre corps.

    python decider.py           # une décision, sans rien imprimer
"""
import datetime
import json
import random
import re
from unicodedata import normalize

from pydantic import BaseModel, Field

import console
import facts
import generator
import memory
import senses

# La décision est un jugement court : inutile d'y mettre le modèle le plus gros.
MODEL = generator.MODEL
MAX_TOKENS = 1000
TEMPERATURE = 0.8

DAYS = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")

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
- `reason` : une phrase courte et simple, pour toi, jamais imprimée.
- `concepts` : si tu crées, trois sujets sans aucun rapport entre eux, dix mots chacun :
  une chose, puis une bête, puis un métier, et ce qui leur arrive. On doit pouvoir les
  toucher ou les croiser ; ni lumière, ni temps, ni silence, ni ombre. Aucun ne reprend
  les thèmes ni le vocabulaire de tes dernières fiches. Liste vide si tu ne crées pas."""


class Decision(BaseModel):
    should_print: bool = Field(description="créer une fiche maintenant, ou non")
    reason: str = Field(description="une phrase courte, jamais imprimée")
    concepts: list[str] = Field(
        description="trois sujets concrets si tu crées, sinon liste vide")

    @property
    def concept(self):
        """Le sujet retenu, chaîne vide s'il n'y en a pas."""
        return self.concepts[0] if self.concepts else ""


def _roots(text):
    """Les mots d'un texte, réduits à ce qui ne change pas : « gelée » vaut « gelés »."""
    words = [w for w in re.findall(r"\w{4,}", text.lower())
             if w not in generator.field_note.HOLLOW]
    return {re.sub(r"[^a-z]", "", normalize("NFD", w)).rstrip("esx")[:5] for w in words} - {""}


def _freshest(concepts, seen):
    """Les sujets, du plus neuf au plus rebattu. Le modèle s'accroche aux fiches qu'on
    lui demande d'éviter : on compte donc à sa place les mots qu'il leur reprend."""
    old = _roots(" ".join(seen))
    concepts = random.sample(concepts, len(concepts))    # à égalité, le sort tranche
    return sorted(concepts, key=lambda c: len(_roots(c) & old))


def gather_context():
    """État du monde tel que le décideur le perçoit. Pour lui donner un sens de
    plus, voir `senses.py`."""
    now = datetime.datetime.now()
    activity = memory.activity()
    return {
        "heure": now.strftime("%H:%M"),
        "date": f"{DAYS[now.weekday()]} {facts.day_name(now)} {now.year}",
        **senses.perceive(),
        "fiches_au_total": activity["total"],
        "fiches_aujourd’hui": activity["today"],
        "minutes_depuis_la_dernière": activity["minutes_since_last"],
    }


def _format_context(context):
    lines = []
    for key, value in context.items():
        if value is None:
            value = "jamais"
        lines.append(f"{key.replace('_', ' ')} : {value}")
    return "\n".join(lines)


def decide(context, model=MODEL):
    """Demande au modèle s'il veut créer. Renvoie une `Decision`."""
    client = generator._client()
    avoid = memory.recent_summaries()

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
    parsed.concepts = _freshest(parsed.concepts, avoid)
    return parsed


def main():
    ap = console.parser(__doc__)
    generator.add_model(ap)
    ap.add_argument("--json", action="store_true",
                    help="la décision seule, en JSON")
    args = ap.parse_args()

    context = gather_context()
    decision = decide(context=context, model=args.mistral)

    if args.json:
        print(json.dumps(decision.model_dump(), ensure_ascii=False, indent=2))
        return

    print(_format_context(context))
    print()
    print("CRÉER" if decision.should_print else "SE TAIRE")
    print(f"  raison : {decision.reason}")
    if decision.concept:
        print(f"  sujet : {decision.concept}")


if __name__ == "__main__":
    console.run(main)
