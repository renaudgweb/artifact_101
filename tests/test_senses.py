#!/usr/bin/env python3
"""
Contrôle de ce que perçoit la machine, sans réseau ni Mistral.

    python -m tests.test_senses
"""
import io
import json
import os
import urllib.error
import urllib.request
from datetime import datetime, timezone

from machine import decider, senses

# réponse d'Open-Meteo pour Berlin le 2026-12-24, sans les champs inutilisés
ANSWER = {
    "current": {"time": "2026-12-24T21:45", "temperature_2m": 7.0,
                "weather_code": 2, "wind_speed_10m": 12.0, "pressure_msl": 1016.5},
    "daily": {"time": ["2026-12-24"], "sunrise": ["2026-12-24T08:16"],
              "sunset": ["2026-12-24T15:55"]},
}

# éclipses (la lune y est nouvelle ou pleine par définition) et quartiers, en UTC
MOONS = (
    ("2025-03-14 06:55", "pleine lune", 100), ("2026-02-17 12:01", "nouvelle lune", 0),
    ("2026-03-03 11:38", "pleine lune", 100), ("2026-08-12 17:37", "nouvelle lune", 0),
    ("2026-08-20 02:46", "premier quartier", 50), ("2026-09-04 07:51", "dernier quartier", 50),
)


def main():
    for when, phase, lit in MOONS:
        stamp = datetime.fromisoformat(when).replace(tzinfo=timezone.utc).timestamp()
        got = senses.moon(stamp)["lune"]
        assert got.startswith(phase), (when, got)
        assert abs(int(got.split()[-2]) - lit) <= 1, (when, got)

    asked = []

    def answering(url, timeout):
        asked.append(url)
        return io.BytesIO(json.dumps(ANSWER).encode())

    def offline(url, timeout):
        raise urllib.error.URLError("réseau coupé")

    def garbled(url, timeout):
        return io.BytesIO(b"<html>maintenance</html>")

    senses.load_dotenv = lambda *_: None            # le vrai .env ne compte pas ici
    urllib.request.urlopen = answering
    os.environ["LIEU"] = "52.5233, 13.4127"
    seen = senses.perceive()
    assert (seen["ciel"], seen["température_dehors"]) == ("nuages épars", "7 °C"), seen
    assert (seen["lever_du_soleil"], seen["coucher_du_soleil"]) == ("08:16", "15:55"), seen
    # la position exacte ne quitte pas la machine
    assert "latitude=52.5&longitude=13.4&" in asked[0], asked[0]
    assert "5233" not in asked[0] and "4127" not in asked[0], asked[0]

    # un sens en panne n'emporte ni les autres ni la décision
    for place, urlopen in (("52.5,13.4", offline), ("52.5,13.4", garbled),
                           ("Berlin", answering), ("", answering)):
        os.environ["LIEU"], urllib.request.urlopen = place, urlopen
        seen = senses.perceive()
        assert "ciel" not in seen and "lune" in seen, (place, seen)
    assert len(asked) == 1, "sans lieu lisible, rien ne doit être envoyé"

    # tout arrive jusqu'au décideur
    decider.memory.activity = lambda: {"total": 0, "today": 0, "minutes_since_last": None}
    os.environ["LIEU"], urllib.request.urlopen = "52.5,13.4", answering
    told = decider._format_context(decider.gather_context())
    for line in ("ciel : nuages épars", "lune : ", "minutes depuis la dernière : jamais"):
        assert line in told, told

    # le sujet retenu est le plus neuf des trois, à l'accord près
    seen = ["Four et silence blanc — four à pain givré", "Mouette sur radiateur"]
    ideas = ["un four à pizza gelé", "des mouettes givrées", "une fourmi chez le notaire"]
    for _ in range(9):
        assert decider._freshest(ideas, seen)[0] == ideas[2]
    assert decider._roots("les croûtes gelées") == decider._roots("la croûte gelée")
    assert decider._freshest([], seen) == [] and not decider._roots("1902 — 3 000 °C")

    print("senses : tout est bon")


if __name__ == "__main__":
    main()
