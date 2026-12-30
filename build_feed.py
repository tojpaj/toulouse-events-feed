#!/usr/bin/env python3
"""Build an RSS feed of Toulouse events (JEM, Clutch, Distorama, Démosphère,
Ouvibrer dance nights, Brocabrac vide-greniers, Agenda Culturel, Marine à Toulouse, Maison
Blanche, Le Taquin, Interference, La Candela, Mama Shelter, DATAtourisme, Les Mountagnols hikes) and local-magazine
articles (Toulouse Secret, Le Bonbon, Toulouseblog). Standard library only.

If a source looks broken (nothing listed, sharp drop, many unparsable pages) its
last good events are kept, a warning item is added to the feed, and the exit code
is 1 so the scheduled run is reported as failed.
"""
import csv
import datetime as dt
import html
import io
import json
import pathlib
import re
import sys
import time
import urllib.parse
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
    "Toulouseblog": "https://www.toulouseblog.fr/feed/",
    "Boudu Pont": "https://www.boudupont.fr/feed/",
    "Cave Poésie": "https://www.cave-poesie.com/feed/",
    "2 Pieds 2 Roues (vélo)": "https://2p2r.org/spip.php?page=backend&lang=fr",
    "Compostelle": "https://www.compostelle.fr/spip.php?page=backend",
}
DISTORAMA = "https://distorama.neocities.org/"
DEMOSPHERE = "https://toulouse.demosphere.net/events.ics"
OUVIBRER = "https://ouvibrer.fr/soirees/salsa/toulouse"
BROCABRAC = "https://brocabrac.fr/31/vide-grenier/"
CULTUREL = "https://31.agendaculturel.fr/"
MARINE = "https://marineatoulouse.fr/events/?ical=1"
MAISON_BLANCHE = "https://cafe-maison-blanche.com/programmation/"
TAQUIN = "https://www.le-taquin.fr/concerts-a-venir/"
INTERFERENCE = "https://www.interference-toulouse.fr"
CANDELA = "https://www.lacandelatoulouse.com"
MAMA = "https://fr.mamashelter.com/toulouse/agenda/"
# National events file fed by the tourist offices (Licence Ouverte), updated daily, about 115 MB.
DATATOURISME = "https://www.data.gouv.fr/api/1/datasets/r/2c6023f2-ffce-4c1a-9728-bdc020e463b5"
MARKET_DEPARTMENTS = ("09", "32", "46", "81", "82", "87")  # searched for special markets only
SPECIAL_MARKET = re.compile(r"march[ée].*(truffe|porcelaine)|truffe.*march|vaisselle|d[ée]ballage", re.I)
MOUNTAGNOLS = "https://www.lesmountagnols.com/agenda/"
MONTHS = ("janv", "févr", "mars", "avr", "mai", "juin", "juil", "août", "sept", "oct", "nov", "déc")
AHEAD = 30     # look-ahead window for the calendar sources below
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


def local(stamp):
    """ISO date or datetime (UTC or offset) to Toulouse time: (date, "HH:MM" or "")."""
    if len(stamp) <= 10:
        return dt.date.fromisoformat(stamp), ""
    moment = dt.datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    moment = moment.astimezone(TZ) if moment.tzinfo else moment
    return moment.date(), moment.strftime("%H:%M")


def entry(uid, title, stamp, where, url, category):
    day, time_ = local(stamp)
    return {"id": uid, "title": text(title), "start": day.isoformat(),
            "when": day.strftime("%d/%m/%Y") + (f" {time_}" if time_ else ""),
            "where": text(where), "categories": [category], "url": url, "guid": uid}


def linked_data(url):
    """Every schema.org object with a name and startDate in a page's JSON-LD."""
    found = []

    def walk(node):
        if isinstance(node, dict):
            if "startDate" in node and "name" in node:
                found.append(node)
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    for block in re.findall(r'<script[^>]*application/ld\+json[^>]*>(.*?)</script>', get(url), re.S):
        try:
            walk(json.loads(block))
        except ValueError:
            pass
    return found


def place(node):
    where = node.get("location")
    if not isinstance(where, dict):
        return ""
    address = where.get("address")
    town = address.get("addressLocality", "") if isinstance(address, dict) else ""
    name = where.get("name", "")
    return name if name == town else ", ".join(x for x in (name, town) if x)


def distorama_events():
    out = []
    for day in json.loads(get(DISTORAMA + "events.json")):
        for e in day["events"]:
            hour = re.search(r"\b(\d{1,2})h(\d{2})?", e.get("details", ""))
            stamp = day["date"]
            if hour and int(hour.group(1)) < 24:
                stamp += f"T{int(hour.group(1)):02d}:{hour.group(2) or '00'}"
            uid = f"distorama:{day['date']}:{e['desc']}"
            out.append(entry(uid, e["desc"], stamp, e.get("details", ""), DISTORAMA, "Concerts indé"))
    return out


def calendar_events(address, category):
    feed = re.sub(r"\r?\n[ \t]", "", get(address))  # unfold wrapped iCalendar lines
    out = []
    for block in feed.split("BEGIN:VEVENT")[1:]:
        fields = {}
        for line in block.split("END:VEVENT")[0].splitlines():
            key, _, value = line.partition(":")
            value = value.replace("\\n", " ").replace("\\,", ",").replace("\\;", ";")
            fields[key.split(";")[0]] = value
        stamp = fields.get("DTSTART", "")
        if not stamp or "SUMMARY" not in fields:
            continue
        utc = stamp.endswith("Z")
        stamp = dt.datetime.strptime(stamp.rstrip("Z")[:15], "%Y%m%dT%H%M%S" if "T" in stamp else "%Y%m%d")
        stamp = stamp.replace(tzinfo=dt.timezone.utc if utc else TZ).isoformat()
        out.append(entry(fields["UID"], fields["SUMMARY"], stamp, fields.get("LOCATION", ""),
                         fields.get("URL", fields["UID"]), category))
    return out


def demosphere_events():
    return calendar_events(DEMOSPHERE, "Agenda militant")


def marine_events():
    return calendar_events(MARINE, "Sorties")


def maison_blanche_date(page_text, today):
    """"Mardi 5 janv. · 21h" has no year: take the next such date."""
    m = re.search(r"(?:Lundi|Mardi|Mercredi|Jeudi|Vendredi|Samedi|Dimanche) (\d{1,2}) ([a-zûé]+)\.? · (\d{1,2})h(\d{2})?",
                  page_text)
    if not m:
        return None
    month = next(i for i, name in enumerate(MONTHS, 1) if m.group(2).startswith(name))
    day = dt.date(today.year, month, int(m.group(1)))
    if day < today - dt.timedelta(days=60):
        day = day.replace(year=today.year + 1)
    return f"{day.isoformat()}T{int(m.group(3)):02d}:{m.group(4) or '00'}"


def maison_blanche_events():
    links = dict.fromkeys(re.findall(r'href="(https://cafe-maison-blanche\.com/evenement/[^"]+)"', get(MAISON_BLANCHE)))
    today, out = dt.datetime.now(TZ).date(), []
    for url in links:
        page = get(url)
        title = text(first(r"<h1[^>]*>(.*?)</h1>", page))
        stamp = maison_blanche_date(text(page), today)
        if title and stamp:  # "programme to come" placeholders have no date
            out.append(entry(url, title, stamp, "Maison Blanche, Arnaud Bernard", url, "Café associatif"))
    return out


def taquin_events():
    """The concerts page carries its events as JSON objects inside a script."""
    page, decoder, out = get(TAQUIN), json.JSONDecoder(), []
    for match in re.finditer(r'\{"', page):
        try:
            node, _ = decoder.raw_decode(page, match.start())
        except ValueError:
            continue
        if isinstance(node, dict) and {"title", "start", "permalink"} <= node.keys():
            out.append(entry(node["permalink"], node["title"], node["start"][:16],  # local time, mislabelled +00:00
                             "Le Taquin", node["permalink"], "Jazz"))
    return out


def interference_events():
    links = dict.fromkeys(re.findall(r'href="(/event/[^"]+)"', get(INTERFERENCE + "/programmation/")))
    out = []
    for path in links:
        page = get(INTERFERENCE + path)
        title = html.unescape(first(r'<meta property="og:title" content="([^"]+)"', page)).rsplit(", ", 1)[0]
        stamp = first(r"(20\d\d-\d\d-\d\dT\d\d:\d\d)", page)
        if title and stamp:
            out.append(entry(INTERFERENCE + path, title, stamp, "Interference", INTERFERENCE + path, "Club"))
    return out


def ouvibrer_events():
    out = []
    for n in linked_data(OUVIBRER):
        title = n["name"]
        lesson = re.match(r"\s*(nouveaux?\s+)?(cours|stage)", title, re.I)
        if lesson and not re.search(r"soir[ée]e|pratica", title, re.I):
            continue
        out.append(entry(n["url"], title, n["startDate"], place(n), n["url"], "Danse"))
    return out


def brocabrac_events():
    # A recurring market keeps one url; its @id carries the date.
    return [entry(n.get("@id") or n["url"], n["name"], n["startDate"], place(n), n["url"], "Vide-grenier")
            for n in linked_data(BROCABRAC)]


def culturel_events():
    return [entry(n["url"], n["name"], n["startDate"], place(n), n["url"], "Culture")
            for n in linked_data(CULTUREL) if n.get("url")]


def candela_events():
    """A Wix site: the events sit as JSON objects inside the page."""
    page, decoder, out = get(CANDELA + "/evenements"), json.JSONDecoder(), {}
    for match in re.finditer(r'\{"id":', page):
        try:
            node, _ = decoder.raw_decode(page, match.start())
        except ValueError:
            continue
        start = ((node.get("scheduling") or {}).get("config") or {}).get("startDate")
        if start and node.get("title") and node.get("slug"):
            url = f"{CANDELA}/event-details/{node['slug']}"
            out[url] = entry(url, node["title"], start, "La Candela, Saint-Cyprien", url, "Café culturel")
    return list(out.values())


def mama_events():
    out = []
    for block in get(MAMA).split('class="o-events__item"')[1:]:
        uid = first(r'id="event(\d+)"', block)
        title = first(r'class="m-event__title[^"]*">(.*?)</h3>', block)
        stamp = first(r'<time datetime="([^"T]+T\d\d:\d\d)', block)  # local time, mislabelled +00:00
        if uid and title and stamp:
            url = f"{MAMA}#event={uid}"
            out.append(entry(url, title, stamp, "Mama Shelter", url, "Rooftop"))
    return out


def datatourisme_events():
    """Haute-Garonne events (not film screenings) and special markets nearby."""
    today = dt.datetime.now(TZ).date()
    first_day, last = today.isoformat(), (today + dt.timedelta(days=AHEAD)).isoformat()
    csv.field_size_limit(10 ** 8)
    req = urllib.request.Request(DATATOURISME, headers={"User-Agent": "toulouse-events-feed/1.0"})
    out = []
    with urllib.request.urlopen(req, timeout=120) as response:
        for row in csv.DictReader(io.TextIOWrapper(response, encoding="utf-8-sig", newline="")):
            title, town = row["Nom_du_POI"], row["Code_postal_et_commune"]
            market = town[:2] in MARKET_DEPARTMENTS and SPECIAL_MARKET.search(title)
            if not market and (town[:2] != "31" or "ScreeningEvent" in row["Categories_de_POI"]):
                continue
            periods = sorted(p.split("<->") for p in row["Periodes_regroupees"].split("|") if "<->" in p)
            current = [(a, b) for a, b in periods if b >= first_day and a <= last]
            if not current:
                continue
            begin, end = current[0]
            # Long exhibitions already under way would fill the feed; markets are weekly, keep them.
            if not market and begin < first_day and (dt.date.fromisoformat(end) - dt.date.fromisoformat(begin)).days > 7:
                continue
            link = re.search(r"https?://[^|#<>\s]+", row["Contacts_du_POI"])
            url = link.group(0) if link else row["URI_ID_du_POI"]
            uid = f"{row['URI_ID_du_POI']}:{begin}"
            event = entry(uid, title, begin, town.split("#")[-1], url, "Marché" if market else "Office de tourisme")
            if end > begin:
                event["when"] += f" au {dt.date.fromisoformat(end):%d/%m/%Y}"
            event["start"] = max(begin, first_day)
            event["categories"].append(row["Createur_de_la_donnee"].title())  # the licence asks for credit
            out.append(event)
    return out


def mountagnols_events():
    """The hiking club publishes one calendar file per outing."""
    links = dict.fromkeys(re.findall(r'href="([^"]*do/icalendar/[^"]+)"', get(MOUNTAGNOLS)))
    out = []
    for path in links:
        url = urllib.parse.urljoin(MOUNTAGNOLS, path)
        fields = dict(re.findall(r"^(DTSTART|SUMMARY)[^:\r\n]*:([^\r\n]*)", get(url), re.M))
        stamp = fields.get("DTSTART", "")
        if len(stamp) < 8 or not fields.get("SUMMARY"):
            continue
        day = f"{stamp[:4]}-{stamp[4:6]}-{stamp[6:8]}"
        # Titles read "Start ¹Peak ²Peak|road|leaders"; keep the route only.
        title = fields["SUMMARY"].split("|")[0]
        out.append(entry(url, title, day, "Les Mountagnols", MOUNTAGNOLS, "Randonnée"))
    return out


def title_key(event):
    return re.sub(r"\W", "", event["title"].lower())


def listing(name, fetch, old, today, now, once_per_title=False):
    """Read a whole calendar at once. Return (upcoming events, problem)."""
    last = (today + dt.timedelta(days=AHEAD)).isoformat()
    first_day = today.isoformat()
    upcoming_old = {k: e for k, e in old.items() if e["start"] >= first_day}
    try:
        found = fetch()
    except Exception as e:
        return upcoming_old, f"{name}: could not read the calendar ({e})"
    if not found:
        return upcoming_old, f"{name}: no events found, the page layout may have changed"
    events, titles = {}, set()
    for e in sorted(found, key=lambda e: e["start"]):
        if not first_day <= e["start"] <= last or not e["title"]:
            continue
        if once_per_title:  # weekly drop-ins would otherwise repeat for the whole window
            if e["title"] in titles:
                continue
            titles.add(e["title"])
        uid = e.pop("id")
        e["first_seen"] = old.get(uid, {}).get("first_seen") or now
        events[uid] = e
    print(f"{name}: {len(events)} in the next {AHEAD} days")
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
            stamp = x.findtext("pubDate")  # SPIP feeds give a Dublin Core date instead
            published = (parsedate_to_datetime(stamp) if stamp else dt.datetime.fromisoformat(
                x.findtext("{http://purl.org/dc/elements/1.1/}date").replace("Z", "+00:00")))
            published = min(published, dt.datetime.fromisoformat(now))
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
            items.append((f"[{source}] {e['title']}", e["url"], e.get("guid", e["url"]),
                          e["first_seen"], body, e["categories"]))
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
    for name, fetch, once in (("Distorama", distorama_events, False),
                              ("Démosphère", demosphere_events, True),
                              ("Ouvibrer", ouvibrer_events, False),
                              ("Brocabrac", brocabrac_events, False),
                              ("Agenda Culturel", culturel_events, False),
                              ("Marine à Toulouse", marine_events, True),
                              ("Maison Blanche", maison_blanche_events, False),
                              ("Le Taquin", taquin_events, False),
                              ("Interference", interference_events, False),
                              ("La Candela", candela_events, False),
                              ("Mama Shelter", mama_events, False),
                              ("DATAtourisme", datatourisme_events, False),
                              ("Mountagnols", mountagnols_events, True)):
        state[name], problem = listing(name, fetch, state.get(name, {}), today, now, once)
        if problem:
            problems.append(problem)
    for name, url in ARTICLE_FEEDS.items():
        state[name], problem = articles(name, url, state.get(name, {}), now)
        if problem:
            problems.append(problem)
    # These two overlap the other calendars: drop titles already listed elsewhere.
    for broad in ("Agenda Culturel", "DATAtourisme"):
        seen = {title_key(e) for source, events in state.items() if source != broad
                for e in events.values()}
        state[broad] = {k: e for k, e in state.get(broad, {}).items() if title_key(e) not in seen}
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
