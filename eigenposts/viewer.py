#!/usr/bin/env python3
"""
eigenposts viewer
Reads your com.eigenposts.insight records from AT Protocol and prints them.

Usage:
    python viewer.py                      # all insights, newest first
    python viewer.py --type desire        # filter by type
    python viewer.py --theme career       # filter by theme
    python viewer.py --date 2026-06-09    # filter by source date
    python viewer.py --since 2026-06-01   # all insights from this date onward
    python viewer.py --limit 20           # cap results
"""

import argparse
import os
from datetime import datetime, timezone

from atproto import Client
from dotenv import load_dotenv

from .secret_providers import get_provider

load_dotenv()

COLLECTION = "com.eigenposts.insight"

TYPE_COLORS = {
    "desire":   "\033[35m",  # magenta
    "belief":   "\033[34m",  # blue
    "fact":     "\033[36m",  # cyan
    "theme":    "\033[33m",  # yellow
    "question": "\033[32m",  # green
}
RESET = "\033[0m"
BOLD = "\033[1m"
DIM = "\033[2m"


def fmt_type(t: str) -> str:
    color = TYPE_COLORS.get(t, "")
    return f"{color}{t:<9}{RESET}"


def print_insight(r: dict, show_evidence: bool = True) -> None:
    val = r.get("value", {})
    source_date = val.get("sourceDate", "?")
    itype = val.get("type", "?")
    content = val.get("content", "")
    themes = val.get("themes", [])
    frequency = val.get("frequency", "")
    evidence = val.get("evidence", [])
    indexable = val.get("indexable", False)

    pub_marker = f" {DIM}[indexable]{RESET}" if indexable else ""
    freq_marker = f" {DIM}↺{RESET}" if frequency == "recurring" else ""
    theme_str = f"  {DIM}{' · '.join(themes)}{RESET}" if themes else ""

    print(f"{BOLD}{source_date}{RESET}  {fmt_type(itype)}  {content}{pub_marker}{freq_marker}{theme_str}")

    if show_evidence and evidence:
        for e in evidence:
            print(f"  {DIM}» {e}{RESET}")


def fetch_insights(client: Client, did: str, limit: int | None) -> list[dict]:
    records = []
    cursor = None

    while True:
        params = {"repo": did, "collection": COLLECTION, "limit": 100}
        if cursor:
            params["cursor"] = cursor

        resp = client.com.atproto.repo.list_records(params=params)
        records.extend(resp.records)

        if not resp.cursor or (limit and len(records) >= limit):
            break
        cursor = resp.cursor

    return records


def main():
    parser = argparse.ArgumentParser(description="View your eigenposts insights")
    parser.add_argument("--type", dest="itype", help="Filter by insight type (desire, belief, fact, theme, question)")
    parser.add_argument("--theme", help="Filter by theme tag")
    parser.add_argument("--date", dest="source_date", help="Filter by source date (YYYY-MM-DD)")
    parser.add_argument("--since", help="Show insights with sourceDate >= this (YYYY-MM-DD)")
    parser.add_argument("--limit", type=int, default=50, help="Max number of insights to show (default 50)")
    parser.add_argument("--no-evidence", action="store_true", help="Hide evidence quotes")
    parser.add_argument("--indexable-only", action="store_true", help="Show only indexable=true insights")
    args = parser.parse_args()

    secrets = get_provider()
    handle = secrets.get("BLUESKY_HANDLE")
    password = secrets.get("BLUESKY_APP_PASSWORD")

    client = Client()
    client.login(handle, password)

    print(f"Fetching insights for {handle}...")
    all_records = fetch_insights(client, client.me.did, limit=None)

    # Sort newest source date first, then by createdAt
    all_records.sort(
        key=lambda r: (r.get("value", {}).get("sourceDate", ""), r.get("value", {}).get("createdAt", "")),
        reverse=True,
    )

    # Apply filters
    filtered = []
    for r in all_records:
        val = r.get("value", {})
        if args.itype and val.get("type") != args.itype:
            continue
        if args.theme and args.theme not in val.get("themes", []):
            continue
        if args.source_date and val.get("sourceDate") != args.source_date:
            continue
        if args.since and val.get("sourceDate", "") < args.since:
            continue
        if args.indexable_only and not val.get("indexable", False):
            continue
        filtered.append(r)

    filtered = filtered[: args.limit]

    if not filtered:
        print("No insights found matching your filters.")
        return

    print(f"\n{len(filtered)} insight(s):\n")
    for r in filtered:
        print_insight(r, show_evidence=not args.no_evidence)
        print()


if __name__ == "__main__":
    main()
