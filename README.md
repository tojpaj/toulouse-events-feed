# Toulouse events feed

Unofficial daily RSS feed of events listed on [JEM](https://jem.metropole.toulouse.fr/evenements),
[Clutch](https://clutchmag.fr/evenements), the gig calendar of the zine
[Distorama](https://distorama.neocities.org), [Démosphère Toulouse](https://toulouse.demosphere.net),
dance nights from [Ouvibrer](https://ouvibrer.fr/soirees/salsa/toulouse) and vide-greniers from
[Brocabrac](https://brocabrac.fr/31/vide-grenier/), [Agenda Culturel](https://31.agendaculturel.fr/), [Marine à Toulouse](https://marineatoulouse.fr/event/),
[Maison Blanche](https://cafe-maison-blanche.com/programmation/), [Le Taquin](https://www.le-taquin.fr/concerts-a-venir/),
[Interference](https://www.interference-toulouse.fr/programmation/), [La Candela](https://www.lacandelatoulouse.com/evenements),
[Mama Shelter](https://fr.mamashelter.com/toulouse/agenda/), the tourist offices' events from
[DATAtourisme](https://www.data.gouv.fr/fr/datasets/datatourisme-la-plateforme-nationale-des-donnees-touristiques/)
(Licence Ouverte; each item names its producer), hikes from
[Les Mountagnols](https://www.lesmountagnols.com/agenda/), plus articles from the public feeds of
[Toulouse Secret](https://toulousesecret.com), [Le Bonbon](https://www.lebonbon.fr/toulouse/) and
[Toulouseblog](https://www.toulouseblog.fr/), with monthly programmes from
[Boudu Pont](https://www.boudupont.fr/)
[Cave Poésie](https://www.cave-poesie.com/), [2 Pieds 2 Roues](https://2p2r.org/) and
[Compostelle](https://www.compostelle.fr/). Only
titles, dates, venues, categories and links are republished; the content belongs to those sites.

Feed: https://tojpaj.github.io/toulouse-events-feed/events.xml

- `build_feed.py` builds `public/events.xml` (Python standard library only).
- `data/events.json` remembers events already read, so only new ones are fetched.
- If a site changes and parsing breaks, the last good events stay in the feed, a
  `FEED PROBLEM` item appears and the workflow run fails.

## Instagram (not activated)

`fetch_instagram.py` records new posts (account, date, link and caption) from `instagram_accounts.txt`
through Apify, capped at $1 a run. To activate: add the repository secret `APIFY_TOKEN`, run the
"Fetch Instagram posts" workflow once by hand, then uncomment its `schedule` lines.
