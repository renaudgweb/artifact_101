# Test d'impression — GT01 (Bluetooth)

## 1. Dépendances

```bash
pip install bleak Pillow --break-system-packages
sudo apt install bluetooth bluez   # généralement déjà présent sur Raspberry Pi OS
```

## 2. Vérifier que le GT01 est détecté

```bash
python3 scan_ble.py
```

Le GT01 doit apparaître dans la liste, repéré par "<-- probablement l'imprimante".
Note son adresse MAC affichée — utile si le nom Bluetooth ne remonte pas correctement.

## 3. Générer l'image de test

```bash
python3 make_test_card.py
```

→ crée `test_card.png` (384px de large, noir et blanc pur).

## 4. Imprimer

Le protocole BLE propriétaire de ce type d'imprimante est déjà reverse-engineered et
maintenu ailleurs (pas de raison de le réécrire à la main). Le projet
[catprinter (rbaron)](https://github.com/rbaron/catprinter) cible justement le GT01
par défaut :

```bash
git clone https://github.com/rbaron/catprinter
cd catprinter
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
python3 print.py ../test_card.png
```

Si plusieurs appareils BLE traînent ou que la connexion échoue, précise le nom ou
l'adresse Bluetooth relevés à l'étape 2 :

```bash
python3 print.py --devicename GT01 ../test_card.png
```

## Notes

- 384px = largeur standard 58mm/203dpi pour le GT01 (et la plupart des "cat
  printers" de cette famille). Si le rendu est coupé ou décalé, ajuste `WIDTH`
  dans `make_test_card.py`.
- Prochaine étape (Step 2 du projet) : remplacer cette carte statique par un vrai
  template Pillow qui reproduit le style "field note" — illustration, tableau
  clé/valeur, ligne "DO NOT REPLY."
---

# Archive

Remplacé par une Epson TM-T88III le 2026-12-24. Le projet n'utilise plus rien de
ce dossier, qui reste exploitable seul si le GT01 est réparé.

Dépendances, retirées du `requirements.txt` du projet :

    pip install "bleak>=0.21" "numpy<2.0" "opencv-python<5.0"

`make_test_card.py` produit désormais du 512 px pour l'Epson. Pour essayer le
GT01, utiliser plutôt `energy_test.py`, qui dessine en 384 px.

## Réglage d'encrage

Le GT01 sort les lignes de texte longues en gris et les courtes en noir : plus
une rangée compte de points, plus la tension chute sous la tête. Ni l'énergie
(déjà à `0xffff`, le maximum) ni le seuil de binarisation n'y changent quoi que
ce soit. Le remède est de ralentir l'envoi BLE — `chunk_delay` à 0.06 s au lieu
des 0.02 s de catprinter. Vérifié sur papier : encrage uniforme à 0.06.

## Panne au 2026-09-09

Le GT01 n'imprime plus qu'un fantôme : un pavé 100 % noir ne sort pas, et les
quatre valeurs d'énergie testées (`0x2000` à `0xffff`) donnent le même résultat —
la tête ne répond plus à la commande. Papier vérifié au briquet, bonne face, vrai
thermique. Pistes restantes : batterie à plat malgré le branchement (charge USB
lente, la tête tire sur la batterie pendant l'impression), protection thermique
après une dizaine d'impressions, ou tête encrassée (coton-tige à l'alcool
isopropylique).

    python energy_test.py -d <MAC> -e ffff    # témoin court après recharge
