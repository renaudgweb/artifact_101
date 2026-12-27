#!/usr/bin/env python3
"""
Ce que la machine perçoit du monde.

Trois sens, sans matériel ajouté : le ciel au-dessus d'elle (Open-Meteo, sans
clé), la lune (calculée) et son propre corps (les capteurs que Linux expose).
Pour brancher un vrai capteur, écrire une fonction qui renvoie {nom: valeur} et
l'ajouter à `SENSES`.

La météo doit savoir où se trouve la machine : `position`, « latitude,longitude »,
dans `config.json`, qui n'est pas publié. Elle est arrondie au dixième de degré, une
dizaine de kilomètres, avant de quitter la machine.

    python -m machine.senses            # ce qu'elle perçoit maintenant, sans modèle
"""
import json
import math
import time
import urllib.parse
import urllib.request

from machine import config, console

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
J2000 = 946728000            # 1er janvier 2000 à midi, origine des tables


def weather():
    """Le ciel au-dessus de la machine. Données Open-Meteo.com (CC BY 4.0)."""
    try:
        lat, lon = (round(float(x), 1) for x in config.position().split(","))
    except ValueError:
        raise RuntimeError("elle ne sait pas où elle se trouve ; pour le lui dire : "
                           "python -m machine.first_run --ville") from None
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


def towns(name):
    """Les villes de ce nom : [(nom complet, « latitude,longitude »)]. Données Open-Meteo.com."""
    url = "https://geocoding-api.open-meteo.com/v1/search?" + urllib.parse.urlencode(
        {"name": name, "count": 5, "language": "fr"})
    with urllib.request.urlopen(url, timeout=10) as response:
        found = json.load(response).get("results", [])
    return [(", ".join(dict.fromkeys(town[part] for part in ("name", "admin2", "admin1", "country")
                                     if town.get(part))),
             f"{town['latitude']:.1f},{town['longitude']:.1f}") for town in found]


def moon(now=None):
    """La phase de la lune, juste à 1 % près.

    Angle entre le soleil et elle, corrigé des six plus gros écarts : Jean Meeus,
    « Astronomical Algorithms », chapitre 48.
    """
    days = ((time.time() if now is None else now) - J2000) / 86400

    def sin(degrees):
        return math.sin(math.radians(degrees))

    mean = 297.8502 + 12.190749117 * days
    of_sun, of_moon = 357.5291 + 0.985600281 * days, 134.9634 + 13.06499295 * days
    angle = (mean + 6.289 * sin(of_moon) - 2.1 * sin(of_sun)
             + 1.274 * sin(2 * mean - of_moon) + 0.658 * sin(2 * mean)
             + 0.214 * sin(2 * of_moon) + 0.11 * sin(mean)) % 360
    lit = (1 - math.cos(math.radians(angle))) / 2
    return {"lune": f"{PHASES[round(angle / 45) % 8]}, éclairée à {lit * 100:.0f} %"}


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


SENSES = {"le ciel": weather, "la lune": moon, "le corps": body}


def attempt(name, read, default):
    """Interroge une source. En panne, elle se signale et se tait."""
    try:
        return read()
    except Exception as exc:
        console.log(f"{name} : pas de réponse ({console.why(exc)})")
        return default


def perceive():
    """Tout ce que la machine perçoit. Sans réseau ni capteur, elle peut encore
    décider."""
    seen = {}
    for name, sense in SENSES.items():
        seen.update(attempt(name, sense, {}))
    return seen


def main():
    console.parser(__doc__).parse_args()
    for name, value in perceive().items():
        print(f"{name.replace('_', ' ')} : {value}")


if __name__ == "__main__":
    console.run(main)
