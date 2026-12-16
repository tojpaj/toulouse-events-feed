# Toulouse events feed

Unofficial daily RSS feed of events listed on [JEM](https://jem.metropole.toulouse.fr/evenements)
and [Clutch](https://clutchmag.fr/evenements), plus articles from the public feeds of
[Toulouse Secret](https://toulousesecret.com) and [Le Bonbon](https://www.lebonbon.fr/toulouse/). Only
titles, dates, venues, categories and links are republished; the content belongs to those sites.

Feed: https://tojpaj.github.io/toulouse-events-feed/events.xml

- `build_feed.py` builds `public/events.xml` (Python standard library only).
- `data/events.json` remembers events already read, so only new ones are fetched.
- If a site changes and parsing breaks, the last good events stay in the feed, a
  `FEED PROBLEM` item appears and the workflow run fails.
