#!/usr/bin/env python3
"""Personal radar: fetch, filter, file, and backtrack.

Edit config.toml to grow the shop. Commands:

  python radar.py fetch      pull live sources into inbox/
  python radar.py week       start this week's log from the template
  python radar.py opml       regenerate feeds.opml from config.toml
  python radar.py doctor     check which feeds answer
  python radar.py venues     conferences worth a look this month
  python radar.py backtrack TERM
  python radar.py keep --field ... --claim ... --why ... --gap ... --lab ...
  python radar.py gui        open the desktop GUI
"""

from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import re
import sys
import time
import tomllib
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parent
CONFIG_PATH = ROOT / "config.toml"
VENUES_PATH = ROOT / "venues.toml"
BACKTRACK_PATH = ROOT / "backtrack.toml"
OPML_PATH = ROOT / "feeds.opml"
INBOX_DIR = ROOT / "inbox"
LOG_DIR = ROOT / "log"
KEEP_DIR = ROOT / "keep"
KEEP_INDEX = KEEP_DIR / "index.md"
TEMPLATE_WEEK = ROOT / "templates" / "week.md"
STATE_DIR = ROOT / ".radar"
SEEN_PATH = STATE_DIR / "seen.json"

ATOM_NS = "http://www.w3.org/2005/Atom"
RSS1_NS = "http://purl.org/rss/1.0/"
DC_NS = "http://purl.org/dc/elements/1.1/"
_TAG = re.compile(r"<[^>]+>")
_SLUG = re.compile(r"[^a-z0-9]+")


@dataclass
class Feed:
    name: str
    url: str
    home: str
    fetch: bool = True
    noisy: bool = False
    opml: bool = True
    kind: str = "rss"


@dataclass
class Track:
    id: str
    title: str
    why: str
    arxiv: list[str]
    keywords: list[str]
    feeds: list[Feed]


@dataclass
class Item:
    title: str
    url: str
    source: str
    track: str
    published: str
    summary: str
    score: int


def load_toml(path: Path) -> dict[str, Any]:
    if not path.exists():
        sys.exit(f"missing {path}")
    with path.open("rb") as fh:
        return tomllib.load(fh)


def load_config() -> dict[str, Any]:
    if sys.version_info < (3, 11):
        sys.exit("Python 3.11+ required (stdlib tomllib).")
    return load_toml(CONFIG_PATH)


def parse_tracks(cfg: dict[str, Any]) -> list[Track]:
    tracks: list[Track] = []
    for raw in cfg.get("tracks", []):
        feeds = [
            Feed(
                name=f["name"],
                url=f["url"],
                home=f.get("home", f["url"]),
                fetch=f.get("fetch", True),
                noisy=f.get("noisy", False),
                opml=f.get("opml", True),
                kind=f.get("kind", "rss"),
            )
            for f in raw.get("feeds", [])
        ]
        tracks.append(
            Track(
                id=raw["id"],
                title=raw["title"],
                why=raw.get("why", ""),
                arxiv=list(raw.get("arxiv", [])),
                keywords=[k.lower() for k in raw.get("keywords", [])],
                feeds=feeds,
            )
        )
    return tracks


def strip_html(text: str) -> str:
    text = html.unescape(text or "")
    text = _TAG.sub(" ", text)
    return re.sub(r"\s+", " ", text).strip()


def text_of(node: ET.Element | None) -> str:
    if node is None:
        return ""
    return strip_html("".join(node.itertext()))


def local_tag(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def find_child(el: ET.Element, name: str, ns: str | None = None) -> ET.Element | None:
    if ns:
        found = el.find(f"{{{ns}}}{name}")
        if found is not None:
            return found
    return el.find(name)


def parse_kev_json(payload: bytes, limit: int) -> list[dict[str, str]]:
    try:
        data = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return []
    vulns = list(data.get("vulnerabilities") or [])
    vulns.sort(key=lambda v: str(v.get("dateAdded") or ""), reverse=True)
    items: list[dict[str, str]] = []
    for vuln in vulns[:limit]:
        cve = str(vuln.get("cveID") or "")
        name = str(vuln.get("vulnerabilityName") or cve or "KEV item")
        url = f"https://nvd.nist.gov/vuln/detail/{cve}" if cve else ""
        items.append(
            {
                "title": f"{cve}: {name}".strip(": "),
                "url": url,
                "summary": str(vuln.get("shortDescription") or ""),
                "published": str(vuln.get("dateAdded") or ""),
            }
        )
    return items


def parse_feed_xml(payload: bytes) -> list[dict[str, str]]:
    try:
        root = ET.fromstring(payload)
    except ET.ParseError:
        return []
    items: list[dict[str, str]] = []
    if local_tag(root.tag) == "rss" or root.find("channel") is not None:
        channel = root.find("channel")
        parent = channel if channel is not None else root
        for item in parent.findall("item"):
            link = text_of(item.find("link"))
            guid = text_of(item.find("guid"))
            items.append(
                {
                    "title": text_of(item.find("title")) or "(untitled)",
                    "url": link or guid,
                    "summary": text_of(item.find("description")),
                    "published": text_of(item.find("pubDate")),
                }
            )
        return items
    if local_tag(root.tag) == "rdf":
        rdf_items = root.findall(f"{{{RSS1_NS}}}item") or root.findall("item")
        for item in rdf_items:
            title_el = find_child(item, "title", RSS1_NS)
            link_el = find_child(item, "link", RSS1_NS)
            desc_el = find_child(item, "description", RSS1_NS)
            date_el = find_child(item, "date", DC_NS)
            rdf_about = "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}about"
            link = text_of(link_el) or (item.get(rdf_about) or "")
            items.append(
                {
                    "title": text_of(title_el) or "(untitled)",
                    "url": link,
                    "summary": text_of(desc_el),
                    "published": text_of(date_el),
                }
            )
        return items
    # Atom (with or without namespace)
    entries = root.findall(f"{{{ATOM_NS}}}entry") or root.findall("entry")
    for entry in entries:
        title_el = entry.find(f"{{{ATOM_NS}}}title")
        if title_el is None:
            title_el = entry.find("title")
        summary_el = entry.find(f"{{{ATOM_NS}}}summary")
        if summary_el is None:
            summary_el = entry.find("summary")
        if summary_el is None:
            summary_el = entry.find(f"{{{ATOM_NS}}}content")
        if summary_el is None:
            summary_el = entry.find("content")
        published_el = entry.find(f"{{{ATOM_NS}}}published")
        if published_el is None:
            published_el = entry.find("published")
        if published_el is None:
            published_el = entry.find(f"{{{ATOM_NS}}}updated")
        if published_el is None:
            published_el = entry.find("updated")
        url = ""
        for link in list(entry.findall(f"{{{ATOM_NS}}}link")) + list(entry.findall("link")):
            rel = link.get("rel", "alternate")
            href = link.get("href", "")
            if href and rel in ("alternate", ""):
                url = href
                break
            if not url and href:
                url = href
        if not url:
            id_el = entry.find(f"{{{ATOM_NS}}}id")
            if id_el is None:
                id_el = entry.find("id")
            url = text_of(id_el)
        items.append(
            {
                "title": text_of(title_el) or "(untitled)",
                "url": url,
                "summary": text_of(summary_el),
                "published": text_of(published_el),
            }
        )
    return items


def http_get(url: str, user_agent: str, timeout: int) -> tuple[int, bytes, str]:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": user_agent,
            "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml, */*",
        },
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read(), ""
    except urllib.error.HTTPError as exc:
        body = b""
        try:
            body = exc.read()
        except Exception:
            pass
        return exc.code, body, str(exc)
    except urllib.error.URLError as exc:
        return 0, b"", str(exc.reason if getattr(exc, "reason", None) else exc)
    except Exception as exc:
        return 0, b"", str(exc)


def has_phrase(blob: str, phrase: str) -> bool:
    phrase = phrase.lower()
    if " " in phrase or "-" in phrase:
        return phrase in blob
    return re.search(rf"\b{re.escape(phrase)}\b", blob) is not None


def score_item(
    title: str,
    summary: str,
    track: Track,
    ignore: list[str],
    boost: list[str],
) -> int:
    blob = f"{title} {summary}".lower()
    for phrase in ignore:
        if has_phrase(blob, phrase):
            return -100
    score = 0
    for phrase in boost:
        if has_phrase(blob, phrase):
            score += 2
    for phrase in track.keywords:
        if has_phrase(blob, phrase):
            score += 3
    return score


def load_seen() -> set[str]:
    if not SEEN_PATH.exists():
        return set()
    try:
        data = json.loads(SEEN_PATH.read_text(encoding="utf-8"))
        return set(data)
    except json.JSONDecodeError:
        return set()


def save_seen(seen: set[str]) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    # Keep the file bounded.
    ordered = sorted(seen)
    if len(ordered) > 8000:
        ordered = ordered[-8000:]
    SEEN_PATH.write_text(json.dumps(ordered, indent=0) + "\n", encoding="utf-8")


def fetch_arxiv_cat(
    cat: str,
    max_results: int,
    user_agent: str,
    timeout: int,
) -> list[dict[str, str]]:
    query = (
        "https://export.arxiv.org/api/query?"
        f"search_query=cat:{cat}&start=0&max_results={max_results}"
        "&sortBy=submittedDate&sortOrder=descending"
    )
    status, body, err = http_get(query, user_agent, timeout)
    if status != 200:
        print(f"  arXiv {cat}: fail ({status} {err})", file=sys.stderr)
        return []
    items = parse_feed_xml(body)
    print(f"  arXiv {cat}: {len(items)} items", flush=True)
    return items


def cmd_fetch(args: argparse.Namespace) -> None:
    cfg = load_config()
    tracks = parse_tracks(cfg)
    fetch_cfg = cfg.get("fetch", {})
    filters = cfg.get("filters", {})
    ignore = list(filters.get("ignore", []))
    boost = list(filters.get("boost", []))
    user_agent = fetch_cfg.get("user_agent", "PersonalRadar/1.0")
    timeout = int(fetch_cfg.get("timeout_seconds", 25))
    arxiv_max = int(fetch_cfg.get("arxiv_max", 12))
    rss_max = int(fetch_cfg.get("rss_max", 8))
    pause = float(fetch_cfg.get("arxiv_pause_seconds", 3.1))
    boosted_cap = int(fetch_cfg.get("boosted_per_track", 8))
    rest_cap = int(fetch_cfg.get("unboosted_per_track", 3))
    if args.track:
        tracks = [t for t in tracks if t.id == args.track]
        if not tracks:
            sys.exit(f"unknown track {args.track!r}")

    seen = set() if args.all else load_seen()
    collected: list[Item] = []
    fetched_cats: dict[str, list[dict[str, str]]] = {}

    print("arXiv", flush=True)
    cats_needed: list[str] = []
    for track in tracks:
        for cat in track.arxiv:
            if cat not in cats_needed:
                cats_needed.append(cat)
    for i, cat in enumerate(cats_needed):
        if i:
            time.sleep(pause)
        fetched_cats[cat] = fetch_arxiv_cat(cat, arxiv_max, user_agent, timeout)

    for track in tracks:
        for cat in track.arxiv:
            for raw in fetched_cats.get(cat, []):
                collected.append(
                    item_from_raw(
                        raw,
                        source=f"arXiv {cat}",
                        track=track,
                        ignore=ignore,
                        boost=boost,
                    )
                )

    print("RSS", flush=True)
    seen_feed_urls: set[str] = set()
    for track in tracks:
        for feed in track.feeds:
            if not feed.fetch:
                continue
            if feed.url in seen_feed_urls:
                continue
            seen_feed_urls.add(feed.url)
            status, body, err = http_get(feed.url, user_agent, timeout)
            if status != 200:
                print(f"  {feed.name}: fail ({status} {err})", file=sys.stderr, flush=True)
                continue
            if feed.kind == "kev-json":
                raw_items = parse_kev_json(body, rss_max)
            else:
                raw_items = parse_feed_xml(body)[:rss_max]
            print(f"  {feed.name}: {len(raw_items)} items", flush=True)
            for raw in raw_items:
                collected.append(
                    item_from_raw(
                        raw,
                        source=feed.name,
                        track=track,
                        ignore=ignore,
                        boost=boost,
                    )
                )

    # Dedupe by URL, keep highest score.
    by_url: dict[str, Item] = {}
    for item in collected:
        if not item.url:
            continue
        prev = by_url.get(item.url)
        if prev is None or item.score > prev.score:
            by_url[item.url] = item
    items = [it for it in by_url.values() if it.score >= 0]
    if not args.all:
        items = [it for it in items if it.url not in seen]
    track_order = {t.id: i for i, t in enumerate(tracks)}
    items = cap_by_track(items, tracks, boosted_cap, rest_cap)
    items.sort(key=lambda it: (track_order.get(it.track, 99), -it.score, it.title.lower()))

    INBOX_DIR.mkdir(parents=True, exist_ok=True)
    today = dt.date.today().isoformat()
    path = INBOX_DIR / f"{today}.md"
    if path.exists() and not args.all:
        path = INBOX_DIR / f"{today}-{dt.datetime.now().strftime('%H%M')}.md"

    ranked = [it for it in items if it.score > 0]
    rest = [it for it in items if it.score == 0]
    lines = [
        f"# Inbox {today}",
        "",
        "Tag: ignore / watch / deep. Deep goes in this week's log.",
        "",
        f"Fetched {len(items)} new items "
        f"({len(ranked)} boosted, {len(rest)} unboosted).",
        "",
        "## Boosted",
        "",
    ]
    if not ranked:
        lines.append("_Nothing matched boost keywords. Unboosted list is still the field._")
        lines.append("")
    else:
        lines.extend(render_items(ranked))
    lines.extend(["## Unboosted", ""])
    if not rest:
        lines.append("_Empty._")
        lines.append("")
    else:
        lines.extend(render_items(rest))
    path.write_text("\n".join(lines), encoding="utf-8")
    json_path = path.with_suffix(".json")
    payload = {
        "date": today,
        "items": [asdict(it) for it in items],
    }
    json_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    for it in items:
        seen.add(it.url)
    save_seen(seen)
    print(f"wrote {path}", flush=True)


def cap_by_track(
    items: list[Item],
    tracks: list[Track],
    boosted_cap: int,
    rest_cap: int,
) -> list[Item]:
    buckets: dict[str, list[Item]] = {}
    for item in items:
        buckets.setdefault(item.track, []).append(item)
    out: list[Item] = []
    for track in tracks:
        bucket = sorted(buckets.get(track.id, []), key=lambda it: -it.score)
        boosted = [it for it in bucket if it.score > 0][:boosted_cap]
        rest = [it for it in bucket if it.score == 0][:rest_cap]
        out.extend(boosted)
        out.extend(rest)
    return out


def item_from_raw(
    raw: dict[str, str],
    *,
    source: str,
    track: Track,
    ignore: list[str],
    boost: list[str],
) -> Item:
    title = raw.get("title") or "(untitled)"
    summary = (raw.get("summary") or "")[:800]
    return Item(
        title=title,
        url=raw.get("url") or "",
        source=source,
        track=track.id,
        published=raw.get("published") or "",
        summary=summary,
        score=score_item(title, summary, track, ignore, boost),
    )


def render_items(items: list[Item]) -> list[str]:
    lines: list[str] = []
    current = ""
    for it in items:
        if it.track != current:
            current = it.track
            lines.append(f"### {current}")
            lines.append("")
        summary = it.summary[:280] + ("…" if len(it.summary) > 280 else "")
        pub = f" — {it.published}" if it.published else ""
        lines.append(f"- **{it.title}**  ")
        lines.append(f"  score {it.score} · {it.source}{pub}  ")
        lines.append(f"  {it.url}")
        if summary:
            lines.append(f"  {summary}")
        lines.append("")
    return lines


def cmd_opml(_args: argparse.Namespace) -> None:
    cfg = load_config()
    tracks = parse_tracks(cfg)
    outlines: list[str] = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<opml version="2.0">',
        "  <head>",
        "    <title>Personal radar</title>",
        f"    <dateCreated>{dt.datetime.now(dt.timezone.utc).strftime('%a, %d %b %Y %H:%M:%S +0000')}</dateCreated>",
        "  </head>",
        "  <body>",
    ]
    seen_urls: set[str] = set()
    for track in tracks:
        outlines.append(f'    <outline text="{escape(track.title)}">')
        for cat in track.arxiv:
            rss = f"https://rss.arxiv.org/rss/{cat}"
            html_url = f"https://arxiv.org/list/{cat}/recent"
            outlines.append(
                "      "
                f'<outline type="rss" text="{escape("arXiv " + cat)}" '
                f'xmlUrl="{escape(rss)}" htmlUrl="{escape(html_url)}"/>'
            )
        for feed in track.feeds:
            if not feed.opml:
                continue
            if feed.url in seen_urls:
                continue
            seen_urls.add(feed.url)
            outlines.append(
                "      "
                f'<outline type="rss" text="{escape(feed.name)}" '
                f'xmlUrl="{escape(feed.url)}" htmlUrl="{escape(feed.home)}"/>'
            )
        outlines.append("    </outline>")
    outlines.extend(["  </body>", "</opml>", ""])
    OPML_PATH.write_text("\n".join(outlines), encoding="utf-8")
    print(f"wrote {OPML_PATH}")


def cmd_doctor(_args: argparse.Namespace) -> None:
    cfg = load_config()
    tracks = parse_tracks(cfg)
    fetch_cfg = cfg.get("fetch", {})
    user_agent = fetch_cfg.get("user_agent", "PersonalRadar/1.0")
    timeout = int(fetch_cfg.get("timeout_seconds", 25))
    print("Checking feeds (GET)…")
    seen: set[str] = set()
    ok = fail = 0
    for track in tracks:
        for cat in track.arxiv:
            url = f"https://rss.arxiv.org/rss/{cat}"
            if url in seen:
                continue
            seen.add(url)
            status, body, err = http_get(url, user_agent, timeout)
            items = parse_feed_xml(body) if status == 200 else []
            mark = "ok" if status == 200 else "FAIL"
            if status == 200:
                ok += 1
            else:
                fail += 1
            note = f"{len(items)} items" if status == 200 else err
            if status == 200 and not items:
                note += " (empty is normal on weekends for arXiv RSS)"
            print(f"  [{mark}] arXiv {cat}: {status} {note}")
        for feed in track.feeds:
            if feed.url in seen:
                continue
            seen.add(feed.url)
            status, body, err = http_get(feed.url, user_agent, timeout)
            if status == 200 and feed.kind == "kev-json":
                items = parse_kev_json(body, 8)
            elif status == 200:
                items = parse_feed_xml(body)
            else:
                items = []
            mark = "ok" if status == 200 else "FAIL"
            if status == 200:
                ok += 1
            else:
                fail += 1
            note = f"{len(items)} items" if status == 200 else err
            extra = []
            if not feed.fetch:
                extra.append("opml-only")
            if status == 200 and not items and feed.kind == "rss":
                extra.append("unparsed or empty")
            if extra:
                note += f" ({', '.join(extra)})"
            print(f"  [{mark}] {feed.name}: {status} {note}")
    print(f"{ok} ok, {fail} failed")


def cmd_week(_args: argparse.Namespace) -> None:
    today = dt.date.today()
    iso = today.isocalendar()
    week_id = f"{iso.year}-W{iso.week:02d}"
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    path = LOG_DIR / f"{week_id}.md"
    if path.exists():
        print(path)
        return
    start = today - dt.timedelta(days=today.weekday())
    end = start + dt.timedelta(days=6)
    template = TEMPLATE_WEEK.read_text(encoding="utf-8")
    text = (
        template.replace("{{week}}", week_id)
        .replace("{{start}}", start.isoformat())
        .replace("{{end}}", end.isoformat())
    )
    path.write_text(text, encoding="utf-8")
    print(path)


def cmd_venues(_args: argparse.Namespace) -> None:
    data = load_toml(VENUES_PATH)
    month = dt.date.today().month
    print(f"Month {month} (plus rolling venues):")
    for v in data.get("venue", []):
        m = int(v.get("month", 0))
        if m not in (0, month):
            continue
        when = "rolling" if m == 0 else f"month {m}"
        print(f"- {v['name']} [{v['field']}] ({when})")
        print(f"  {v['home']}")
        print(f"  {v.get('why', '')}")


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", s.lower())


def cmd_backtrack(args: argparse.Namespace) -> None:
    data = load_toml(BACKTRACK_PATH)
    needle = _norm(args.term)
    hits = []
    for node in data.get("node", []):
        names = [node["term"], *node.get("aliases", [])]
        if any(needle in _norm(n) or _norm(n) in needle for n in names):
            hits.append(node)
    if not hits:
        print(f"no node for {args.term!r}. Add one in backtrack.toml.")
        return
    for node in hits:
        print(f"{node['term']}  ({node.get('field', '')})")
        print(f"  start: {node.get('start', '')}")
        unlocks = node.get("unlocks", [])
        if unlocks:
            print(f"  unlocks: {', '.join(unlocks)}")
        aliases = node.get("aliases", [])
        if aliases:
            print(f"  aliases: {', '.join(aliases)}")
        print()


def slug(text: str) -> str:
    s = _SLUG.sub("-", text.lower()).strip("-")
    return s[:60] or "item"


def cmd_keep(args: argparse.Namespace) -> None:
    KEEP_DIR.mkdir(parents=True, exist_ok=True)
    today = dt.date.today().isoformat()
    card = KEEP_DIR / f"{today}-{slug(args.claim)}.md"
    body = "\n".join(
        [
            f"# {args.claim}",
            "",
            f"- **date:** {today}",
            f"- **field:** {args.field}",
            f"- **claim:** {args.claim}",
            f"- **why (chip/firmware/cloud/control):** {args.why}",
            f"- **gap:** {args.gap}",
            f"- **lab:** {args.lab}",
            "",
        ]
    )
    card.write_text(body, encoding="utf-8")
    if not KEEP_INDEX.exists():
        KEEP_INDEX.write_text(
            "# Keep index\n\n| Date | Field | Claim | Gap | Lab | Card |\n| --- | --- | --- | --- | --- | --- |\n",
            encoding="utf-8",
        )
    rel = card.name
    row = (
        f"| {today} | {args.field} | {args.claim} | {args.gap} | {args.lab} | [{rel}]({rel}) |\n"
    )
    KEEP_INDEX.write_text(KEEP_INDEX.read_text(encoding="utf-8") + row, encoding="utf-8")
    print(card)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Personal radar")
    sub = p.add_subparsers(dest="cmd", required=True)

    fetch = sub.add_parser("fetch", help="pull live sources into inbox/")
    fetch.add_argument("--track", help="only this track id from config.toml")
    fetch.add_argument("--all", action="store_true", help="ignore seen-url cache")
    fetch.set_defaults(func=cmd_fetch)

    opml = sub.add_parser("opml", help="regenerate feeds.opml from config.toml")
    opml.set_defaults(func=cmd_opml)

    doctor = sub.add_parser("doctor", help="check which feeds answer")
    doctor.set_defaults(func=cmd_doctor)

    week = sub.add_parser("week", help="create this week's log")
    week.set_defaults(func=cmd_week)

    venues = sub.add_parser("venues", help="conferences this month")
    venues.set_defaults(func=cmd_venues)

    bt = sub.add_parser("backtrack", help="look up a missing object")
    bt.add_argument("term")
    bt.set_defaults(func=cmd_backtrack)

    keep = sub.add_parser("keep", help="file a surviving item")
    keep.add_argument("--field", required=True)
    keep.add_argument("--claim", required=True)
    keep.add_argument("--why", required=True)
    keep.add_argument("--gap", default="")
    keep.add_argument("--lab", default="")
    keep.set_defaults(func=cmd_keep)

    gui = sub.add_parser("gui", help="open the desktop GUI")
    gui.set_defaults(func=lambda _args: _run_gui())

    return p


def _run_gui() -> None:
    from gui import run_gui

    run_gui()


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
