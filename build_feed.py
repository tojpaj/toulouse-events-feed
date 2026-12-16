#!/usr/bin/env python3
"""Build an RSS feed of Toulouse events (JEM, Clutch) and local-magazine articles
(Toulouse Secret, Le Bonbon). Standard library only.

If a source looks broken (nothing listed, sharp drop, many unparsable pages) its
last good events are kept, a warning item is added to the feed, and the exit code
is 1 so the scheduled run is reported as failed.
"""
import datetime as dt
import html
import json
import pathlib
import re
import sys
import time
import urllib.request
import xml.etree.ElementTree as ET
from email.utils import format_datetime, parsedate_to_datetime
from xml.sax.saxutils import escape
from zoneinfo import ZoneInfo

JEM = "https://jem.metropole.toulouse.fr"
CLUTCH = "https://clutchmag.fr"
ARTICLE_FEEDS = {
    "Toulouse Secret": "https://toulousesecret.com/feed/",
    "Le Bonbon": "https://rss.lebonbon.fr/feeds/toulouse",
}
KEEP_DAYS = 30  # how long articles stay after leaving the source feed
DAYS = 14      # Clutch look-ahead window
DELAY = 0.5    # seconds between requests
TZ = ZoneInfo("Europe/Paris")
STATE = pathlib.Path("data/events.json")
OUT = pathlib.Path("public")


def get(url):
    time.sleep(DELAY)
    req = urllib.request.Request(url, headers={"User-Agent": "toulouse-events-feed/1.0"})
    for attempt in (1, 2, 3):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.read().decode("utf-8", "replace")
        except Exception:
            if attempt == 3:
                raise
            time.sleep(5 * attempt)


def text(fragment):
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", fragment or "")).split())


def first(pattern, page):
    m = re.search(pattern, page, re.S)
    return m.group(1) if m else ""


def jem_ids():
    """Pages past the end repeat the last page, so stop when nothing new appears."""
    ids = {}
    for page in range(1, 200):
        url = f"{JEM}/evenements" + (f"/page/{page}" if page > 1 else "")
        new = [i for i in re.findall(r'href="/evenements/(\d+)', get(url)) if i not in ids]
        if not new:
            break
        ids.update(dict.fromkeys(new))
    return list(ids)


def jem_event(i):
    url = f"{JEM}/evenements/{i}"
    page = get(url)
    title = text(first(r'<h1 class="head">(.*?)</h1>', page)).strip(" |")
    when = text(first(r'fa-clock-o[^>]*></i>(.*?)</span>', page))
    tags = first(r'fa-tags[^>]*></i>(.*?)</p>', page)
    cats = [c for c in (text(x) for x in tags.split("<br>")) if c]
    return {"title": title, "when": when, "where": "", "categories": cats, "url": url, "start": ""}


def clutch_ids(today):
    ids = {}
    for offset in range(DAYS):
        day = (today + dt.timedelta(days=offset)).isoformat()
        page = get(f"{CLUTCH}/recherche?from={day}&to={day}")
        ids.update(dict.fromkeys(re.findall(r'/evenements/(\d+)', page)))
    return list(ids)


def clutch_event(i):
    url = f"{CLUTCH}/evenements/{i}"
    page = get(url)
    # Cut off the "other events at this venue" block so its data is not picked up.
    page = page.split('class="events-next"')[0]
    title = text(first(r'<h1 class="item__title[^"]*">(.*?)</h1>', page))
    start = first(r'<time datetime="([^"]+)"', page)
    when = text(first(r'<time datetime="[^"]+">(.*?)</time>', page))
    venue = first(r'class="item__where">(.*?)class="item__when"', page)
    where = text(re.sub(r"<!--.*?-->|<h2.*?</h2>", " ", venue, flags=re.S).rsplit("<", 1)[0])
    cats = [text(c) for c in re.findall(r'href="/recherche\?q=[^"]*">(.*?)</a>', first(r'class="item__what">(.*?)class="item__more"', page), re.S)]
    return {"title": title, "when": when, "where": where, "categories": cats, "url": url, "start": start}


def refresh(name, list_ids, fetch, old, now):
    """Return (events, problem). On a problem the old events are returned."""
    try:
        ids = list_ids()
    except Exception as e:
        return old, f"{name}: could not read the event list ({e})"
    if not ids:
        return old, f"{name}: no events listed, the page layout may have changed"
    if len(old) >= 20 and len(ids) < len(old) * 0.4:
        return old, f"{name}: only {len(ids)} events listed, previously {len(old)}"
    events, new, bad = {}, 0, 0
    for i in ids:
        if i in old:
            events[i] = old[i]
            continue
        new += 1
        try:
            event = fetch(i)
            if not event["title"] or not event["when"]:
                raise ValueError("missing title or date")
        except Exception as e:
            bad += 1
            print(f"{name} {i}: {e}", file=sys.stderr)
            continue
        event["first_seen"] = now
        events[i] = event
    print(f"{name}: {len(ids)} listed, {new} new, {bad} unreadable")
    if bad > max(3, new * 0.2):
        return {**old, **events}, f"{name}: {bad} of {new} new event pages could not be read"
    return events, ""


def articles(name, url, old, now):
    """Merge a publisher's own RSS feed. Return (articles, problem)."""
    try:
        items = ET.fromstring(get(url).strip()).findall("./channel/item")
        current = {}
        for x in items:
            title, link = text(x.findtext("title")), (x.findtext("link") or "").strip()
            cats = [c.text.strip() for c in x.findall("category") if c.text]
            if not title or not link.startswith("https://") or any("sponsor" in c.lower() for c in cats):
                continue
            published = min(parsedate_to_datetime(x.findtext("pubDate")), dt.datetime.fromisoformat(now))
            current[link] = {"title": title, "url": link, "when": "", "where": "", "start": "",
                             # Comma-separated values are SEO keyword lists, not categories.
                             "categories": [c for c in cats if "," not in c][:3],
                             "first_seen": old.get(link, {}).get("first_seen") or published.isoformat()}
    except Exception as e:
        return old, f"{name}: could not read its feed ({e})"
    if not current:
        return old, f"{name}: its feed has no usable articles"
    cutoff = dt.datetime.fromisoformat(now) - dt.timedelta(days=KEEP_DAYS)
    kept = {k: e for k, e in old.items() if dt.datetime.fromisoformat(e["first_seen"]) > cutoff}
    print(f"{name}: {len(current)} in feed")
    return {**kept, **current}, ""


def rss(state, problems, now):
    items = []
    for problem in problems:
        items.append(("FEED PROBLEM: " + problem, "https://github.com/tojpaj/toulouse-events-feed/actions",
                      f"problem-{now[:10]}-{problem.split(':')[0]}", now, problem, []))
    for source, events in state.items():
        for e in events.values():
            body = " | ".join(x for x in (e["when"], e["where"], ", ".join(e["categories"])) if x)
            items.append((f"[{source}] {e['title']}", e["url"], e["url"], e["first_seen"], body, e["categories"]))
    items.sort(key=lambda x: x[3], reverse=True)
    out = ['<?xml version="1.0" encoding="UTF-8"?>', '<rss version="2.0"><channel>',
           "<title>Toulouse events and news</title>",
           "<link>https://github.com/tojpaj/toulouse-events-feed</link>",
           "<description>Unofficial feed. Details and rights belong to the linked sites.</description>"]
    for title, link, guid, seen, body, cats in items:
        out.append("<item>"
                   f"<title>{escape(title)}</title><link>{escape(link)}</link>"
                   f'<guid isPermaLink="false">{escape(guid)}</guid>'
                   f"<pubDate>{format_datetime(dt.datetime.fromisoformat(seen))}</pubDate>"
                   f"<description>{escape(body)}</description>"
                   + "".join(f"<category>{escape(c)}</category>" for c in cats) + "</item>")
    out.append("</channel></rss>")
    xml = "\n".join(out)
    return re.sub("[\x00-\x08\x0b\x0c\x0e-\x1f]", "", xml)


def main():
    now = dt.datetime.now(TZ).isoformat(timespec="seconds")
    today = dt.date.fromisoformat(now[:10])
    state = json.loads(STATE.read_text()) if STATE.exists() else {}
    problems = []
    for name, list_ids, fetch in (("JEM", jem_ids, jem_event),
                                  ("Clutch", lambda: clutch_ids(today), clutch_event)):
        state[name], problem = refresh(name, list_ids, fetch, state.get(name, {}), now)
        if problem:
            problems.append(problem)
    for name, url in ARTICLE_FEEDS.items():
        state[name], problem = articles(name, url, state.get(name, {}), now)
        if problem:
            problems.append(problem)
    state["Clutch"] = {i: e for i, e in state["Clutch"].items()
                       if not e["start"] or e["start"][:10] >= today.isoformat()}
    STATE.parent.mkdir(exist_ok=True)
    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=1, sort_keys=True) + "\n")
    OUT.mkdir(exist_ok=True)
    (OUT / "events.xml").write_text(rss(state, problems, now))
    for problem in problems:
        print("::error::" + problem)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
