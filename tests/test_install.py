#!/usr/bin/env python3
"""
Contrôle de `install.sh` sur des copies du projet, sans réseau ni droits d'administrateur :
`sudo`, `systemctl` et `id` sont remplacés par des doublures qui notent ce qu'on leur demande.

    python -m tests.test_install
"""
import json
import os
import shutil
import subprocess
import sysconfig
import tempfile

from machine import ROOT

# ce qui est propre à cette machine ne se copie pas
PRIVATE = shutil.ignore_patterns(".env", ".git", ".claude", "venv", "art", "artifacts.db*", "config.json*",
                                 "*.log", "__pycache__", "*.png")
DOUBLES = {
    "sudo": 'echo "$*" >>"$ESSAI/sudo"',
    "systemctl": 'cat "$ESSAI/service" 2>/dev/null; true',
    "id": 'if [ "$*" = -u ] && [ -e "$ESSAI/root" ]; then echo 0; else exec /usr/bin/id "$@"; fi',
}

BASE = tempfile.mkdtemp()
SHELF = os.path.join(BASE, "maison", ".local", "share", "applications")


def write(path, text, mode="w"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, mode, encoding="utf-8") as fh:
        fh.write(text)


def read(*path):
    with open(os.path.join(*path), encoding="utf-8") as fh:
        return fh.read()


def asked():
    """Ce qui a été demandé en administrateur depuis la dernière fois."""
    path = os.path.join(BASE, "sudo")
    said = read(path) if os.path.exists(path) else ""
    write(path, "")
    return said


def bash(command, **more):
    env = {"PATH": f"{BASE}/doublures:/usr/bin:/bin", "HOME": f"{BASE}/maison", "LANG": "C.UTF-8",
           "ESSAI": BASE, "PIP_NO_INDEX": "1", "GIT_AUTHOR_NAME": "x", "GIT_COMMITTER_NAME": "x",
           "GIT_AUTHOR_EMAIL": "x@x", "GIT_COMMITTER_EMAIL": "x@x", "GIT_CONFIG_NOSYSTEM": "1",
           # GitHub, c'est la copie d'à côté
           "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_VALUE_0": "https://github.com/renaudgweb/artifact_101.git",
           "GIT_CONFIG_KEY_0": f"url.{BASE}/github.insteadOf", **more}
    done = subprocess.run(["bash", "-c", command], env=env, stdin=subprocess.DEVNULL, timeout=300,
                          capture_output=True, text=True, cwd=BASE)
    return done.returncode, done.stdout + done.stderr


def lend_libraries(project):
    """Un environnement neuf, où les bibliothèques d'ici passent pour installées."""
    code, said = bash(f'/usr/bin/python3 -m venv "{project}/venv"')
    assert not code, said
    code, folder = bash(f'"{project}/venv/bin/python" -c "import sysconfig; '
                        'print(sysconfig.get_path(\'purelib\'))"')
    write(os.path.join(folder.strip(), "pret.pth"), sysconfig.get_path("purelib") + "\n")


def own(project):
    """Tout ce qui appartient à la personne, tel quel."""
    kept = {}
    for name in (".env", "config.json", "artifacts.db", "art/0001_essai.png"):
        with open(os.path.join(project, name), "rb") as fh:
            kept[name] = fh.read()
    return kept


def test_in_place():
    project = os.path.join(BASE, "Machine à essayer")            # espace et accent compris
    shutil.copytree(ROOT, project, ignore=PRIVATE)
    lend_libraries(project)
    install = f'bash "{project}/install.sh"'

    code, said = bash(install)
    assert not code and "La machine est installée" in said, said
    assert json.loads(read(project, "config.json")) == json.loads(read(ROOT, "machine/defaults.json"))
    assert os.path.isfile(os.path.join(project, "artifacts.db"))
    assert os.path.isdir(os.path.join(project, "art"))
    assert not os.path.exists(os.path.join(project, ".env")), "sans terminal, rien n'est inventé"
    assert f'Exec=bash "{project}/launch.sh"' in read(SHELF, "machine-a-artefacts.desktop")
    assert "systemctl" not in asked(), "sans réponse, pas de service"

    # une réinstallation, avec des réglages, des fiches et des services retouchés
    write(os.path.join(project, ".env"), "MISTRAL_API_KEY=x")
    write(os.path.join(project, "art", "0001_essai.png"), "une fiche")
    settings = {**json.loads(read(project, "config.json")), "interval": 7, "personality": "Têtue.",
                "position": "52.5,13.4"}
    write(os.path.join(project, "config.json"), json.dumps(settings))
    write(os.path.join(BASE, "service"), project + "\n")
    before = own(project)
    for _ in range(2):
        code, said = bash(install)
        assert not code and "gardé tel quel" in said, said
        assert own(project) == before
        assert os.listdir(SHELF) == ["machine-a-artefacts.desktop"]
        orders = asked()
        assert orders.count("systemctl try-restart") == 2 and "install -m" not in orders, orders

    # des services qui font vivre une autre copie ne sont pas détournés
    write(os.path.join(BASE, "service"), "/ailleurs\n")
    code, said = bash(install)
    assert not code and "une autre copie, dans /ailleurs" in said and "systemctl" not in asked(), said
    os.remove(os.path.join(BASE, "service"))

    # le dossier a changé de place : le raccourci suit, sans se dédoubler
    moved = os.path.join(BASE, "Rangée")
    os.rename(project, moved)
    code, said = bash(f'bash "{moved}/install.sh"')
    assert not code and own(moved) == before, said
    assert os.listdir(SHELF) == ["machine-a-artefacts.desktop"]
    assert f'"{moved}/launch.sh"' in read(SHELF, "machine-a-artefacts.desktop")

    # ce qu'il refuse, et pourquoi
    write(os.path.join(BASE, "root"), "")
    code, said = bash(f'bash "{moved}/install.sh"')
    assert code == 1 and "sans sudo" in said, said
    os.remove(os.path.join(BASE, "root"))
    odd = os.path.join(BASE, "100 % à moi")
    os.rename(moved, odd)
    code, said = bash(f'bash "{odd}/install.sh"')
    assert code == 1 and "un signe" in said, said


def test_pasted_line():
    # collée depuis un autre dossier que le dossier personnel : c'est là qu'elle s'installe
    here = os.path.join(BASE, "maison", "Documents")
    github, home = os.path.join(BASE, "github"), os.path.join(here, "artifact_101")
    pasted = f'cd "{here}" && bash <(cat "{ROOT}/install.sh")'
    commit = f'cd "{github}" && git add -A && git commit -qm essai'
    shutil.copytree(ROOT, github, ignore=PRIVATE)
    code, said = bash(f'git init -q "{github}" && {commit}')
    assert not code, said

    os.makedirs(home)
    code, said = bash(pasted)
    assert code == 1 and "contient autre chose" in said, said
    os.rmdir(home)

    # sans réseau, le programme arrive mais pas ses bibliothèques : on le dit, sans anglais
    code, said = bash(pasted)
    assert code == 1 and "les bibliothèques ne s'installent pas" in said, said
    assert f"{home}/install.log" in said and "No matching" not in said, said
    assert "No matching" in read(home, "install.log")

    # la même ligne reprend où elle en était, puis met à jour
    lend_libraries(home)
    write(os.path.join(github, "README.md"), "\nDu neuf.\n", "a")
    bash(commit)
    code, said = bash(pasted)
    assert not code and "Mise à jour du programme" in said, said
    assert read(home, "README.md").endswith("Du neuf.\n")

    # collée depuis le dossier du programme, elle le met à jour sans en loger un second dedans
    code, said = bash(f'cd "{home}" && bash <(cat "{ROOT}/install.sh")')
    assert not code and f"Mise à jour du programme, dans {home}\n" in said, said
    assert not os.path.exists(os.path.join(home, "artifact_101")), said

    # un fait ajouté à la main n'est jamais écrasé
    write(os.path.join(home, "machine", "facts.json"), "\n", "a")
    mine = read(home, "machine", "facts.json")
    code, said = bash(pasted)
    assert not code and read(home, "machine", "facts.json") == mine, said
    write(os.path.join(github, "machine", "facts.json"), "\n\n", "a")
    bash(commit)
    code, said = bash(pasted)
    assert code == 1 and "tes fichiers sont intacts" in said, said
    assert read(home, "machine", "facts.json") == mine


def main():
    for name, text in DOUBLES.items():
        write(os.path.join(BASE, "doublures", name), f"#!/bin/bash\n{text}\n")
        os.chmod(os.path.join(BASE, "doublures", name), 0o755)
    try:
        test_in_place()
        test_pasted_line()
    finally:
        shutil.rmtree(BASE)
    print("installation : tout est bon")


if __name__ == "__main__":
    main()
