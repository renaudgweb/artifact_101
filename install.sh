#!/usr/bin/env bash
# Installe la machine à artefacts, ou la met à jour. À coller dans un terminal :
#
#   u=https://raw.githubusercontent.com/renaudgweb/artifact_101/main/install.sh; bash <(wget -nv -O- $u || curl -fsSL $u)
#
# Elle s'installe alors dans un dossier artifact_101, là où se trouve le terminal ; lancée depuis
# ce dossier, elle le met à jour. Depuis un dossier du programme déjà copié,
# `bash install.sh` l'installe sur place, sans rien télécharger d'elle.
#
# On peut le relancer quand on veut : ce qui est en place n'est pas refait, et ni les réglages
# (.env, config.json) ni la mémoire (artifacts.db, art/) ne sont jamais écrasés.
#
# Pour Debian 12, Ubuntu 22.04, Linux Mint 21, Raspberry Pi OS, ou plus récents.
set -u

REPO=https://github.com/renaudgweb/artifact_101.git
ME=$(id -un)
LOG=$(mktemp)                   # ce que disent apt et pip ; puis install.log, dans le projet

say()  { printf '\n→ %s\n' "$*"; }
fail() {
    printf '\nInstallation arrêtée : %s\n' "$*" >&2
    if [ -s "$LOG" ]; then printf 'Le détail est dans %s\n' "$LOG" >&2; else rm -f "$LOG"; fi
    exit 1
}
trap 'printf "\n"; fail "interrompue. Relance-la, elle reprendra où elle en était."' INT

ask() {                         # oui ou non ; sans terminal, c'est non
    local answer
    [ -t 0 ] && read -rp "$* [o/N] " answer && [[ $answer == [oOyY]* ]]
}

rights() {                      # les droits d'administrateur sont-ils là, pour cette commande ?
    { command -v sudo && sudo true; } >>"$LOG" ||
        fail "il faut les droits d'administrateur. Si « $ME » ne les a pas, fais lancer ceci par
quelqu'un qui les a, puis recommence :
  $*"
}

admin() {
    rights "$@"
    sudo "$@" >>"$LOG" 2>&1
}

packages() {                    # installe les paquets du système qui manquent
    local name missing=()
    for name; do
        dpkg-query -W -f='${Status}' "$name" 2>>"$LOG" | grep -q 'ok installed' || missing+=("$name")
    done
    [ ${#missing[@]} -gt 0 ] || return 0
    echo "Il manque : ${missing[*]}. Ton mot de passe d'ordinateur peut être demandé."
    rights apt-get install -y "${missing[@]}"
    admin apt-get update        # un dépôt en panne n'empêche pas forcément la suite
    admin env DEBIAN_FRONTEND=noninteractive \
        apt-get -o DPkg::Lock::Timeout=300 install -y "${missing[@]}" ||
        fail "les paquets ${missing[*]} ne s'installent pas. Internet est-il accessible ?"
}

download() {                    # la ligne collée : va chercher le programme, ou sa mise à jour
    local target=$PWD/artifact_101
    [ -f machine/agent.py ] && target=$PWD    # lancée depuis le programme : sur place
    if [ ! -e "$target" ]; then
        say "Téléchargement du programme dans $target"
        packages git
        git clone "$REPO" "$target" >>"$LOG" 2>&1 ||
            fail "le programme ne se télécharge pas. Internet est-il accessible ?"
    elif [ -d "$target/.git" ]; then
        say "Mise à jour du programme, dans $target"
        packages git
        git -C "$target" pull --ff-only >>"$LOG" 2>&1 ||
            fail "la mise à jour ne passe pas : pas d'Internet, ou des fichiers du programme
modifiés sur place. Rien n'a changé, tes fichiers sont intacts."
    elif [ -f "$target/machine/agent.py" ]; then
        say "Programme copié à la main dans $target : installé tel quel, sans mise à jour"
    else
        fail "le dossier $target existe déjà et contient autre chose. Renomme-le, puis recommence."
    fi
    rm -f "$LOG"
    exec bash "$target/install.sh"
}

shortcut() {                    # une entrée dans le menu des applications, une seule
    local file=${XDG_DATA_HOME:-$HOME/.local/share}/applications/machine-a-artefacts.desktop
    grep -qsF "\"$ROOT/launch.sh\"" "$file" && return
    mkdir -p "$(dirname "$file")" && cat >"$file" <<END
[Desktop Entry]
Type=Application
Name=Machine à artefacts
Comment=Éveille la machine et ouvre sa page
Exec=bash "$ROOT/launch.sh"
Icon=printer
Terminal=true
Categories=Utility;
END
}

services() {                    # la faire vivre seule, si on le souhaite
    local unit where found='' door='/^ExecStart/s| -a 0\.0\.0\.0:8000||'
    [ -d /run/systemd/system ] || return 0
    for unit in machine machine-web; do
        where=$(systemctl show -p WorkingDirectory --value "$unit.service" 2>>"$LOG")
        [ -n "$where" ] || continue
        found=1                 # déjà installé, peut-être retouché : on ne le réécrit pas
        if [ "$where" = "$ROOT" ]; then
            admin systemctl try-restart "$unit" || fail "le service $unit ne redémarre pas."
            echo "Service $unit déjà installé : gardé tel quel, et relancé s'il était en marche."
        else
            echo "Attention : le service $unit fait vivre une autre copie, dans $where. Il reste ainsi."
        fi
    done
    [ -z "$found" ] || return 0

    ask "La faire vivre seule, dès que l'ordinateur s'allume ? Conseillé sur un Raspberry Pi." ||
        return 0
    ask "Ouvrir aussi sa page aux autres appareils de la maison ? Il n'y a pas de mot de passe :
qui l'ouvre peut imprimer. À éviter sur un ordinateur qui se déplace." && door=''
    for unit in machine machine-web; do
        sed "s|RACINE|$ROOT|; s|QUI|$ME|; $door" "machine/$unit.service" >"$unit.tmp"
        admin install -m 644 "$unit.tmp" "/etc/systemd/system/$unit.service" ||
            fail "le service $unit ne s'installe pas."
        rm -f "$unit.tmp"
    done
    { admin systemctl daemon-reload && admin systemctl enable --now machine machine-web; } ||
        fail "les services ne démarrent pas."
    echo "Elle est éveillée, et le sera à chaque démarrage."
    [ -n "$door" ] || echo "Sa page, dans toute la maison : http://$(hostname).local:8000/
ou http://$(hostname -I | cut -d' ' -f1):8000/"
}

main() {
    [ "$(id -u)" -ne 0 ] || fail "lance-la sans sudo, avec ton compte habituel. Ton mot de passe
sera demandé quand il le faudra."
    command -v apt-get >/dev/null || fail "ce système n'est pas pris en charge. Il faut Debian 12,
Ubuntu 22.04, Linux Mint 21, Raspberry Pi OS, ou plus récent."

    ROOT=$(dirname "$(readlink -f "${BASH_SOURCE[0]:-}")")
    [ -f "$ROOT/machine/agent.py" ] || download

    # ni le raccourci ni les services ne savent lire un tel chemin
    [[ $ROOT != *[\"\'\\\$\`%\|\&]* ]] || fail "le chemin « $ROOT » contient un signe
gênant. Range le programme dans un dossier au nom plus simple."
    cd "$ROOT" || fail "le dossier $ROOT ne s'ouvre pas."
    rm -f "$LOG"
    LOG=$ROOT/install.log
    : >"$LOG" || fail "impossible d'écrire dans $ROOT. Ce dossier est-il bien à toi ?"

    say "Paquets du système"
    packages python3-venv fonts-dejavu-core fonts-dejavu-extra
    /usr/bin/python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))' ||
        fail "$(/usr/bin/python3 -V) est trop ancien, il faut Python 3.10. Mets d'abord ton
système à jour : Debian 12, Ubuntu 22.04, ou plus récent."

    say "Bibliothèques de Python (quelques minutes la première fois)"
    # l'environnement ne contient rien de personnel ; il casse quand le système change de Python
    if ! venv/bin/python -c 'import pip' 2>>"$LOG"; then
        /usr/bin/python3 -m venv --clear venv >>"$LOG" 2>&1 ||
            fail "l'environnement de Python ne se crée pas."
    fi
    venv/bin/python -m pip install --disable-pip-version-check -r requirements.txt >>"$LOG" 2>&1 ||
        fail "les bibliothèques ne s'installent pas. Internet est-il accessible ?"

    say "Accès à l'imprimante"
    if ! id -nG "$ME" | grep -qw dialout; then
        admin usermod -aG dialout "$ME" || fail "« $ME » n'a pas pu recevoir l'accès au port série."
    fi

    say "Réglages"
    venv/bin/python -m machine.first_run || fail "les réglages n'ont pas abouti."

    say "Raccourci et démarrage"
    shortcut || fail "le raccourci ne se crée pas."
    services

    printf '\nLa machine est installée. Pour l'\''ouvrir : « Machine à artefacts », dans le menu des
applications, ou cette commande :\n  bash "%s/launch.sh"\n' "$ROOT"
    id -nG | grep -qw dialout || printf '\nRedémarre l'\''ordinateur avant d'\''imprimer : l'\''accès à
l'\''imprimante ne vaut qu'\''à partir de là.\n'
}

# lu en entier avant de commencer : la mise à jour peut remplacer ce fichier en cours de route
main; exit
