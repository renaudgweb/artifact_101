# Machine à artefacts

Une machine décide seule de créer une fiche, l'écrit, la compose et l'imprime sur une
Epson TM-T88III (port série, papier de 80 mm, coupe automatique).

Chaque fiche est un mot géant couché sur toute la bande, dont les lettres abritent les
textes. Un quart de tour vers la gauche, et il se lit. Une règle y est imprimée :
**ce qui penche est vrai, le reste est rêvé.** Le romain est la voix du modèle de
langue, qui invente. L'italique est celle des faits, tous vérifiables, avec leur source.

## Comment elle fonctionne

Cette partie se lit sans rien connaître à la programmation. Pour installer la machine tout de suite, passer
à la [partie 1](#1-installation).

### À quoi elle sert

À rien d'utile, et c'est voulu : elle fabrique de petites œuvres de papier. Reliée à une imprimante à tickets,
comme celles des caisses de magasin, elle se demande de temps en temps si elle a quelque chose à dire. Si oui,
elle invente une fiche et l'imprime. Sinon, elle se tait jusqu'à la fois suivante. On peut aussi lui en
demander une.

Une fiche mêle des faits réels et une histoire inventée à partir d'eux. En voici un extrait, pris dans la fiche
d'exemple livrée avec le programme :

> *1802. Luke Howard donne aux nuages leurs noms latins : cumulus, stratus, cirrus.
> (Wikipédia, « Luke Howard »)*
>
> Les nuages ont été rendus à leur propriétaire, pliés, avec une étiquette au nom de personne.

La première phrase penche : elle est vraie, et donne sa source. La seconde est droite : elle est rêvée. Le mot
géant de cette fiche est SILENCE, le dernier d'une phrase de l'histoire, « Rien n'est tombé, sauf le silence. »

### Le parcours d'une fiche

```mermaid
%%{init: {"flowchart": {"wrappingWidth": 340}}}%%
flowchart TD
    reveil(["Toutes les 30 minutes,<br/>la machine s'interroge"])
    demande(["Quelqu'un demande une fiche<br/>sur sa page"])
    plafond{"Déjà 12 fiches<br/>aujourd'hui ?"}
    monde[/"Heure, météo, lune,<br/>chaleur de l'ordinateur"/]
    regarde["1 · Elle regarde autour d'elle"]
    envie{"2 · A-t-elle quelque<br/>chose à dire ?"}
    sources[/"Journaux, Wikipédia,<br/>son recueil de faits"/]
    faits["3 · Elle réunit une quinzaine<br/>de faits, avec leur source"]
    reve["4 · Le modèle de langue choisit des faits<br/>et invente une histoire autour"]
    tri["5 · Le programme écarte tout passage<br/>qui contient un chiffre ou un nom propre"]
    image["6 · Il compose l'image de la fiche"]
    memoire[("7 · La fiche est gardée<br/>en mémoire")]
    clic(["Quelqu'un touche<br/>« L'imprimer »"])
    imprime{"8 · L'imprimante<br/>répond-elle ?"}
    fiche(["La fiche sort,<br/>le papier est coupé"])
    attente["La fiche reste en mémoire,<br/>« non imprimée »"]
    repos["9 · Elle se repose 30 minutes,<br/>relit les journaux, puis recommence"]

    reveil --> plafond
    plafond -- "non" --> regarde
    plafond -- "oui" --> repos
    demande -- "un sujet, ou rien" --> regarde
    monde -.-> regarde
    regarde -- "d'elle-même" --> envie
    regarde -- "sur demande" --> faits
    envie -- "oui, et un sujet" --> faits
    envie -- "non, et elle note pourquoi" --> repos
    sources -.-> faits
    faits -- "une liste numérotée" --> reve
    reve -- "un titre, quatre passages" --> tri
    tri -- "trois passages au plus" --> image
    image -- "une image en noir et blanc" --> memoire
    memoire -- "d'elle-même" --> imprime
    memoire -- "sur demande" --> clic
    clic --> imprime
    imprime -- "oui" --> fiche
    imprime -- "non" --> attente
    attente -. "plus tard" .-> clic
    fiche -. "d'elle-même" .-> repos
    attente -. "d'elle-même" .-> repos

    classDef machine fill:#fff,stroke:#000,color:#000
    classDef personne fill:#000,stroke:#fff,color:#fff
    classDef resultat fill:#fff,stroke:#888,color:#000,stroke-width:6px
    class reveil,plafond,monde,regarde,envie,sources,faits,reve,tri,image,memoire,imprime,attente,repos machine
    class demande,clic personne
    class fiche resultat
```

**Lire le schéma** : les cases noires sont ce que fait une personne, les blanches ce que fait la machine. Un
losange est une question. Une case penchée apporte des faits, comme l'italique des fiches. Le cadre épais est le
résultat. « D'elle-même » est le chemin que suit la machine quand elle vit seule, « sur demande » celui d'une
fiche que quelqu'un lui a demandée.

**Le départ.** Il y en a deux. Seule, la machine s'interroge dès qu'on la lance, puis après chaque repos de
30 minutes. Elle ne crée pas plus de 12 fiches par jour : au-delà, elle attend le lendemain. Ces deux nombres se
règlent. Ou bien quelqu'un lui demande une fiche sur sa page, avec un sujet ou non : elle l'écrit alors sans se
demander si elle en a envie, même si les 12 sont atteintes. Cette fiche compte dans le total du jour. Tout peut
aussi se faire depuis un terminal, avec les commandes de la [partie 4](#4-utiliser-le-projet).

1. **Regarder autour d'elle.** Elle relève l'heure, la météo, la lune, la chaleur de son ordinateur, et depuis
   combien de temps elle n'a rien créé.
2. **Décider.** Elle confie ces relevés à un *modèle de langue*, un programme qui sait écrire, joint par Internet.
   Il répond oui ou non, et pourquoi. Si c'est oui, il propose trois sujets, et le programme garde celui qui
   ressemble le moins aux dernières fiches. Si c'est non, la raison va dans son journal.
3. **Réunir des faits.** Des titres de presse, un événement arrivé le même jour une autre année, des relevés de
   l'instant, des faits de son recueil. Aucun n'est écrit par le modèle.
4. **Rêver.** Le modèle reçoit ces faits numérotés. Il écrit un titre, quatre courts passages qui partent chacun
   d'un fait, une phrase dont un mot deviendra géant, et une consigne absurde pour finir.
5. **Vérifier.** Un chiffre ou un nom propre dans un passage inventé pourrait passer pour une information : le
   programme écarte ce passage. Il en garde trois au plus, et place les faits lui-même, tels quels.
6. **Composer.** Il cherche l'origine du mot géant au Wiktionnaire, puis dessine la fiche : le mot, les textes,
   la nuit selon l'heure, la plante selon la longueur du silence.
7. **Garder.** La fiche entre en mémoire avant d'être imprimée. Elle existe donc même si l'imprimante est éteinte.
8. **Imprimer.** Une fiche que la machine a voulue s'imprime toute seule. Une fiche demandée attend qu'on touche
   « L'imprimer ». L'imprimante est interrogée avant et après : si tout va bien les deux fois, la fiche est
   marquée « imprimée ».
9. **Se reposer.** Que la fiche soit sortie ou non, la machine attend le tour suivant. Pendant ce temps, elle
   relit les journaux et, tous les trente jours, renouvelle son recueil de faits.

**Quand quelque chose tombe en panne**, la machine ne s'arrête pas : elle le note dans son journal et continue.

- Une source de faits se tait, la météo par exemple : elle s'en passe.
- Le modèle ne répond pas : elle s'adresse au suivant, si l'on en a mis plusieurs en service. Si aucun ne répond,
  ou s'il n'y a pas d'Internet, il n'y a pas de fiche cette fois-là : elle se repose, puis recommence.
- L'imprimante ne répond pas : la fiche reste en mémoire, « non imprimée ». La machine ne réessaie pas
  d'elle-même ; on l'imprime plus tard, depuis la page.

### Ce qui entre, ce qui sort

| Ce qu'on lui donne | Est-ce obligatoire ? |
|---|---|
| la clé d'un modèle de langue | oui, sans elle la machine ne peut rien écrire |
| sa ville, pour la météo | non ; sans réponse, c'est Saint-Étienne |
| un sujet de fiche | non ; elle en trouve un |
| ses réglages : rythme, caractère, journaux, mots écartés | non ; tout est déjà réglé au départ |

Le reste, elle va le chercher elle-même : la [partie 7](#7-doù-vient-ce-qui-penche) dit où, et ce qu'elle envoie
à l'extérieur.

| Ce qu'elle produit | Où le trouver |
|---|---|
| une fiche de papier, d'environ 35 cm | à la sortie de l'imprimante |
| la même fiche, en image | sur sa page, et dans le dossier `art/` |
| le texte de la fiche, ses faits et leurs sources | sur sa page |
| un journal : ce qu'elle a fait, pourquoi elle s'est tue, ce qui est tombé en panne | sur sa page |

### Ses parties

Il y a deux programmes. **La machine** décide, fait écrire et imprime. **Sa page**, qui s'ouvre dans un
navigateur, montre les fiches, permet d'en demander et de tout régler. Ils partagent la même mémoire et les mêmes
réglages, mais l'un peut tourner sans l'autre. Tous deux se servent de ces parties :

| Partie | Son rôle |
|---|---|
| ses sens | relever l'heure, la météo, la lune, la chaleur de l'ordinateur |
| ses lectures | lire les titres des journaux, et écarter les drames |
| ses faits | tenir le recueil, interroger Wikipédia, proposer de quoi partir |
| ses voix | parler aux modèles de langue, et passer au suivant quand l'un tombe en panne |
| la composition | transformer les textes en une image, prête à imprimer |
| sa mémoire | garder les fiches, le journal et les nouvelles, pour ne pas se répéter |
| l'impression | envoyer l'image à l'imprimante, une fiche à la fois |

Le nom des fichiers est à la fin, dans « [Où se trouve quoi](#où-se-trouve-quoi) ».

### Quelques mots

| Mot | Ce qu'il veut dire ici |
|---|---|
| modèle de langue | un programme qui écrit des textes, comme ceux de Mistral ou d'OpenAI ; il tourne chez son fournisseur, pas sur l'ordinateur |
| clé | une longue suite de signes, personnelle, qui ouvre l'accès à un modèle ; elle se garde secrète, et l'usage peut être payant |
| journal | deux sens : *le journal* de la machine, où elle note ce qui lui arrive ; *les journaux*, la presse qu'elle lit |
| terminal | la fenêtre où l'on tape des commandes ; on y colle une ligne, puis on appuie sur Entrée |
| flux RSS | la liste des derniers titres qu'un journal publie, faite pour être lue par un programme |
| service | un programme que l'ordinateur lance tout seul en s'allumant |
| port série | la prise par où l'ordinateur parle à l'imprimante, ici à travers un adaptateur USB |

## S'en servir, dans l'ordre

1. **Réunir ce qu'il faut** : un ordinateur sous Linux, Internet et une clé. La liste exacte est en
   [partie 1](#1-installation). L'imprimante peut venir plus tard.
2. **Installer** : une ligne à coller dans un terminal, puis quelques questions ([partie 1](#1-installation)). Si
   l'installation demande de redémarrer l'ordinateur, le faire avant d'imprimer.
3. **Essayer l'imprimante**, si on en a une : vérifier qu'elle répond
   ([partie 2](#2-vérifier-que-limprimante-répond)), puis imprimer la fiche d'exemple
   ([partie 3](#3-imprimer-une-première-fiche)). Ni l'un ni l'autre ne demande de clé.
4. **Lancer la machine** : « Machine à artefacts », dans le menu des applications. Sa page s'ouvre dans le
   navigateur. La fenêtre du terminal doit rester ouverte : la fermer arrête tout, sauf si la machine vit déjà
   seule (point 9).
5. **Demander une première fiche** : sur « Le rouleau », écrire un sujet, par exemple « un parapluie oublié », ou
   laisser vide, puis toucher « Demander ». La page montre le travail en cours, puis la fiche.
6. **La lire, puis l'imprimer** : « Tourner la fiche » couche le papier pour lire son mot géant, « L'imprimer »
   l'envoie à l'imprimante.
7. **La laisser décider** : il n'y a plus rien à faire. « Le rouleau » dit quand elle s'interrogera de nouveau,
   « Le journal » ce qu'elle a fait, et pourquoi elle s'est tue.
8. **La régler**, si on le souhaite : son rythme et son caractère d'abord, puis ses journaux et ses voix
   ([partie 5](#5-ouvrir-sa-page)).
9. **La faire vivre seule**, dès que l'ordinateur s'allume, sans fenêtre à garder ouverte
   ([partie 6](#6-la-laisser-vivre-seule)).

Si rien ne sort, ou si un message inquiète, la [partie 8](#8-si-rien-ne-sort) dit quoi vérifier.

## 1. Installation

**Ce qu'il faut** : un ordinateur sous Debian 12, Ubuntu 22.04, Linux Mint 21, Raspberry Pi OS, ou
plus récent ; Internet ; un compte qui a les droits d'administrateur ; une clé de
[Mistral](https://console.mistral.ai/), que l'installation demandera, ou celle d'un autre fournisseur
(partie 5, « Choisir ses voix »). L'imprimante peut attendre : sans elle, les fiches se lisent sur la
page. Ni Windows ni macOS.

Ouvrir un terminal, y coller cette ligne (Ctrl+Maj+V), puis Entrée :

```bash
u=https://raw.githubusercontent.com/renaudgweb/artifact_101/main/install.sh; bash <(wget -nv -O- $u || curl -fsSL $u)
```

Le programme se range dans un dossier `artifact_101`, là où se trouve le terminal : le dossier
personnel, à son ouverture. Pour le mettre ailleurs, y aller d'abord (`cd Documents`). Tout ce qui manque s'installe, puis viennent les
questions, où Entrée suffit pour passer : la clé, la ville (pour la météo), si la machine doit vivre
seule dès que l'ordinateur s'allume, et si sa page s'ouvre alors à toute la maison (partie 6).

**La lancer** : « Machine à artefacts », dans le menu des applications, ou `bash launch.sh` dans son
dossier. Sa page s'ouvre dans le navigateur, et la machine vit tant que la fenêtre du terminal reste
ouverte. Avec un autre port série : `bash launch.sh -d /dev/ttyUSB1`.

**La mettre à jour**, réparer l'installation, donner plus tard la clé ou la ville : coller de nouveau
la même ligne, depuis le même endroit ou depuis le dossier du programme. Ce qui est en place n'est pas refait. Les réglages, la mémoire, les images et les
services déjà installés ne sont jamais écrasés ; un fichier du programme modifié sur place non plus :
s'il gêne la mise à jour, elle s'arrête et le dit.

Une machine installée avant le 27 décembre 2026 garde son caractère, son intervalle et ses fiches
par jour : ils sont repris de sa mémoire. Sa ville, qui était `LIEU` dans `.env`, n'y est plus lue :
la mise à jour la redemande.

**Depuis un ZIP ou une clé USB** : `bash install.sh` dans le dossier du programme l'installe là où il
est. Le ranger d'abord à sa place définitive.

**La retirer** : arrêter et désactiver ses services s'il y en a (partie 6), puis supprimer son dossier,
qui contient aussi ses fiches, et
`~/.local/share/applications/machine-a-artefacts.desktop`.

### À la main

```bash
sudo apt install python3-venv fonts-dejavu-core fonts-dejavu-extra
sudo usermod -aG dialout $USER     # accès au port série, puis redémarrer
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
python -m machine.first_run        # la clé, la ville, puis une vérification
```

Les polices des fiches sont dans `machine/fonts/` ; DejaVu ne sert qu'aux symboles (∅ ∑ ↺).

La clé est gardée dans un fichier `.env`, à la racine. Pour en changer, ou en ajouter une, l'ouvrir
dans un éditeur de texte ; il n'y a rien à relancer :

```
MISTRAL_API_KEY=…
```

La ville, pour la météo, est avec les autres réglages. Elle se change sur la page (partie 5), ou ici :

```bash
python -m machine.first_run --ville
```

Si l'on passe la question à l'installation, elle prend la météo de Saint-Étienne.

## 2. Vérifier que l'imprimante répond

```bash
cd ~/artifact_101 && source venv/bin/activate
tm88 --etat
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

Toutes les commandes se lancent depuis la racine du projet, environnement activé
(`source venv/bin/activate`).

| Commande | Effet |
|---|---|
| `python -m machine.make_card ma_fiche.json --imprimer` | compose et imprime une fiche écrite à la main |
| `python -m machine.make_card --inventer --imprimer` | fait écrire une fiche par un modèle, puis l'imprime |
| `python -m machine.agent` | la machine livrée à elle-même : un cycle toutes les 30 minutes |
| `python -m machine.agent --une-fois --sans-imprimer` | un seul cycle, pour voir |
| `python -m machine.web` | sa page : fiches, journal et réglages |
| `python -m machine.llm` | ses voix : qui a une clé, qui est en service ; `--essayer` leur pose une vraie question |
| `python -m machine.memory` | les dernières fiches ; `--bilan` les compte |
| `python -m machine.senses` | ce que la machine perçoit en ce moment |
| `python -m machine.facts` | ce qu'elle pourrait affirmer en ce moment |
| `python -m machine.refresh` | où en est le renouvellement de ses faits ; `--maintenant` le lance sans attendre |
| `python -m machine.first_run` | demande la clé et la ville si elles manquent, vérifie l'installation ; `--ville` pour changer de ville |
| `python -m machine.news` | les nouvelles qu'elle a lues, et l'état de chaque journal |
| `python -m machine.calibration --imprimer` | mire : densités, traits, corps de texte |

Chaque commande s'explique avec `--aide`. Celles qui impriment acceptent `-d/--port` et
`-b/--vitesse`. Celles qui font écrire un modèle acceptent `-m`, pour en essayer un cette fois-là :
`-m ministral-8b-latest`, ou `-m openai:` suivi de son nom. `make_card.py --seuil` règle la graisse des lettres, `--oublier` laisse
la mémoire de la machine intacte.

Les contrôles se lancent sans imprimante, sans réseau et sans clé (celui de l'installation prend
une vingtaine de secondes) :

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
| `etymology` | l'origine du mot géant, dans la marge, au pied de ses lettres |
| `silence` | minutes depuis la fiche précédente : la plante grandit avec lui et fleurit au bout d'une semaine |
| `image_path` | une image, qui prend la place de la plante |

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
- **Ses lectures** : les journaux où elle prend des titres, et les mots qui en écartent.
- **Ses voix** : les modèles de langue qui écrivent pour elle, et dans quel ordre.
- **Son caractère** : qui elle est, à quel rythme elle réfléchit, combien de fiches elle
  fait par jour.
- **Ses réglages** : sa ville, le renouvellement de ses faits, tout ce que contient `config.json`, et
  les versions précédentes.

Un réglage vaut tout de suite, sans relancer la machine, et se garde d'une fois sur l'autre.

La page suit la règle des fiches, avec une loi de plus : ce qui est souligné obéit. La nuit
y tombe et s'y retire à l'heure qu'il est.

La page et la machine sont deux programmes : pour que la machine décide seule, lancer
aussi `python -m machine.agent`, ou l'installer à demeure (partie 6). Ses options `-i` et
`--par-jour` sont retenues d'une fois sur l'autre et s'affichent sur la page.

**Un mot de passe, si l'on veut.** Sans lui, qui ouvre la page peut imprimer et changer les
réglages. Pour les réserver, ajouter une ligne à `.env` :

```
MOT_DE_PASSE=…
```

Le navigateur le demande alors avant tout changement de réglage et tout essai d'un modèle (le nom
d'utilisateur est libre). Voir les fiches, en demander et les imprimer restent ouverts à toute la
maison, de même que lire les réglages, ville comprise. Il circule en clair sur le réseau de la maison :
en choisir un qui ne serve nulle part ailleurs.

La page refuse les visites venues d'un autre site, mais ne doit jamais être ouverte sur Internet.

### Choisir ses voix

Au départ, Mistral écrit seul. Quatre autres fournisseurs peuvent le remplacer, ou prendre la suite
quand il tombe en panne. Pour chacun, créer une clé et ajouter sa ligne à `.env` :

| Fournisseur | Ligne dans `.env` | Où créer la clé |
|---|---|---|
| Mistral | `MISTRAL_API_KEY=…` | [console.mistral.ai](https://console.mistral.ai/) |
| OpenAI | `OPENAI_API_KEY=…` | [platform.openai.com](https://platform.openai.com/api-keys) |
| Anthropic | `ANTHROPIC_API_KEY=…` | [platform.claude.com](https://platform.claude.com/settings/keys) |
| Google Gemini | `GEMINI_API_KEY=…` | [aistudio.google.com](https://aistudio.google.com/apikey) |
| OpenRouter | `OPENROUTER_API_KEY=…` | [openrouter.ai](https://openrouter.ai/settings/keys) |

La clé ne passe jamais par la page, et n'y paraît jamais. Recharger « Ses voix » : le fournisseur s'y
trouve, éteint. Il ne servira qu'une fois mis en service, car il peut coûter de l'argent.

- **L'ordre** fait la priorité : tirer un nom, ou « monter » et « descendre ». La première voix parle ;
  les autres attendent qu'elle tombe en panne.
- **Les modèles** viennent du fournisseur, relus une fois par jour ou sur demande. Décider d'écrire
  est une question courte : un modèle plus petit y suffit, et se choisit à part.
- **Essayer** pose une vraie question, une petite, au modèle choisi. C'est le seul moyen de savoir si
  l'abonnement l'ouvre : certains fournisseurs montrent aussi ceux qu'ils refusent.
- **Retenir** enregistre ; rien ne compte avant.

| Ce qui arrive | Ce qu'elle fait |
|---|---|
| trop de demandes | elle attend 20, 45 puis 90 secondes, et passe à la voix suivante |
| panne du réseau ou du fournisseur | elle passe tout de suite à la suivante |
| clé refusée, crédit insuffisant, modèle fermé | de même |
| réponse inutilisable | de même |

Une voix qui vient de tomber en panne passe derrière les autres : dix minutes pour une panne, une
heure pour un refus. Changer `.env` ou le modèle lui redonne sa place. Le journal dit qui a failli,
pourquoi, et qui a pris la suite.

La consigne a été réglée pour Mistral, sur vingt-cinq fiches. Un autre modèle écrira autrement.

### Choisir ses journaux

« Ajouter un journal », ou toucher le nom d'un journal pour le changer : son nom, sa portée
(local, national, international), le temps entre deux lectures, l'adresse de son flux RSS, ou
de plusieurs, une par ligne.

- **Essayer** lit le flux sans rien enregistrer et montre ce qu'elle en ferait : les titres
  qu'elle peut dire, ceux qu'un mot arrête, et lequel. Si l'on donne l'adresse du site, elle
  cherche le flux qu'il annonce et le propose.
- **Retenir** vérifie les adresses nouvelles avant de les garder. Hors ligne, « Retenir quand
  même » passe outre.
- **Mettre en pause** le fait taire sans rien perdre. **Retirer** se confirme, et oublie aussi
  les nouvelles gardées de lui.

Une heure entre deux lectures convient à un journal qui publie sans cesse, trois à six heures à
celui qui donne quelques articles par jour.

### Choisir les mots écartés

Un titre qui contient l'un de ces mots ne devient jamais un fait. Ils sont rangés en listes, « Les
drames » et « Ce qui n'affirme rien » pour commencer ; chacune se règle à part, et on peut en
ajouter. Une liste regarde dans le titre seul, ou aussi dans le résumé et la rubrique.

Dans une liste, on corrige un mot en l'écrivant, on le décoche pour le mettre en pause, on le vide
pour le retirer. Les accents et les majuscules ne comptent pas.

| Écrire | Pour écarter |
|---|---|
| `guerre` | le mot, et son pluriel |
| `bombard*` | tout ce qui commence ainsi : bombarder, bombardement |
| `direct…` | un titre qui commence par là |
| `… ?` | un titre qui finit par là |

### Renouveler ses faits

Son recueil de faits se réexamine tous les trente jours, tout seul, pendant le repos de la machine ou
quand la page est ouverte. « Ses réglages » permet de l'interdire, de changer le nombre de jours, de 1
à 365, et de le lancer tout de suite. Il y est dit quand a eu lieu le dernier, quand viendra le
prochain, et comment le dernier s'est passé.

- **Elle relit** l'article d'où vient chaque fait, s'il a changé depuis la dernière fois. Un fait que son
  article contredit est remplacé par la phrase de l'article, ou retiré si elle ne tient pas sur une fiche.
- **Elle cherche du neuf** dans « Le saviez-vous ? », la rubrique de Wikipédia : six faits au plus à la
  fois, comparés à leur article avant d'entrer.
- **Elle ne touche à rien** dans le doute : un fait dont l'article ne parle plus reste. Si un nombre qu'il
  donne ne se trouve pas dans l'article, le journal demande de le vérifier à la main.

Le modèle choisit et compare, il n'écrit pas : chaque phrase est recopiée de Wikipédia par le programme,
qui vérifie qu'elle s'y trouve mot pour mot. Le journal dit ce qui est entré, corrigé ou parti. Un modèle
se trompe parfois : sur six erreurs glissées exprès, celui du début en a vu quatre.

Cela prend une dizaine de minutes la première fois, beaucoup moins ensuite, et ne se fait jamais deux
fois en même temps. Une machine au repos attend d'avoir fini pour réfléchir de nouveau. Une panne laisse tout en l'état : elle réessaie le lendemain, ou quand on le lui demande.

Trois réglages de `config.json` le gouvernent :

| Réglage | Au départ | Effet |
|---|---|---|
| `FACTS_REFRESH_ENABLED` | `true` | `false` : seulement quand on le demande |
| `FACTS_REFRESH_INTERVAL_DAYS` | `30` | le nombre de jours entre deux renouvellements |
| `FACTS_LAST_REFRESH` | `null` | la date du dernier réussi, qu'elle écrit elle-même |

### Où vont les réglages

Dans `config.json`, à la racine, que la page écrit : il n'y a pas à l'ouvrir. Il tient les
journaux, les mots écartés, les voix, le caractère, l'intervalle, les fiches par jour, la ville et le
renouvellement des faits ; les options `-i` et `--par-jour` de la machine y écrivent aussi. Seuls les clés et le mot de passe restent
dans `.env`. Il est propre à chaque machine et n'est pas publié. La première fois, il est créé d'après
`machine/defaults.json` ; ensuite il fait seul autorité, et une mise à jour du programme n'y touche
jamais. Le copier d'un ordinateur à l'autre emporte tous les réglages, ville comprise, mais pas les
clés. « Revenir aux journaux d'origine » et « Revenir aux mots d'origine » rendent ceux du début.

**Revenir en arrière** : avant chaque changement, la version en place est gardée, et les dix dernières
restent, de `config.json.1` à `config.json.10`. « Ses réglages » les propose, avec ce qui changerait ;
y revenir se défait de la même façon.

**Un réglage que le programme ne connaît pas**, venu d'une autre version ou ajouté à la main, n'est
jamais effacé. « Ses réglages » le montre selon son type et permet de le changer. Une entrée qui
ressemble à une clé n'est pas affichée : la page signale seulement qu'elle est mal rangée.

La ville y est sous le nom de `position` : sa latitude et sa longitude. Au départ, c'est
Saint-Étienne, `"45.4,4.4"` ; l'installation demande la bonne (partie 1). Absente du fichier, c'est
encore Saint-Étienne ; vide (`""`), la machine se passe du ciel.

Abîmé par une retouche à la main, il n'est pas écrasé : la machine suit la dernière configuration
lisible, la page dit à quelle ligne regarder, et propose de revenir à une version d'avant.

## 6. La laisser vivre seule

Un service éveille la machine au démarrage de l'ordinateur et la relance une minute après un arrêt
imprévu. Sa page a le sien, indépendant : l'un peut s'arrêter sans l'autre. L'installation propose
les deux, ainsi que d'ouvrir la page à toute la maison, à l'adresse
`http://<nom de l'ordinateur>.local:8000`. Pour les ajouter plus tard, la relancer (partie 1).

Une fois en place, l'installation n'y touche plus, sauf pour les relancer après une mise à jour.

| Commande | Effet |
|---|---|
| `journalctl -u machine -f` | suivre ce qu'elle fait ; Ctrl-C pour cesser de regarder, elle continue |
| `sudo systemctl restart machine` | la relancer |
| `sudo systemctl stop machine` | l'arrêter jusqu'au prochain démarrage de l'ordinateur |

Pour la page, les mêmes commandes avec `machine-web`.

Une fois installés, les services s'activent et se désactivent ensemble, ou un seul à la fois
en ne gardant que son nom :

```bash
sudo systemctl enable --now machine machine-web     # activer : tout de suite, puis à chaque démarrage
sudo systemctl disable --now machine machine-web    # désactiver : arrêt, et plus rien au démarrage
systemctl is-enabled machine machine-web            # enabled : activé ; disabled : désactivé
```

Au démarrage, la machine attend que l'ordinateur ait reçu l'heure du réseau, pour ne pas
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
| des anecdotes, que la machine ajoute à ces faits (partie 5) | « Le saviez-vous ? », de [Wikipédia](https://fr.wikipedia.org/) (CC BY-SA 4.0) |
| des titres de presse, avec leur date | les flux RSS du Monde, de L'Équipe, du Parisien, de Courrier international, de RFI, de France 24, et ceux qu'on ajoute (partie 5) |
| un événement du même jour, une autre année ; le jour républicain | [Wikipédia](https://fr.wikipedia.org/) ([CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/deed.fr)) |
| l'origine du mot géant | [Wiktionnaire](https://fr.wiktionary.org/) (CC BY-SA 4.0) |
| temps, température, vent, pression, lever et coucher du soleil | [Open-Meteo](https://open-meteo.com/) ([CC BY 4.0](https://creativecommons.org/licenses/by/4.0/deed.fr)), gratuit et sans clé pour un usage non commercial |
| phase de la lune, heure décimale, longueur du papier | calculées par la machine |
| sa température, depuis quand elle est allumée | Linux |

**Ajouter un fait** : une entrée de plus dans `machine/facts.json`, 140 caractères au plus, avec
sa source et l'adresse où la vérifier. `python -m tests.test_facts` contrôle la forme ; la
vérité, elle, se vérifie à la main.

Ce fichier-là est celui du début : il est publié, et le programme n'y écrit jamais. Dès qu'un
renouvellement change quelque chose, la machine en tire le sien, `facts.json`, à la racine, de même
forme, et ne se sert plus que de lui ; les dix versions précédentes restent à côté, de `facts.json.1`
à `facts.json.10`. Un fait ajouté à celui du début y entre au renouvellement suivant. On peut aussi
retoucher le sien : abîmé, il n'est pas écrasé, ceux du début servent en attendant, et « Ses réglages »
dira ce qui cloche au renouvellement suivant. Le supprimer rend ceux du début.

**Les nouvelles** passent devant le reste : elles font la moitié de ce qu'on propose au
modèle, à qui l'on demande de s'en servir, et deux tiers des faits semés sur la page, où elles
gardent leur résumé et le lien vers l'article. Une sur deux vient des journaux locaux, quand il y
en a : au départ il n'y en a pas, à chacun d'ajouter les siens. Les drames, les questions, les
directs et les réclames sont écartés, et une histoire racontée par plusieurs journaux ne compte
qu'une fois. Journaux et mots se règlent sur la page (partie 5).

Les flux se relisent seuls, pendant le repos de la machine ou quand la page est ouverte. Les
cent dernières nouvelles de chaque journal restent dans `artifacts.db`, et **y restent sans
réseau** : on réessaie alors toutes les dix minutes. Un journal en panne n'empêche pas de lire
les autres. Sans aucune nouvelle en mémoire, la machine se sert de ses autres faits, comme avant.

**Brancher un capteur** (lumière, bruit, présence) : écrire dans `machine/senses.py` une fonction
qui renvoie `{nom: valeur}` et l'ajouter à `SENSES`. La machine en tiendra compte pour
décider ; pour que la fiche le cite, lui donner une phrase dans `facts.measured()`.

Une source en panne est signalée dans le journal, et la machine s'en passe.

**Ce qui sort de la machine** : chaque journal voit passer une demande de flux, comme d'un
lecteur RSS. Certains refusent que leurs textes servent à une intelligence artificielle, et
l'écrivent dans leur `robots.txt` ; or les titres retenus sont envoyés au modèle. Pour un usage
personnel, c'est à chacun d'en juger ; pour s'en passer, mettre le journal en pause.

Open-Meteo reçoit la position arrondie au dixième de
degré, une dizaine de kilomètres. Wikipédia et le Wiktionnaire reçoivent la date et le
mot géant, et voient quels articles elle relit quand elle renouvelle ses faits. Le fournisseur du
modèle, Mistral au départ, reçoit les relevés, des titres de presse, les titres des fiches passées et,
lors d'un renouvellement, ses faits avec des extraits de leurs articles ; avec plusieurs voix en
service, chacun de ceux qui prennent la parole les reçoit, et OpenRouter les confie à d'autres. La position n'y est pas, mais les heures du soleil et les journaux de la région la
laissent deviner. Ils s'impriment aussi sur la fiche et s'affichent sur la page : y penser avant
d'en publier une image.

## 8. Si rien ne sort

| Message | À vérifier |
|---|---|
| `Installation arrêtée` | la raison suit ; corriger, puis coller de nouveau la même ligne. Le détail est dans `install.log` |
| `Port série … inutilisable` | adaptateur USB débranché, mauvais port (`-d`), ordinateur pas redémarré depuis l'installation, utilisateur absent du groupe `dialout` |
| `Pas de réponse valide` | imprimante éteinte, câble (croisé, dit null-modem), vitesse (`-b`) |
| `Capot ouvert`, `Plus de papier` | refermer le capot, changer le rouleau |
| `L'imprimante signale une erreur` | voyant ERROR : éteindre puis rallumer l'imprimante |
| `L'imprimante reste occupée` | papier ou capot pendant l'impression ; l'envoi attend 2 minutes avant d'abandonner |
| `l'adresse … est déjà prise` | la page est déjà ouverte ailleurs, peut-être par son service ; en choisir une autre (`-a 127.0.0.1:8001`) |
| `Une machine tourne déjà` | le service est en marche ; `sudo systemctl stop machine` avant de la lancer à la main |
| `No module named 'machine'` | commande lancée hors de la racine du projet |
| `aucune voix en service n'a de clé et de modèle` | pas encore de clé : relancer l'installation, elle la demandera ; ou un fournisseur a sa clé mais n'est pas en service, sur « Ses voix » |
| `aucune voix n'a répondu` | chacune dit pourquoi, à la suite |
| `ses faits restent tels quels` | le renouvellement a échoué, la raison suit ; rien n'est perdu, elle réessaiera le lendemain |
| `le serveur a répondu 401` | clé fausse ou retirée, dans `.env` |
| `le serveur a répondu 402` | crédit insuffisant chez ce fournisseur |
| `le serveur a répondu 403` | modèle absent de l'abonnement : « Essayer » en montre un qui répond |
| `sa réponse est coupée` | le modèle n'a pas su s'arrêter ; en choisir un plus grand |

Une fiche qui n'a pas pu sortir reste en mémoire, marquée « non imprimée ». Après une
impression interrompue il n'y a rien à faire : la suivante remet l'imprimante en ordre
avant de commencer.

Deux impressions lancées en même temps ne se mélangent pas : la seconde attend son tour.
Seule la commande `tm88`, utilisée directement, ne connaît pas cette file d'attente.

## Où se trouve quoi

```
install.sh         l'installer, la mettre à jour
launch.sh          l'éveiller et ouvrir sa page
machine/           le programme
  first_run.py       demander la clé et la ville, vérifier l'installation
  agent.py           la boucle autonome
  web.py             sa page, avec templates/ et static/
  make_card.py       composer et imprimer une fiche
  calibration.py     la mire
  decider.py         décider de créer
  generator.py       écrire les rêves
  llm.py             parler aux modèles de langue, et passer de l'un à l'autre
  facts.py           rassembler les faits, dont facts.json
  refresh.py         les renouveler
  news.py            lire les journaux
  config.py          garder les réglages, d'après defaults.json la première fois
  senses.py          percevoir le ciel, la lune, son corps
  memory.py          retenir les fiches, le journal, les nouvelles
  field_note.py      composer l'image, avec illustration.py et fonts/
  printer.py         l'envoyer à l'imprimante, par la bibliothèque tm88
  console.py         l'aide et les pannes, en français
  machine.service    son éveil au démarrage de l'ordinateur
  machine-web.service   l'ouverture de sa page, de même
tests/             les contrôles
sample_artifact.json   la fiche d'exemple
```

À côté, hors de git, car propres à chaque machine : `artifacts.db` (sa mémoire), `art/` (ses images),
`config.json` et ses copies (ses réglages, dont sa ville), `facts.json` et ses copies (ses faits, une
fois renouvelés), `.env` (ses clés), `venv/` et `install.log`.

## Licence

Code sous licence MIT (`LICENSE`). Les polices Noto de `machine/fonts/` restent sous licence
SIL OFL 1.1 (`machine/fonts/OFL.txt`).
