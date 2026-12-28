#!/usr/bin/env python3
"""
La mémoire de la machine : ses fiches, son journal et les nouvelles, dans une base SQLite.
Ses réglages, eux, sont dans `config.json` (`config.py`).

Cinq rôles :
  - garder l'historique (fiche complète, image archivée, imprimée ou non) ;
  - rappeler à la machine ce qu'elle a déjà fait, pour qu'elle cesse de tourner
    autour des mêmes images ;
  - relier la machine (`agent.py`) et sa page (`web.py`), qui tournent séparément ;
  - garder les nouvelles que lit `news.py`, pour qu'il en reste sans réseau ;
  - retenir où en était la source de chaque fait quand `refresh.py` l'a relue.

Le contenu entier de chaque fiche est conservé : le rendu peut changer, la trace de
ce qui a été créé reste.

    python -m machine.memory            # les dernières fiches
    python -m machine.memory --bilan
"""
import json
import os
import re
import sqlite3
import unicodedata
from datetime import datetime

from machine import ROOT, console

DB_PATH = os.path.join(ROOT, "artifacts.db")
ART_DIR = os.path.join(ROOT, "art")

SCHEMA = """
CREATE TABLE IF NOT EXISTS artworks (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT    NOT NULL,
    title      TEXT    NOT NULL,
    concept    TEXT,
    content    TEXT    NOT NULL,
    image_path TEXT,
    printed    INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_artworks_created ON artworks(created_at DESC);
CREATE TABLE IF NOT EXISTS journal (at TEXT NOT NULL, line TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS settings (name TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS news (
    url       TEXT PRIMARY KEY,
    paper     TEXT NOT NULL,
    title     TEXT NOT NULL,
    summary   TEXT NOT NULL,
    rubrics   TEXT NOT NULL,
    published TEXT,
    seen      TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS feeds (
    url      TEXT PRIMARY KEY,
    due      REAL    NOT NULL,
    failures INTEGER NOT NULL DEFAULT 0,
    etag     TEXT,
    modified TEXT
);
CREATE TABLE IF NOT EXISTS sources (
    fact     TEXT PRIMARY KEY,
    revision INTEGER,
    passages TEXT,
    gone     INTEGER NOT NULL DEFAULT 0
);
"""


def connect():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def _slug(text, max_len=40):
    """Nom de fichier ASCII : les titres contiennent volontiers ∅ ou des accents."""
    text = unicodedata.normalize("NFKD", text)
    text = text.encode("ascii", "ignore").decode("ascii").lower()
    text = re.sub(r"[^a-z0-9]+", "_", text).strip("_")
    return (text[:max_len] or "sans_titre")


def save(card, image_path=None):
    """Enregistre une fiche. Renvoie (id, chemin de l'image archivée)."""
    title = card.get("title") or "Sans titre"        # comme sur le papier
    conn = connect()
    with conn:
        cur = conn.execute(
            "INSERT INTO artworks (created_at, title, concept, content)"
            " VALUES (?, ?, ?, ?)",
            (
                datetime.now().isoformat(timespec="seconds"),
                title,
                card.get("concept", ""),
                json.dumps(card, ensure_ascii=False),
            ),
        )
        artifact_id = cur.lastrowid

    archived = None
    if image_path and os.path.exists(image_path):
        archived = archive_image(image_path, artifact_id, title)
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
    return os.path.relpath(dest, ROOT)


def mark_printed(artifact_id):
    conn = connect()
    with conn:
        conn.execute("UPDATE artworks SET printed = 1 WHERE id = ?",
                     (artifact_id,))
    conn.close()


def recent(limit=10, before=None):
    """Les dernières fiches, ou les dernières avant la fiche nº `before`."""
    conn = connect()
    rows = conn.execute(
        "SELECT * FROM artworks WHERE id < ? ORDER BY id DESC LIMIT ?",
        (min(before or 1 << 62, 1 << 62), limit)
    ).fetchall()
    conn.close()
    return rows


def card(artifact_id):
    """Une fiche, ou None."""
    conn = connect()
    # SQLite refuse un nombre démesuré ; aucune fiche ne porte le nº 2^62
    row = conn.execute("SELECT * FROM artworks WHERE id = ?", (min(artifact_id, 1 << 62),)).fetchone()
    conn.close()
    return row


def note(line):
    """Ajoute une ligne au journal."""
    # ponytail: jamais purgé, 4 Mo par an à un cycle par demi-heure
    conn = connect()
    with conn:
        conn.execute("INSERT INTO journal VALUES (?, ?)",
                     (datetime.now().isoformat(timespec="seconds"), line))
    conn.close()


def journal(limit, since="", before="~"):
    """Les dernières lignes du journal entre deux dates, la plus récente d'abord."""
    conn = connect()
    rows = conn.execute(
        "SELECT at, line FROM journal WHERE at >= ? AND at < ?"
        " ORDER BY rowid DESC LIMIT ?", (since, before, limit)).fetchall()
    conn.close()
    return rows


def setting(name, default):
    """Un état partagé, du même type que `default`."""
    conn = connect()
    row = conn.execute("SELECT value FROM settings WHERE name = ?", (name,)).fetchone()
    conn.close()
    return type(default)(row["value"]) if row else default


def adjust(**values):
    """Retient des états partagés. None en oublie un."""
    conn = connect()
    with conn:
        for name, value in values.items():
            conn.execute("DELETE FROM settings WHERE name = ?", (name,))
            if value is not None:
                conn.execute("INSERT INTO settings VALUES (?, ?)", (name, str(value)))
    conn.close()


def recent_summaries(limit=12):
    """Titres et concepts déjà produits, pour l'anti-répétition."""
    rows = recent(limit)
    out = []
    for r in rows:
        out.append(f"{r['title']}" + (f" — {r['concept']}" if r["concept"] else ""))
    return out


def recent_notes(limit=20):
    """Informations déjà imprimées, pour ne pas les ressortir de sitôt."""
    cards = (json.loads(r["content"]) for r in recent(limit))
    return {note["text"] for card in cards for note in card.get("notes") or ()}


def claim_feeds(urls, now, until):
    """Réserve jusqu'à `until` ceux des flux qu'il est l'heure de relire, et renvoie leur
    état. La machine et sa page ne lisent donc jamais le même en même temps, et un flux
    dont la lecture est interrompue sera repris."""
    conn = connect()
    known = {row["url"]: dict(row) for row in conn.execute("SELECT * FROM feeds")}
    # une échéance à plus d'un jour n'existe pas : c'est l'horloge qui a reculé
    late = [url for url in urls
            if url not in known or not now < known[url]["due"] <= now + 86400]
    claimed = []
    if late:                    # sinon, rien n'est écrit : on passe ici toutes les cinq secondes
        with conn:
            claimed = [url for url in late if conn.execute(
                "INSERT INTO feeds (url, due) VALUES (?, ?) ON CONFLICT(url)"
                " DO UPDATE SET due = excluded.due WHERE feeds.due <= ? OR feeds.due > ?",
                (url, until, now, now + 86400)).rowcount]
    conn.close()
    return {url: known.get(url, {"failures": 0, "etag": None, "modified": None})
            for url in claimed}


def settle_feed(url, due, failures=0, etag=None, modified=None):
    """Retient quand relire un flux, et ce qu'il faut lui dire pour n'avoir que du neuf."""
    conn = connect()
    with conn:
        conn.execute("UPDATE feeds SET due = ?, failures = ?, etag = ?, modified = ?"
                     " WHERE url = ?", (due, failures, etag, modified, url))
    conn.close()


def feeds():
    """L'état de chaque flux."""
    conn = connect()
    rows = {row["url"]: row for row in conn.execute("SELECT * FROM feeds")}
    conn.close()
    return rows


def keep_news(paper, items, kept):
    """Garde les nouvelles d'un journal, données de la plus récente à la plus ancienne, et
    oublie les siennes au-delà des `kept` dernières."""
    seen = datetime.now().isoformat(timespec="seconds")
    conn = connect()
    with conn:
        conn.executemany(
            "INSERT INTO news VALUES (:url, :paper, :title, :summary, :rubrics, :published, :seen)"
            " ON CONFLICT(url) DO UPDATE SET title = excluded.title, summary = excluded.summary,"
            " rubrics = excluded.rubrics WHERE (news.title, news.summary, news.rubrics)"
            " <> (excluded.title, excluded.summary, excluded.rubrics)",
            [{**item, "paper": paper, "seen": seen} for item in reversed(items)])
        conn.execute(
            "DELETE FROM news WHERE paper = ?1 AND rowid NOT IN (SELECT rowid FROM news"
            " WHERE paper = ?1 ORDER BY COALESCE(published, seen) DESC, rowid DESC LIMIT ?2)",
            (paper, kept))
    conn.close()


def forget_news(papers, urls):
    """Oublie les nouvelles des journaux et l'état des flux qui ne sont pas dans ces listes."""
    conn = connect()
    with conn:
        for table, column, kept in (("news", "paper", papers), ("feeds", "url", urls)):
            conn.execute(f"DELETE FROM {table} WHERE {column} NOT IN"
                         " (SELECT value FROM json_each(?))", (json.dumps(list(kept)),))
    conn.close()


def news():
    """Les nouvelles gardées, la plus récente d'abord."""
    conn = connect()
    rows = conn.execute("SELECT * FROM news"
                        " ORDER BY COALESCE(published, seen) DESC, rowid DESC").fetchall()
    conn.close()
    return rows


def sources():
    """Ce qu'on sait de chaque fait relu : la révision de son article, l'empreinte des passages
    qui en parlent, et s'il a été retiré."""
    conn = connect()
    rows = {row["fact"]: row for row in conn.execute("SELECT * FROM sources")}
    conn.close()
    return rows


def settle_facts(rows):
    """Retient l'état de plusieurs faits : [(fait, révision, empreinte, retiré)]."""
    conn = connect()
    with conn:
        conn.executemany("INSERT OR REPLACE INTO sources VALUES (?, ?, ?, ?)", rows)
    conn.close()


def activity():
    """Rythme récent de production, pour le décideur.

    Sans ces repères il répond toujours pareil : rien ne lui dit s'il vient de
    créer ou s'il se tait depuis des heures. `total` compte aussi les fiches
    effacées : c'est lui qui numérote la suivante.
    """
    conn = connect()
    today = datetime.now().strftime("%Y-%m-%d")
    row = conn.execute(
        "SELECT MAX(id) AS total,"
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
        "minutes_since_last": minutes,
    }


def _when(stamp):
    return f"{datetime.fromisoformat(stamp):%d/%m/%Y à %H h %M}"


def stats():
    conn = connect()
    row = conn.execute(
        "SELECT COUNT(*) AS n, SUM(printed) AS printed, MIN(created_at) AS first,"
        " MAX(created_at) AS last FROM artworks"
    ).fetchone()
    conn.close()
    return dict(row)


def main():
    ap = console.parser(__doc__)
    ap.add_argument("-n", "--nombre", type=int, default=10,
                    help="nombre de fiches à montrer (d'ordinaire %(default)s)")
    ap.add_argument("--bilan", action="store_true",
                    help="combien de fiches, et depuis quand")
    args = ap.parse_args()

    if args.bilan:
        s = stats()
        print(f"Fiches : {s['n'] or 0}, dont imprimées : {s['printed'] or 0}")
        if s["first"]:
            print(f"Du {_when(s['first'])} au {_when(s['last'])}")
        return

    rows = recent(args.nombre)
    if not rows:
        print("Mémoire vide.")
        return
    for r in rows:
        mark = "imprimée" if r["printed"] else "non imprimée"
        print(f"{r['id']:4d}  {_when(r['created_at'])}, {mark}")
        print(f"      « {r['title']} »"
              + (f" ({r['concept']})" if r["concept"] else ""))


if __name__ == "__main__":
    console.run(main)
