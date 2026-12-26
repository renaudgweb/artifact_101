# Machine à artefacts

Une machine décide seule de créer une fiche, l'écrit, la compose et l'imprime sur une
Epson TM-T88III (port série, papier de 80 mm, coupe automatique).

Chaque fiche est un mot géant couché sur toute la bande, dont les lettres abritent les
textes. Un quart de tour vers la gauche, et il se lit. Une règle y est imprimée :
**ce qui penche est vrai, le reste est rêvé.** Le romain est la voix du modèle de
langue, qui invente. L'italique est celle des faits, tous vérifiables, avec leur source.

## 1. Installation

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
sudo apt install fonts-dejavu-core fonts-dejavu-extra
sudo usermod -aG dialout $USER     # accès au port série, puis se reconnecter
```

Les polices des fiches sont dans `machine/fonts/` ; DejaVu ne sert qu'aux symboles (∅ ∑ ↺).

Les commandes qui interrogent Mistral lisent leurs réglages dans un fichier `.env` à la
racine, un par ligne :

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

Le port est d'ordinaire `/dev/ttyUSB0`, à 38400 bauds. La vitesse doit être celle des
interrupteurs DIP de l'imprimante. Avec plusieurs adaptateurs USB-série, le numéro du
port peut changer d'un démarrage à l'autre : le chemin donné par
`ls /dev/serial/by-id/` est stable et s'utilise avec `-d`.

## 3. Imprimer une première fiche

```bash
python -m machine.make_card --oublier --imprimer
```

Une fiche mesure environ 35 cm et sort en 45 secondes à 38400 bauds.

## 4. Utiliser le projet

Toutes les commandes se lancent depuis la racine du projet, environnement activé.

| Commande | Effet |
|---|---|
| `python -m machine.make_card ma_fiche.json --imprimer` | compose et imprime une fiche écrite à la main |
| `python -m machine.make_card --inventer --imprimer` | demande une fiche à Mistral, puis l'imprime |
| `python -m machine.agent` | la machine livrée à elle-même : un cycle toutes les 30 minutes |
| `python -m machine.agent --une-fois --sans-imprimer` | un seul cycle, pour voir |
| `python -m machine.web` | sa page : le rouleau, le journal, le caractère |
| `python -m machine.memory` | les dernières fiches ; `--bilan` les compte |
| `python -m machine.senses` | ce que la machine perçoit en ce moment |
| `python -m machine.facts` | ce qu'elle pourrait affirmer en ce moment |
| `python -m machine.calibration --imprimer` | mire : densités, traits, corps de texte |

Chaque commande s'explique avec `--aide`. Celles qui impriment acceptent `-d/--port` et
`-b/--vitesse`. `make_card.py --seuil` règle la graisse des lettres, `--oublier` laisse
la mémoire de la machine intacte.

Les contrôles se lancent sans imprimante, sans réseau et sans Mistral :

```bash
for controle in tests/test_*.py; do python -m "tests.$(basename "$controle" .py)"; done
```

Dans une fiche écrite à la main, ces champs commandent le dessin (la liste complète est
en tête de `machine/field_note.py`) :

| Champ | Effet |
|---|---|
| `emphasis` | son dernier mot fort, de 4 à 12 lettres, devient le mot géant ; ↺ le remplace dans la phrase |
| `field_note_time` | la nuit : tout est positif à midi, négatif à minuit ; l'heure s'écrit sur sa limite |
| `notes` | les faits, dans l'ordre des paragraphes de `text` qui les appellent : `figure` (facultatif, en grand), `text`, `source` |
| `silence` | minutes depuis la fiche précédente : la plante grandit avec lui et fleurit au bout d'une semaine |

## 5. Ouvrir sa page

```bash
python -m machine.web
```

La page s'ouvre à l'adresse http://127.0.0.1:8000, sur cet ordinateur seulement. Pour la
voir depuis un téléphone ou un autre ordinateur de la maison :

```bash
python -m machine.web -a 0.0.0.0:8000
```

- **Le rouleau** : toutes les fiches, couchées pour que leur mot se lise. Le blanc qui les
  sépare a la hauteur du silence de la machine. On lui demande ici une fiche, sur un sujet
  ou non ; chaque fiche a sa page, où on l'imprime.
- **Le journal** : ce qui s'est passé, et pourquoi elle s'est tue.
- **Son caractère** : qui elle est, à quel rythme elle réfléchit, combien de fiches elle
  fait par jour. Un réglage vaut tout de suite, sans relancer la machine.

La page suit la règle des fiches, avec une loi de plus : ce qui est souligné obéit. La nuit
y tombe et s'y retire à l'heure qu'il est.

La page et la machine sont deux programmes : pour que la machine décide seule, lancer
aussi `python -m machine.agent`, ou l'installer à demeure (partie 6). Ses options `-i` et
`--par-jour` sont retenues d'une fois sur l'autre et s'affichent sur la page.

**Pas de mot de passe** : qui ouvre la page peut imprimer et changer les réglages. Elle
refuse les visites venues d'un autre site, mais ne doit jamais être ouverte sur Internet.

## 6. La laisser vivre seule

Sur le Raspberry Pi, un service éveille la machine au démarrage et la relance une minute
après un arrêt imprévu. À installer depuis la racine du projet, une fois l'imprimante et le
fichier `.env` vérifiés :

```bash
sed "s|RACINE|$PWD|; s|QUI|$USER|" machine/machine.service | sudo tee /etc/systemd/system/machine.service
sudo systemctl enable --now machine
```

Sa page a son propre service, facultatif et indépendant : l'une peut s'arrêter sans l'autre.

```bash
sed "s|RACINE|$PWD|; s|QUI|$USER|" machine/machine-web.service | sudo tee /etc/systemd/system/machine-web.service
sudo systemctl enable --now machine-web
```

Elle s'ouvre alors à toute la maison, à l'adresse `http://<nom du Raspberry Pi>.local:8000`.

| Commande | Effet |
|---|---|
| `journalctl -u machine -f` | suivre ce qu'elle fait ; Ctrl-C pour cesser de regarder, elle continue |
| `sudo systemctl restart machine` | la relancer, après une mise à jour du programme ou du `.env` |
| `sudo systemctl stop machine` | l'arrêter jusqu'au prochain démarrage du Raspberry Pi |

Pour la page, les mêmes commandes avec `machine-web`.

Une fois installés, les services s'activent et se désactivent ensemble, ou un seul à la fois
en ne gardant que son nom :

```bash
sudo systemctl enable --now machine machine-web     # activer : tout de suite, puis à chaque démarrage
sudo systemctl disable --now machine machine-web    # désactiver : arrêt, et plus rien au démarrage
systemctl is-enabled machine machine-web            # enabled : activé ; disabled : désactivé
```

Au démarrage, la machine attend que le Raspberry Pi ait reçu l'heure du réseau, pour ne pas
imprimer une fausse date. `timedatectl` dit s'il est à l'heure et dans le bon fuseau ; sinon,
`sudo timedatectl set-timezone Europe/Berlin`.

Pour un autre port série, ajouter `-d` et son chemin à la fin de la ligne `ExecStart`, avec
`sudo systemctl edit --full machine`, puis relancer. La page imprime aussi : faire de même
avec `machine-web`.

## 7. D'où vient ce qui penche

Le modèle n'écrit jamais un fait. On lui en propose une quinzaine, il choisit par numéro
ceux dont il part, et le programme les imprime tels quels. Un passage où il glisse un
chiffre ou un nom propre est écarté.

| Information | Source |
|---|---|
| des faits et des citations vérifiés un par un | `machine/facts.json`, avec l'adresse de chaque source |
| un événement du même jour, une autre année ; le jour républicain | [Wikipédia](https://fr.wikipedia.org/) ([CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/deed.fr)) |
| l'origine du mot géant | [Wiktionnaire](https://fr.wiktionary.org/) (CC BY-SA 4.0) |
| temps, température, vent, pression, lever et coucher du soleil | [Open-Meteo](https://open-meteo.com/) ([CC BY 4.0](https://creativecommons.org/licenses/by/4.0/deed.fr)), gratuit et sans clé pour un usage non commercial |
| phase de la lune, heure décimale, longueur du papier | calculées par la machine |
| sa température, depuis quand elle est allumée | Linux |

**Ajouter un fait** : une entrée de plus dans `machine/facts.json`, 140 caractères au plus, avec
sa source et l'adresse où la vérifier. `python -m tests.test_facts` contrôle la forme ; la
vérité, elle, se vérifie à la main.

**Brancher un capteur** (lumière, bruit, présence) : écrire dans `machine/senses.py` une fonction
qui renvoie `{nom: valeur}` et l'ajouter à `SENSES`. La machine en tiendra compte pour
décider ; pour que la fiche le cite, lui donner une phrase dans `facts.measured()`.

Une source en panne est signalée dans le journal, et la machine s'en passe.

**Ce qui sort de la machine** : Open-Meteo reçoit la position arrondie au dixième de
degré, une dizaine de kilomètres. Wikipédia et le Wiktionnaire reçoivent la date et le
mot géant. Mistral reçoit les relevés et les titres des fiches passées. La position n'y
est pas, mais les heures du soleil la laissent deviner. Elles s'impriment aussi sur la
fiche et s'affichent sur la page : y penser avant d'en publier une image.

## 8. Si rien ne sort

| Message | À vérifier |
|---|---|
| `Port série … inutilisable` | adaptateur USB débranché, mauvais port (`-d`), utilisateur absent du groupe `dialout` |
| `Pas de réponse valide` | imprimante éteinte, câble (croisé, dit null-modem), vitesse (`-b`) |
| `Capot ouvert`, `Plus de papier` | refermer le capot, changer le rouleau |
| `L'imprimante signale une erreur` | voyant ERROR : éteindre puis rallumer l'imprimante |
| `L'imprimante reste occupée` | papier ou capot pendant l'impression ; l'envoi attend 2 minutes avant d'abandonner |
| `l'adresse … est déjà prise` | la page est déjà ouverte ailleurs, peut-être par son service ; en choisir une autre (`-a 127.0.0.1:8001`) |
| `Une machine tourne déjà` | le service est en marche ; `sudo systemctl stop machine` avant de la lancer à la main |
| `No module named 'machine'` | commande lancée hors de la racine du projet |
| `le serveur a répondu 401` ou `403` | clé Mistral fausse, ou modèle absent de l'abonnement (`-m`) |

Une fiche qui n'a pas pu sortir reste en mémoire, marquée « non imprimée ». Après une
impression interrompue il n'y a rien à faire : la suivante remet l'imprimante en ordre
avant de commencer.

Deux impressions lancées en même temps ne se mélangent pas : la seconde attend son tour.
Seul `TM_88/tm88.py`, utilisé directement, ne connaît pas cette file d'attente.

## Où se trouve quoi

```
machine/           le programme
  agent.py           la boucle autonome
  web.py             sa page, avec templates/ et static/
  make_card.py       composer et imprimer une fiche
  calibration.py     la mire
  decider.py         décider de créer
  generator.py       écrire les rêves
  facts.py           rassembler les faits, dont facts.json
  senses.py          percevoir le ciel, la lune, son corps
  memory.py          retenir les fiches, le journal, les réglages
  field_note.py      composer l'image, avec illustration.py et fonts/
  printer.py         l'envoyer à l'imprimante
  console.py         l'aide et les pannes, en français
  machine.service    son éveil au démarrage du Raspberry Pi
  machine-web.service   l'ouverture de sa page, de même
tests/             les contrôles
TM_88/tm88.py      le pilote de l'imprimante
sample_artifact.json   la fiche d'exemple
```

La machine crée à côté, hors de git : `artifacts.db` (sa mémoire) et `art/` (ses images).

## Licence

Code sous licence MIT (`LICENSE`). Les polices Noto de `machine/fonts/` restent sous licence
SIL OFL 1.1 (`machine/fonts/OFL.txt`).
