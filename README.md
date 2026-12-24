# AI Artifact Machine

Un agent décide de créer une fiche « field note », la compose en image et
l'imprime sur une Epson TM-T88III (port série, papier 80 mm, coupe automatique).

Chaque fiche est un mot géant couché sur toute la bande, dont les lettres abritent
les textes. Tourner le papier d'un quart de tour vers la gauche pour le lire.

## 1. Installation

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
sudo apt install fonts-liberation fonts-dejavu-core fonts-dejavu-extra
sudo usermod -aG dialout $USER     # accès au port série, puis se reconnecter
```

Les polices des fiches sont dans `fonts/` ; DejaVu ne sert qu'aux symboles (∅ ∑ ↺)
et Liberation qu'à la mire.

`make_card.py --generate` et `agent.py` lisent leurs réglages dans un fichier `.env`
à la racine, un par ligne :

```
MISTRAL_API_KEY=…
LIEU=52.5,13.4
```

`LIEU` est la latitude et la longitude de la machine, pour la météo (ici Berlin).
Sans lui, tout fonctionne, sauf qu'elle ne voit pas le ciel.

## 2. Vérifier que l'imprimante répond

```bash
python TM_88/tm88.py --etat
```

Réponse attendue : `Contrôle de flux : dsr`, puis « non » partout.

Par défaut, le port est `/dev/ttyUSB0` à 38400 bauds. La vitesse doit être celle
des interrupteurs DIP de l'imprimante. Avec plusieurs adaptateurs USB-série, le
numéro du port peut changer d'un démarrage à l'autre : le chemin donné par
`ls /dev/serial/by-id/` est stable et s'utilise avec `-d`.

## 3. Imprimer une première fiche

```bash
python make_card.py --no-memory --print
```

Une fiche mesure de 28 à 37 cm et prend 40 à 50 secondes à 38400 bauds.

## 4. Utiliser le projet

| Commande | Effet |
|---|---|
| `python make_card.py mon.json --print` | compose et imprime une fiche écrite à la main |
| `python make_card.py --generate --print` | demande une fiche à Mistral, puis l'imprime |
| `python agent.py` | boucle autonome, une sollicitation toutes les 30 minutes |
| `python agent.py --once --dry-run` | un seul cycle, sans imprimer |
| `python senses.py` | ce que la machine perçoit en ce moment |
| `python calibration.py --print` | mire : densités, traits, corps de texte |
| `python test_field_note.py` | contrôle du rendu des fiches |
| `python test_printer.py` | contrôle de l'envoi, sans imprimante ni papier |
| `python test_senses.py` | contrôle de la perception, sans réseau |

Les commandes qui impriment acceptent `-d/--device` (port série) et `-b/--baud`
(vitesse). `make_card.py` accepte aussi `-t/--threshold` : plus il est haut, plus
le texte est gras.

Dans une fiche écrite à la main, trois champs commandent le dessin (la liste
complète est en tête de `field_note.py`) :

| Champ | Effet |
|---|---|
| `emphasis` | son dernier mot fort, de 4 à 12 lettres, devient le mot géant ; ↺ le remplace dans la phrase |
| `field_note_time` | la nuit : tout est positif à midi, négatif à minuit |
| `silence` | minutes depuis la fiche précédente : la plante grandit avec lui et fleurit au bout d'une semaine |

## 5. Ce que la machine perçoit

Avant chaque décision, `agent.py` relève l'état du monde (`senses.py`) :

| Sens | Relevés | Source |
|---|---|---|
| le ciel | temps, température, vent, pression, lever et coucher du soleil | [Open-Meteo](https://open-meteo.com/) ([CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)), gratuit et sans clé pour un usage non commercial |
| la lune | phase et part éclairée | calculée |
| son corps | sa température, depuis quand elle est allumée | Linux |

Un sens en panne est signalé dans le journal, et la machine décide sans lui. Pour
brancher un vrai capteur (lumière, bruit, présence), écrire dans `senses.py` une
fonction qui renvoie `{nom: valeur}` et l'ajouter à `SENSES`.

Open-Meteo reçoit la position arrondie au dixième de degré, une dizaine de
kilomètres. Mistral reçoit les relevés, pas la position.

## 6. Si rien ne sort

| Message | À vérifier |
|---|---|
| `Port série … inutilisable` | adaptateur USB débranché, mauvais port (`-d`), utilisateur absent du groupe `dialout` |
| `Pas de réponse valide` | imprimante éteinte, câble (croisé, dit null-modem), vitesse (`-b`) |
| `Capot ouvert`, `Plus de papier` | refermer le capot, changer le rouleau |
| `L'imprimante signale une erreur` | voyant ERROR : éteindre puis rallumer l'imprimante |
| `L'imprimante reste occupée` | papier ou capot pendant l'impression ; l'envoi attend 2 minutes avant d'abandonner |

Une fiche qui n'a pas pu sortir reste en mémoire, marquée « non imprimée »
(`python memory.py`). Après une impression interrompue il n'y a rien à faire : la
suivante remet l'imprimante en ordre avant de commencer.

Ne pas lancer deux impressions en même temps (par exemple `make_card.py --print`
pendant que `agent.py` imprime) : les deux fiches se mélangeraient.

## Licence

Code sous licence MIT (`LICENSE`). Les polices Noto de `fonts/` restent sous licence
SIL OFL 1.1 (`fonts/OFL.txt`).
