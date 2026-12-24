#!/usr/bin/env python3
"""
Étape 5 du MVP : mémoire SQLite des artefacts.

Deux rôles, comme prévu dans `ai_artifact_machine_contexte.md` :
  - conserver l'historique (fiche complète, image archivée, impression ou non) ;
  - fournir au générateur ce qu'il a déjà produit, pour qu'il cesse de tourner
    autour des mêmes images.

Le schéma suit celui du document d'origine. `content` conserve le JSON entier
de la fiche : le rendu peut changer, la trace de ce qui a été créé reste.

    python memory.py            # dernières fiches
    python memory.py --stats
"""
import argparse
import json
import os
import re
import sqlite3
import unicodedata
from datetime import datetime

_HERE = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(_HERE, "artifacts.db")
ART_DIR = os.path.join(_HERE, "art")

SCHEMA = """
CREATE TABLE IF NOT EXISTS artworks (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT    NOT NULL,
    title      TEXT    NOT NULL,
    concept    TEXT,
    prompt     TEXT,
    content    TEXT    NOT NULL,
    image_path TEXT,
    printed    INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_artworks_created ON artworks(created_at DESC);
"""


def connect(db_path=DB_PATH):
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def _slug(text, max_len=40):
    """Nom de fichier ASCII : les titres contiennent volontiers ∅ ou des accents."""
    text = unicodedata.normalize("NFKD", text)
    text = text.encode("ascii", "ignore").decode("ascii").lower()
    text = re.sub(r"[^a-z0-9]+", "_", text).strip("_")
    return (text[:max_len] or "sans_titre")


def save(card, image_path=None, printed=False, db_path=DB_PATH):
    """Enregistre une fiche. Renvoie (id, chemin de l'image archivée)."""
    conn = connect(db_path)
    with conn:
        cur = conn.execute(
            "INSERT INTO artworks (created_at, title, concept, prompt, content,"
            " image_path, printed) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                datetime.now().isoformat(timespec="seconds"),
                card.get("title", "Untitled"),
                card.get("concept", ""),
                card.get("image_prompt", ""),
                json.dumps(card, ensure_ascii=False),
                None,
                int(printed),
            ),
        )
        artifact_id = cur.lastrowid

    archived = None
    if image_path and os.path.exists(image_path):
        archived = archive_image(image_path, artifact_id, card.get("title", ""))
        with conn:
            conn.execute("UPDATE artworks SET image_path = ? WHERE id = ?",
                         (archived, artifact_id))
    conn.close()
    return artifact_id, archived


def archive_image(src, artifact_id, title):
    """Copie l'image dans art/ sous la forme 0001_titre.png."""
    os.makedirs(ART_DIR, exist_ok=True)
    dest = os.path.join(ART_DIR, f"{artifact_id:04d}_{_slug(title)}.png")
    with open(src, "rb") as fh_in, open(dest, "wb") as fh_out:
        fh_out.write(fh_in.read())
    return os.path.relpath(dest, _HERE)


def mark_printed(artifact_id, db_path=DB_PATH):
    conn = connect(db_path)
    with conn:
        conn.execute("UPDATE artworks SET printed = 1 WHERE id = ?",
                     (artifact_id,))
    conn.close()


def recent(limit=10, db_path=DB_PATH):
    conn = connect(db_path)
    rows = conn.execute(
        "SELECT * FROM artworks ORDER BY id DESC LIMIT ?", (limit,)
    ).fetchall()
    conn.close()
    return rows


def recent_summaries(limit=12, db_path=DB_PATH):
    """Titres et concepts déjà produits, pour l'anti-répétition."""
    rows = recent(limit, db_path)
    out = []
    for r in rows:
        out.append(f"{r['title']}" + (f" — {r['concept']}" if r["concept"] else ""))
    return out


def activity(db_path=DB_PATH):
    """Rythme récent de production, pour le décideur de l'étape 6.

    Sans ces repères il répond toujours pareil : rien ne lui dit s'il vient de
    créer ou s'il se tait depuis des heures.
    """
    conn = connect(db_path)
    today = datetime.now().strftime("%Y-%m-%d")
    row = conn.execute(
        "SELECT COUNT(*) AS total,"
        " SUM(CASE WHEN created_at >= ? THEN 1 ELSE 0 END) AS today,"
        " MAX(created_at) AS last FROM artworks", (today,)
    ).fetchone()
    conn.close()

    minutes = None
    if row["last"]:
        delta = datetime.now() - datetime.fromisoformat(row["last"])
        minutes = int(delta.total_seconds() // 60)
    return {
        "total": row["total"] or 0,
        "today": row["today"] or 0,
        "last_created_at": row["last"],
        "minutes_since_last": minutes,
    }


def stats(db_path=DB_PATH):
    conn = connect(db_path)
    row = conn.execute(
        "SELECT COUNT(*) AS n, SUM(printed) AS printed, MIN(created_at) AS first,"
        " MAX(created_at) AS last FROM artworks"
    ).fetchone()
    conn.close()
    return dict(row)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("-n", "--limit", type=int, default=10)
    ap.add_argument("--stats", action="store_true")
    args = ap.parse_args()

    if args.stats:
        s = stats()
        print(f"{s['n'] or 0} fiches, {s['printed'] or 0} imprimées")
        if s["first"]:
            print(f"de {s['first']} à {s['last']}")
        return

    rows = recent(args.limit)
    if not rows:
        print("Mémoire vide.")
        return
    for r in rows:
        mark = "imprimée" if r["printed"] else "non imprimée"
        print(f"{r['id']:4d}  {r['created_at']}  {mark}")
        print(f"      « {r['title']} »"
              + (f" — {r['concept']}" if r["concept"] else ""))


if __name__ == "__main__":
    main()
