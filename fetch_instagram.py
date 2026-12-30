#!/usr/bin/env python3
"""Record new posts from the accounts in instagram_accounts.txt, using Apify.

Keeps the account, date, link and caption (the first line becomes the title). No images.
Needs APIFY_TOKEN, or a logged-in `apify` CLI. Costs money on every run. Standard library only.

  python3 fetch_instagram.py --dry-run          show the request, spend nothing
  python3 fetch_instagram.py --accounts a,b     only these accounts
"""
import argparse
import datetime as dt
import json
import os
import pathlib
import subprocess
import sys
import time
import urllib.request

ACTOR = "apify~instagram-scraper"
ACCOUNTS = pathlib.Path("instagram_accounts.txt")
MAX_USD = 1.00     # hard cap per run, enforced by Apify
PER_ACCOUNT = 5    # posts
DAYS = 7           # how far back one run looks
KEEP_DAYS = 30     # how long a post stays in the feed
TITLE = 90         # characters of the caption's first line used as the title
TEXT = 2200        # Instagram's own caption limit


def api(path, body=None):
    token = os.environ.get("APIFY_TOKEN")
    if token:
        req = urllib.request.Request(
            "https://api.apify.com/v2/" + path,
            data=json.dumps(body).encode() if body else None,
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=90) as r:
            return json.load(r)
    command = ["apify", "api", "POST" if body else "GET", path]
    if body:
        command += ["-d", json.dumps(body)]
    done = subprocess.run(command, capture_output=True, text=True, timeout=90, check=True)
    return json.loads(done.stdout)


def scrape(request):
    run = api(f"acts/{ACTOR}/runs?maxTotalChargeUsd={MAX_USD}&timeout=600&waitForFinish=60", request)["data"]
    deadline = time.time() + 660
    while run["status"] in ("READY", "RUNNING") and time.time() < deadline:
        run = api(f"actor-runs/{run['id']}?waitForFinish=60")["data"]
    items = api(f"datasets/{run['defaultDatasetId']}/items")
    return run["status"], items


def headline(caption):
    """The caption's first line that says something, shortened."""
    for line in caption.splitlines():
        line = " ".join(line.split())
        if any(c.isalnum() for c in line):
            return line if len(line) <= TITLE else line[:TITLE].rsplit(" ", 1)[0] + "…"
    return ""


def merge(old, items, now):
    """Return (posts to keep, number of new ones). Posts older than KEEP_DAYS are dropped."""
    posts, new = dict(old), 0
    oldest = now - dt.timedelta(days=DAYS)
    for item in items:
        url, user, stamp = item.get("url"), item.get("ownerUsername"), item.get("timestamp")
        if not url or not user or not stamp or not url.startswith("https://www.instagram.com/"):
            continue
        posted = dt.datetime.fromisoformat(stamp.replace("Z", "+00:00"))
        if posted < oldest or url in posts:  # pinned posts can be months old
            continue
        new += 1
        # A joint post belongs to another account: name the followed one too.
        followed = (item.get("inputUrl") or "").rstrip("/").rsplit("/", 1)[-1]
        via = f" (via @{followed})" if followed and followed.lower() != user.lower() else ""
        caption = (item.get("caption") or "").strip()[:TEXT]
        title = f"@{user}{via}: {headline(caption)}" if headline(caption) else f"@{user}{via} posted on {posted:%d/%m}"
        posts[url] = {"title": title, "text": caption, "url": url, "when": "", "where": "",
                      "start": "", "categories": ["Instagram"], "posted": posted.isoformat(),
                      "first_seen": now.isoformat(timespec="seconds")}
    cutoff = now - dt.timedelta(days=KEEP_DAYS)
    return {k: p for k, p in posts.items() if dt.datetime.fromisoformat(p["posted"]) > cutoff}, new


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--accounts", help="comma-separated, instead of the file")
    parser.add_argument("--out", default="data/instagram.json")
    args = parser.parse_args()
    lines = args.accounts.split(",") if args.accounts else ACCOUNTS.read_text().splitlines()
    accounts = list(dict.fromkeys(x.strip() for x in lines if x.strip() and not x.startswith("#")))
    request = {"directUrls": [f"https://www.instagram.com/{a}/" for a in accounts], "resultsType": "posts",
               "resultsLimit": PER_ACCOUNT, "onlyPostsNewerThan": f"{DAYS} days"}
    if args.dry_run:
        print(f"{len(accounts)} accounts, cap ${MAX_USD}")
        print(json.dumps(request, indent=1))
        return 0
    status, items = scrape(request)
    out = pathlib.Path(args.out)
    old = json.loads(out.read_text()) if out.exists() else {}
    posts, new = merge(old, items, dt.datetime.now(dt.timezone.utc))
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(posts, ensure_ascii=False, indent=1, sort_keys=True) + "\n")
    print(f"run {status}: {len(items)} results, {new} new posts, {len(posts)} kept")
    if status != "SUCCEEDED" or not items:
        print(f"::error::Instagram fetch: run {status} with {len(items)} results")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
