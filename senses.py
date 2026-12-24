#!/usr/bin/env python3
"""
Étape 7 du MVP : ce que la machine perçoit du monde.

Trois sens, sans matériel ajouté : le ciel au-dessus d'elle (Open-Meteo, sans
clé), la lune (calculée) et son propre corps (les capteurs que Linux expose).
Pour brancher un vrai capteur, écrire une fonction qui renvoie {nom: valeur} et
l'ajouter à `SENSES`.

La météo doit savoir où se trouve la machine : `LIEU=latitude,longitude` dans
`.env`, qui n'est pas publié. La position est arrondie au dixième de degré, une
dizaine de kilomètres, avant de quitter la machine.

    python senses.py            # ce qu'elle perçoit maintenant, sans Mistral
"""
import json
import math
import os
import time
import urllib.request

from dotenv import load_dotenv

_ENV_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")

# codes de l'Organisation météorologique mondiale, tels qu'Open-Meteo les emploie
SKY = {
    0: "dégagé", 1: "presque dégagé", 2: "nuages épars", 3: "couvert",
    45: "brouillard", 48: "brouillard givrant",
    51: "bruine légère", 53: "bruine", 55: "bruine dense",
    56: "bruine verglaçante", 57: "bruine verglaçante dense",
    61: "pluie faible", 63: "pluie", 65: "forte pluie",
    66: "pluie verglaçante", 67: "forte pluie verglaçante",
    71: "neige faible", 73: "neige", 75: "forte neige", 77: "neige en grains",
    80: "averses faibles", 81: "averses", 82: "averses violentes",
    85: "averses de neige", 86: "fortes averses de neige",
    95: "orage", 96: "orage et grêle", 97: "violent orage",
    99: "violent orage et grêle",
}

PHASES = ("nouvelle lune", "premier croissant", "premier quartier",
          "gibbeuse croissante", "pleine lune", "gibbeuse décroissante",
          "dernier quartier", "dernier croissant")
NEW_MOON = 947182440         # 6 janvier 2000, 18 h 14 UTC
LUNATION = 29.530588853      # jours


def weather():
    """Le ciel au-dessus de la machine. Données Open-Meteo.com (CC BY 4.0)."""
    load_dotenv(_ENV_PATH)
    place = os.environ.get("LIEU")
    if not place:
        raise RuntimeError("LIEU=latitude,longitude manque dans .env")
    lat, lon = (round(float(x), 1) for x in place.split(","))
    url = ("https://api.open-meteo.com/v1/forecast"
           f"?latitude={lat}&longitude={lon}&timezone=auto&forecast_days=1"
           "&current=weather_code,temperature_2m,wind_speed_10m,pressure_msl"
           "&daily=sunrise,sunset")
    with urllib.request.urlopen(url, timeout=10) as response:
        data = json.load(response)
    now, today = data["current"], data["daily"]
    return {
        "ciel": SKY.get(now["weather_code"], "indéchiffrable"),
        "température_dehors": f"{now['temperature_2m']:.0f} °C",
        "vent": f"{now['wind_speed_10m']:.0f} km/h",
        "pression": f"{now['pressure_msl']:.0f} hPa",
        "lever_du_soleil": today["sunrise"][0][-5:],
        "coucher_du_soleil": today["sunset"][0][-5:],
    }


def moon(now=None):
    """La phase de la lune.

    ponytail: lunaison moyenne, fausse de 14 h au pire sur sept éclipses ; passer
    aux termes périodiques de Meeus si une fiche doit un jour dater une éclipse.
    """
    age = ((time.time() if now is None else now) - NEW_MOON) / 86400 % LUNATION
    lit = (1 - math.cos(2 * math.pi * age / LUNATION)) / 2
    return {"lune": f"{PHASES[round(age / LUNATION * 8) % 8]}, "
                    f"éclairée à {lit * 100:.0f} %"}


def body():
    """Sa propre chaleur, et depuis quand elle est éveillée."""
    with open("/sys/class/thermal/thermal_zone0/temp") as fh:
        heat = int(fh.read()) / 1000
    with open("/proc/uptime") as fh:
        awake = float(fh.read().split()[0]) / 3600
    # sans l'échelle, le modèle prend 43 °C pour une fièvre
    return {"température_de_ton_processeur":
                f"{heat:.0f} °C (normale de 35 à 65, surchauffe à 80)",
            "éveillée_depuis": f"{awake:.0f} h"}


SENSES = (weather, moon, body)


def perceive():
    """Tout ce que la machine perçoit. Un sens en panne se signale et se tait :
    sans réseau ni capteur, elle peut encore décider."""
    seen = {}
    for sense in SENSES:
        try:
            seen.update(sense())
        except Exception as exc:
            print(f"sens indisponible ({sense.__name__}) : {exc}", flush=True)
    return seen


if __name__ == "__main__":
    for name, value in perceive().items():
        print(f"{name.replace('_', ' ')} : {value}")
