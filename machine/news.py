#!/usr/bin/env python3
"""
Les nouvelles du dehors, lues dans les flux RSS des journaux.

Les journaux se choisissent sur la page, « Ses lectures » (`config.py`). Chacun est relu à son
rythme : ceux qui publient peu sont peu sollicités. Ce qui est lu est gardé dans la mémoire de
la machine et y reste sans réseau, jusqu'à ce que d'autres nouvelles prennent la place.
`facts.py` y choisit celles qui deviennent des faits, et laisse celles qu'un mot écarte.

Un journal en panne n'empêche pas de lire les autres. Sans réseau, on réessaie toutes les
dix minutes ; quand c'est le serveur qui refuse, on attend de plus en plus longtemps.

    python -m machine.news              # les nouvelles gardées, et l'état de chaque flux
"""
import html
import re
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
import zlib
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from email.utils import parsedate_to_datetime
from urllib.parse import urljoin

from machine import config, console, field_note, memory

RETRY, PATIENCE = 10, 360    # minutes avant un nouvel essai, au moins et au plus
READ, KEPT = 40, 100         # nouvelles lues dans un flux, et gardées par journal
LONGEST = 140                # signes d'un titre, comme pour un fait de `facts.json`
HEAVIEST = 5_000_000         # octets d'un flux


# --------------------------------------------------------------------------
# lire un flux
# --------------------------------------------------------------------------

def _fetch(url, etag=None, modified=None):
    """La réponse d'un journal : (contenu, etag, modified). Le contenu est None si rien n'a
    changé depuis la dernière fois, quand le serveur sait le dire."""
    headers = {"User-Agent": "machine-a-fiches/1.0", "Accept-Encoding": "gzip"}
    if etag:
        headers["If-None-Match"] = etag
    if modified:
        headers["If-Modified-Since"] = modified
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers),
                                    timeout=10) as response:
            body = response.read(HEAVIEST)
            if response.headers.get("Content-Encoding") == "gzip":
                try:
                    body = zlib.decompressobj(31).decompress(body, HEAVIEST)
                except zlib.error as exc:
                    raise ValueError("compression abîmée") from exc
            return body, response.headers.get("ETag"), response.headers.get("Last-Modified")
    except urllib.error.HTTPError as exc:
        if exc.code == 304:
            return None, etag, modified
        raise


def _plain(text):
    """Un texte sans balises, sur une ligne."""
    text = (text or "")[:10_000]
    for _ in range(2):               # certains échappent leurs textes deux fois
        text = html.unescape(re.sub(r"<[^>]+>", " ", text))
    return re.sub(r" (?=[.,])", "", re.sub(r"\s+", " ", text)).strip()


def _root(body):
    if b"<!ENTITY" in body:          # un flux n'en a pas besoin, un piège si
        raise ValueError("entités refusées")
    try:
        root = ET.fromstring(body)
    except ET.ParseError:
        # L'Équipe laisse des « & » nus dans ses adresses
        body = re.sub(rb"[\x00-\x08\x0b\x0c\x0e-\x1f]", b"", body)
        try:
            root = ET.fromstring(re.sub(rb"&(?!#?\w+;)", b"&amp;", body))
        except ET.ParseError as exc:
            raise ValueError("XML illisible") from exc
    if root.tag != "rss":
        raise ValueError("ce n'est pas un flux RSS")
    return root


def _parse(body):
    """Les nouvelles d'un flux qui tiendraient sur une fiche, dans son ordre."""
    now, drawable, items = datetime.now(), field_note._true(24).coverage, []
    for item in list(_root(body).iter("item"))[:READ]:
        title, summary = (_plain(item.findtext(tag)) for tag in ("title", "description"))
        url = (item.findtext("link") or "").strip()
        try:
            when = parsedate_to_datetime(item.findtext("pubDate") or "")
            when = when.astimezone().replace(tzinfo=None)
        except (TypeError, ValueError):
            when = None                    # certains ne datent pas leurs titres
        if (not title or len(title) > LONGEST or not re.match(r"https?://", url)
                or (when and when > now)
                or not {ord(c) for c in field_note.french(title)} <= drawable):
            continue
        items.append({
            "url": url, "title": title + ("" if title[-1] in ".!?…»" else "."),
            "summary": summary,
            "rubrics": "\n".join(_plain(rubric.text) for rubric in item.iter("category")),
            "published": when and when.isoformat(timespec="seconds")})
    return items


def _announced(body, url):
    """Les flux qu'une page web annonce à qui la lit."""
    links = [link for link in re.findall(rb"<link\b[^>]{0,2000}>", body[:1_000_000], re.I)
             if b"application/rss+xml" in link.lower()]
    found = (re.search(rb"""\shref\s*=\s*["']?([^"'\s>]+)""", link, re.I) for link in links)
    found = (urljoin(url, html.unescape(href[1].decode("utf-8", "replace"))) for href in found if href)
    return [link for link in dict.fromkeys(found) if config.address(link)][:5]


def peek(urls):
    """Lit des flux pour voir, sans rien garder. Pour chacun : ses nouvelles, le nombre de
    titres lus, ce qui cloche, et les flux annoncés quand c'est une page web."""
    def look(url):
        body, seen = b"", {"url": url, "items": [], "read": 0, "fault": "", "feeds": []}
        try:
            body = _fetch(url)[0]
            seen["read"] = len(list(_root(body).iter("item"))[:READ])
            seen["items"] = _parse(body)
            if not seen["read"]:
                seen["fault"] = "ce flux est vide"
        except ValueError:
            seen["fault"], seen["feeds"] = "ce n'est pas un flux RSS", _announced(body, url)
        except Exception as exc:
            seen["fault"] = console.why(exc)
        return seen

    with ThreadPoolExecutor(4) as pool:
        return list(pool.map(look, urls))


# --------------------------------------------------------------------------
# relire quand il le faut
# --------------------------------------------------------------------------

def _delay(exc, failures):
    """Minutes à attendre après une panne."""
    if console.why(exc) == "injoignable":
        return RETRY                       # le réseau reviendra, et les nouvelles avec
    delay = min(RETRY * 2 ** min(failures, 10), PATIENCE)
    asked = (getattr(exc, "headers", None) or {}).get("Retry-After") or ""
    return min(max(delay, int(asked) / 60), 1440) if asked.isdecimal() else delay


def refresh():
    """Relit les journaux dont c'est l'heure. Presque toujours, il n'y a rien à faire."""
    now = time.time()
    feeds = {url: paper for paper in config.papers() if paper["on"] for url in paper["feeds"]}
    due = memory.claim_feeds(list(feeds), now, now + RETRY * 60)
    if not due:
        return

    def ask(url):
        state = due[url]
        try:
            body, etag, modified = _fetch(url, state["etag"], state["modified"])
            return None if body is None else _parse(body), etag, modified
        except Exception as exc:           # la panne d'un journal ne regarde que lui
            return exc, state["etag"], state["modified"]

    lost = {}
    with ThreadPoolExecutor(4) as pool:
        for url, (found, etag, modified) in zip(due, pool.map(ask, due)):
            paper, failures = feeds[url], 0
            if isinstance(found, Exception):
                failures = due[url]["failures"] + 1
                wait = _delay(found, failures)
                if failures == 1:          # une fois suffit : le journal n'est jamais purgé
                    lost.setdefault(console.why(found), {})[paper["name"]] = True
            else:
                wait = paper["minutes"]
                if found:
                    memory.keep_news(paper["id"], found, KEPT)
            memory.settle_feed(url, now + wait * 60, failures, etag, modified)
    for why, names in lost.items():
        console.log(f"pas de nouvelles ({why}) : {', '.join(names)}")


def main():
    console.parser(__doc__).parse_args()
    refresh()
    kept, state = memory.news(), memory.feeds()
    for paper in config.papers():
        mine = [row for row in kept if row["paper"] == paper["id"]]
        print(f"\n{paper['name']} : {len(mine)} gardées" + ("" if paper["on"] else ", en pause"))
        for url in paper["feeds"]:
            if paper["on"] and url in state:
                failures = state[url]["failures"]
                print(f"  {url}, relu vers {datetime.fromtimestamp(state[url]['due']):%H h %M}"
                      + (f", en panne ({failures} de suite)" if failures else ""))
        for row in mine[:5]:
            print("-", row["title"])


if __name__ == "__main__":
    console.run(main)
