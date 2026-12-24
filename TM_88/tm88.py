#!/usr/bin/env python3
"""tm88.py - impression sur Epson TM-T88III (port série) sous Linux.

Installation :
    pip install pyserial pillow
    sudo usermod -aG dialout $USER      # puis se reconnecter

En ligne de commande :
    python3 tm88.py --etat                     # l'imprimante répond-elle ?
    python3 tm88.py --test                     # fiche de démonstration
    python3 tm88.py --image dessin.png         # une image seule
    python3 tm88.py --fiche fiche.json         # une fiche complète
    (options : --port /dev/ttyUSB0 --baud 9600)

Depuis Python :
    from tm88 import Imprimante
    with Imprimante("/dev/ttyUSB0", 9600) as p:
        p.fiche({"titre": "SIGNAL GARDEN", "recit": "..."})

Format d'une fiche (tous les champs sont facultatifs) :
    {"titre": str, "illustration": chemin d'image, "note": str,
     "recit": str, "tableau": {cle: valeur}, "cloture": str}
"""
import argparse
import json
import sys
import textwrap
import time
import unicodedata
from datetime import datetime

import serial
from PIL import Image, ImageDraw, ImageOps

ESC, GS, DLE = b"\x1b", b"\x1d", b"\x10"
LARGEUR = 512        # points imprimables sur du papier 80 mm (180 dpi)
COLONNES = 42        # caractères par ligne en police A
BLOC = 64            # octets envoyés entre deux contrôles du signal « prête »
BANDE = 256          # lignes d'image par commande GS v 0


class ErreurImprimante(RuntimeError):
    pass


class Imprimante:
    """flux : "auto", "dsr", "cts" ou "aucun".

    pyserial ignore l'option dsrdtr sous Linux. On surveille donc nous-mêmes la
    ligne DSR (ou CTS), et on envoie les données au rythme réel de la liaison
    pour ne pas remplir la mémoire de l'adaptateur USB.
    """

    def __init__(self, port="/dev/ttyUSB0", baud=38400, flux="auto", attente=120):
        self.baud, self.attente = baud, attente
        self.serie = serial.Serial(port, baud, bytesize=8, parity="N",
                                   stopbits=1, timeout=1)
        time.sleep(0.2)
        self.flux = self._detecter_flux() if flux == "auto" else flux
        self.brut(ESC + b"@" + ESC + b"t\x10")   # réinitialise, page de code 1252

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.serie.close()

    # --- liaison série ----------------------------------------------------
    def _ligne(self, nom):
        try:
            return bool(getattr(self.serie, nom))
        except OSError:
            return False

    def _detecter_flux(self):
        for nom in ("dsr", "cts"):
            if self._ligne(nom):
                return nom
        print("Attention : ni DSR ni CTS actifs (imprimante éteinte, capot ouvert "
              "ou câble incomplet). Envoi sans contrôle de flux.", file=sys.stderr)
        return "aucun"

    def _attendre_prete(self):
        if self.flux == "aucun":
            return
        limite = time.monotonic() + self.attente
        while not self._ligne(self.flux):
            if time.monotonic() > limite:
                raise ErreurImprimante(
                    "L'imprimante reste occupée : papier, capot ou erreur ?")
            time.sleep(0.01)

    def brut(self, donnees):
        """Envoie des octets ESC/POS tels quels."""
        for i in range(0, len(donnees), BLOC):
            bloc = donnees[i:i + BLOC]
            self._attendre_prete()
            debut = time.monotonic()
            self.serie.write(bloc)
            self.serie.flush()
            # 1 octet = 10 bits sur la ligne (start + 8 + stop)
            reste = len(bloc) * 10 / self.baud - (time.monotonic() - debut)
            if reste > 0:
                time.sleep(reste)

    def etat(self):
        """Interroge l'imprimante. Lève ErreurImprimante si elle ne répond pas."""
        reponses = {}
        for n in (2, 4):
            self.serie.reset_input_buffer()
            self.serie.write(DLE + b"\x04" + bytes([n]))   # DLE EOT n, temps réel
            r = self.serie.read(1)
            if not r or r[0] & 0x93 != 0x12:
                raise ErreurImprimante(
                    f"Pas de réponse valide ({r!r}) : vérifie l'alimentation, "
                    "le câble (croisé, dit null-modem) et la vitesse.")
            reponses[n] = r[0]
        return {"capot_ouvert": bool(reponses[2] & 0x04),
                "erreur": bool(reponses[2] & 0x40),
                "papier_vide": bool(reponses[4] & 0x60),
                "papier_presque_vide": bool(reponses[4] & 0x0C)}

    # --- texte ------------------------------------------------------------
    @staticmethod
    def _encoder(texte):
        sortie = bytearray()
        for c in unicodedata.normalize("NFC", texte):
            if c == "\n":
                sortie += b"\n"
            elif unicodedata.category(c)[0] == "C":
                continue        # aucun octet de commande ne passe par le texte
            else:
                try:
                    sortie += c.encode("cp1252")
                except UnicodeEncodeError:
                    simple = unicodedata.normalize("NFKD", c)
                    sortie += simple.encode("ascii", "ignore") or b"?"
        return bytes(sortie)

    def texte(self, texte, align="gauche", gras=False, double=False):
        colonnes = COLONNES // 2 if double else COLONNES
        lignes = []
        for paragraphe in str(texte).split("\n"):
            lignes += textwrap.wrap(paragraphe, colonnes) or [""]
        position = {"gauche": 0, "centre": 1, "droite": 2}[align]
        self.brut(ESC + b"a" + bytes([position])
                  + ESC + b"E" + bytes([gras])
                  + GS + b"!" + (b"\x11" if double else b"\x00")
                  + self._encoder("\n".join(lignes) + "\n")
                  + GS + b"!\x00" + ESC + b"E\x00" + ESC + b"a\x00")

    def separateur(self):
        self.texte("-" * COLONNES)

    def tableau(self, paires, largeur_cle=15):
        largeur_val = COLONNES - largeur_cle - 1
        for cle, valeur in paires.items():
            g = textwrap.wrap(str(cle), largeur_cle) or [""]
            d = textwrap.wrap(str(valeur), largeur_val) or [""]
            for i in range(max(len(g), len(d))):
                a = g[i] if i < len(g) else ""
                b = d[i] if i < len(d) else ""
                # envoi direct : texte() supprimerait l'alignement
                self.brut(self._encoder(f"{a:<{largeur_cle}} {b}".rstrip() + "\n"))

    def avance(self, lignes=1):
        self.brut(ESC + b"d" + bytes([lignes]))

    def coupe(self):
        self.brut(GS + b"VB\x00")       # avance jusqu'à la lame puis coupe

    # --- image ------------------------------------------------------------
    @staticmethod
    def preparer(image, largeur=LARGEUR, trame=True):
        """Convertit en noir et blanc 1 bit. trame=False pour un dessin au trait."""
        if not isinstance(image, Image.Image):
            image = Image.open(image)
        image = ImageOps.exif_transpose(image).convert("RGBA")
        fond = Image.new("RGBA", image.size, "white")
        gris = Image.alpha_composite(fond, image).convert("L")
        largeur = max(8, min(largeur, LARGEUR) // 8 * 8)
        hauteur = max(1, round(gris.height * largeur / gris.width))
        gris = ImageOps.autocontrast(
            gris.resize((largeur, hauteur), Image.Resampling.LANCZOS))
        if trame:
            return gris.convert("1")                     # Floyd-Steinberg
        return gris.point(lambda v: 255 if v > 140 else 0).convert("1")

    def image(self, image, largeur=LARGEUR, trame=True):
        nb = self.preparer(image, largeur, trame)
        octets = nb.width // 8
        # Pillow : 1 = blanc ; ESC/POS : 1 = noir
        pixels = bytes(o ^ 0xFF for o in nb.tobytes())
        self.brut(ESC + b"a\x01")
        for y in range(0, nb.height, BANDE):
            h = min(BANDE, nb.height - y)
            self.brut(GS + b"v0\x00" + octets.to_bytes(2, "little")
                      + h.to_bytes(2, "little")
                      + pixels[y * octets:(y + h) * octets])
        self.brut(ESC + b"a\x00")

    # --- fiche ------------------------------------------------------------
    def fiche(self, f):
        # L'image est préparée d'abord : un fichier illisible ne gâche pas de papier.
        illustration = f.get("illustration")
        if illustration:
            illustration = self.preparer(illustration)
        if f.get("titre"):
            self.texte(f["titre"], "centre", gras=True, double=True)
            self.avance()
        if illustration:
            self.image(illustration)
            self.avance()
        if f.get("note"):
            self.texte(f["note"], gras=True)
            self.avance()
        if f.get("recit"):
            self.texte(f["recit"])
            self.avance()
        if f.get("tableau"):
            self.tableau(f["tableau"])
        if f.get("cloture"):
            self.separateur()
            self.texte(f["cloture"], "centre")
        self.coupe()


def _demo():
    im = Image.new("L", (512, 160), 255)
    d = ImageDraw.Draw(im)
    for x in range(512):
        d.line([(x, 0), (x, 60)], fill=x // 2)           # dégradé : test de trame
    for i in range(0, 512, 16):
        d.line([(i, 80), (511 - i, 159)], fill=0)        # traits fins
    return {"titre": "SIGNAL GARDEN", "illustration": im,
            "note": datetime.now().strftime("FIELD NOTE %H:%M"),
            "recit": "Où l'été s'achève, un cœur de cuivre écoute encore. "
                     "Accents : é è ê ç à ù ï œ €",
            "tableau": {"Imprimante": "Epson TM-T88III", "Interface": "série RS-232",
                        "Texte long": "une valeur qui dépasse la largeur de sa colonne"},
            "cloture": "DO NOT REPLY. Water the antenna."}


def main():
    a = argparse.ArgumentParser(description="Impression sur Epson TM-T88III")
    a.add_argument("--port", default="/dev/ttyUSB0")
    a.add_argument("--baud", type=int, default=38400)
    a.add_argument("--flux", default="auto", choices=["auto", "dsr", "cts", "aucun"])
    g = a.add_mutually_exclusive_group(required=True)
    g.add_argument("--etat", action="store_true")
    g.add_argument("--test", action="store_true")
    g.add_argument("--image", metavar="FICHIER")
    g.add_argument("--fiche", metavar="JSON")
    o = a.parse_args()
    try:
        with Imprimante(o.port, o.baud, o.flux) as p:
            if o.etat:
                print(f"Contrôle de flux : {p.flux}")
                for cle, v in p.etat().items():
                    print(f"{cle:<20} {'oui' if v else 'non'}")
            elif o.test:
                p.fiche(_demo())
            elif o.image:
                p.image(o.image)
                p.coupe()
            else:
                with open(o.fiche, encoding="utf-8") as f:
                    p.fiche(json.load(f))
    except (ErreurImprimante, serial.SerialException, OSError, ValueError) as e:
        sys.exit(f"Erreur : {e}")


if __name__ == "__main__":
    main()