#!/usr/bin/env bash
# Éveille la machine et ouvre sa page dans le navigateur. Fermer la fenêtre arrête les deux.
# Si elle vit déjà seule (services du README, partie 6), ouvre seulement la page.
#
#   bash launch.sh
#   bash launch.sh -d /dev/ttyUSB1        # -d et -b vont à la machine et à sa page
set -u
cd "$(dirname "$(readlink -f "$0")")" || exit

page=http://127.0.0.1:8000/
python=venv/bin/python

stop() {                        # laisse lire le message : la fenêtre se ferme avec le programme
    printf '\n%s\n' "$*"
    [ ! -t 0 ] || read -rp "Entrée pour fermer." _
    exit 1
}

answers() {                     # la page est-elle ouverte, et est-ce bien la sienne ?
    "$python" - "$page" 2>/dev/null <<'END'
import sys, urllib.error, urllib.request
try:
    page = urllib.request.urlopen(sys.argv[1], timeout=5)
except urllib.error.HTTPError as exc:
    page = exc                  # en panne, mais c'est bien elle
sys.exit("la machine à artefacts</title>" not in page.read().decode())
END
}

show() {                        # à part : fermer la fenêtre ne doit pas fermer le navigateur
    nohup setsid -f xdg-open "$page" >/dev/null 2>&1 || echo "Sa page : $page"
}

"$python" -c '' 2>/dev/null || stop "La machine n'est pas installée. Lance d'abord : bash install.sh"

if answers; then
    show
    exit
fi

echo "La machine s'éveille. Garde cette fenêtre ouverte : la fermer l'arrête."
interrupted=
trap 'interrupted=1' INT
hush() { kill $(jobs -p) 2>/dev/null; }
trap hush EXIT
"$python" -m machine.agent "$@" &
{ until answers; do sleep 1; done; show; } &
"$python" -m machine.web "$@"
[ -z "$interrupted" ] || exit 0
hush
if answers; then show; exit; fi             # son service s'éveillait en même temps
stop "La page s'est arrêtée."
