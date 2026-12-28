#!/usr/bin/env python3
"""
Contrôle de la boucle de la machine : son rythme, son plafond et ses pannes, sans réseau, sans
modèle ni imprimante, à une horloge qui avance toute seule.

    python -m tests.test_agent
"""
import io
import os
import sys
import tempfile
from contextlib import redirect_stdout
from types import SimpleNamespace

from machine import agent, config, decider, facts, field_note, generator, memory, news, refresh, senses

HOUR = 3600
clock = {"now": 0.0, "end": 0.0}
asked = []                       # l'heure de chaque question au modèle : c'est ce qui coûte
tokens = []


def sleep(seconds):
    clock["now"] += seconds
    if clock["now"] >= clock["end"]:
        raise KeyboardInterrupt


def live(hours):
    """Fait tourner la machine ce temps-là. Renvoie ce qu'elle a dit."""
    asked.clear()
    clock.update(now=0.0, end=hours * HOUR)
    said = io.StringIO()
    with redirect_stdout(said):
        try:
            agent.main()
        except KeyboardInterrupt:
            pass
    os.close(tokens.pop())       # ce que le système fait quand le programme s'arrête
    return said.getvalue()


def claim(path):
    tokens.append(claimed(path))
    return tokens[-1]


claimed, agent.claim = agent.claim, claim


def fresh(**settings):
    """Une mémoire et des réglages neufs."""
    folder = tempfile.mkdtemp()
    memory.DB_PATH, config.PATH, config.ENV, memory.ART_DIR, facts.PATH, refresh.TOKEN = (
        os.path.join(folder, name) for name in ("essai.db", "config.json", ".env", "art", "facts.json", "jeton"))
    agent.ROOT = folder          # son jeton : la vraie machine tourne peut-être à côté
    if settings:
        config.adjust(**settings)


def decide(context, model):
    asked.append(clock["now"])
    return decider.Decision(should_print=True, reason="", concepts=["un phare"])


def main():
    sys.argv = ["agent", "--sans-imprimer"]
    agent.time = SimpleNamespace(monotonic=lambda: clock["now"], time=lambda: 1.8e9 + clock["now"], sleep=sleep)
    senses.perceive = lambda: {}
    news.refresh = refresh.refresh = lambda: None
    decider.decide = decide
    generator.generate = lambda context, **_: {"title": "Un phare", "notes": []}
    field_note.render_card = lambda card, path: path
    connect = memory.connect

    # un cycle par intervalle, et la page sait depuis quand elle se repose
    fresh(interval=30.0)
    live(1.9)
    assert asked == [0, 0.5 * HOUR, HOUR, 1.5 * HOUR], asked
    assert memory.activity()["total"] == 4 and memory.setting("resting_since", 0.0) == 1.8e9 + 1.5 * HOUR

    # au plafond du jour, elle ne demande plus rien
    fresh(interval=30.0, per_day=2)
    assert "plafond du jour atteint : 2 sur 2" in live(1.9) and len(asked) == 2

    # un modèle en panne n'arrête rien, et ne change pas le rythme
    def broken(context, model):
        decide(context, model)
        raise RuntimeError("Mistral se repose")
    fresh(interval=30.0)
    decider.decide = broken
    assert live(1.9).count("cycle en erreur : Mistral se repose") == len(asked) == 4
    decider.decide = decide

    # une mémoire où l'on ne peut plus écrire (carte SD passée en lecture seule) non plus : chaque
    # cycle interroge le modèle, elle n'en fait pas un par minute
    def frozen():
        conn = connect()
        if asked:                # elle s'est éveillée normalement
            conn.execute("PRAGMA query_only = 1")
        return conn
    fresh(interval=30.0)
    memory.connect = frozen
    said = live(1.9)
    assert asked == [0, 0.5 * HOUR, HOUR, 1.5 * HOUR], f"{len(asked)} cycles au lieu de 4"
    assert said.count("repos troublé") == 4, "la panne se dit une fois par repos"

    # la mémoire revenue, la page retrouve l'heure où ce repos a commencé
    def healed():
        return (connect if clock["now"] > 600 else frozen)()
    memory.connect = healed
    live(0.4)
    assert memory.setting("resting_since", 0.0) == 1.8e9
    memory.connect = connect

    # des réglages illisibles pendant le repos ne l'arrêtent pas davantage
    fresh(interval=30.0)
    interval = agent.interval

    def lost():
        if 600 < clock["now"] < 900:
            raise OSError("disque absent")
        return interval()
    agent.interval = lost
    live(0.9)
    assert asked == [0, 0.5 * HOUR], asked
    agent.interval = interval

    # une fiche faite à la main, sans titre ni faits, se garde et ne gêne pas les suivantes
    fresh()
    for bare in ({"title": None, "notes": None}, {"title": ""}, {}):
        number, _ = memory.save(bare)
        assert memory.card(number)["title"] == "Sans titre", bare
    memory.save({"title": "Un phare", "notes": [{"text": "Il est éteint."}]})
    assert memory.recent_notes() == {"Il est éteint."}
    print("agent : tout est bon")


if __name__ == "__main__":
    main()
