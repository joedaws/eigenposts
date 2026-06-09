#!/usr/bin/env python3
"""
eigenposts pipeline — full run path:
  1. Load freewriting corpus (today's file by default)
  2. Extract insights via Claude
  3. Fetch existing roots from PDS
  4. Plan root actions via Claude (associate insights with roots / create / mutate)
  5. Write insights, roots, and revisions to PDS

Usage:
    eigenposts                    # process today's file
    eigenposts 2026-06-08         # process a specific date
    eigenposts path/to/file.txt   # process an arbitrary file (.txt or .md)
    eigenposts path/to/dir/       # process all date-named files in a directory
"""

import json
import os
import sys
from datetime import date, datetime, timezone
from pathlib import Path

import anthropic
from atproto import Client
from dotenv import load_dotenv

from .secret_providers import get_provider

load_dotenv()

INSIGHT_COLLECTION = "com.eigenposts.insight"
ROOT_COLLECTION = "com.eigenposts.root"
REVISION_COLLECTION = "com.eigenposts.rootRevision"

EXTRACTION_PROMPT = """\
You are analyzing a personal freewriting session to extract meaningful insights about the author.

Freewriting is raw, uncensored stream-of-consciousness writing — the author is not performing for an audience.
Your job is to surface the signal: desires, beliefs, self-facts, recurring themes, and genuine questions.

Rules:
- Express each insight as a single clear, direct sentence from the author's perspective (e.g. "I want X", "I believe Y", "I tend to Z")
- Only include insights that are clearly present in the text — no projections or interpretations beyond what is written
- For evidence, use short verbatim quotes (max ~80 chars) that directly support the insight
- Assign themes from this list when they fit: career, identity, health, relationships, creativity, money, learning, spirituality, family, politics, time, body, other
- Mark frequency as "recurring" only if the same pattern appears multiple times in this single session

Return JSON matching this schema exactly:
{{
  "insights": [
    {{
      "type": "desire | belief | fact | theme | question",
      "content": "string — one clear sentence",
      "evidence": ["string", ...],
      "themes": ["string", ...],
      "frequency": "first-mention | recurring"
    }}
  ]
}}

Freewriting text:
---
{text}
---
"""

ROOT_PLAN_PROMPT = """\
You are analyzing personal freewriting insights to connect them to ongoing root concepts.

Roots represent persistent goals, desires, or narratives in the author's life. They evolve over time.

Rules for assigning insights:
- Assign each new insight to exactly one action (every index must appear in exactly one action)
- Only create a new root (rootCreate) if 2 or more insights reflect a new goal, desire, or narrative
  that is clearly not captured by any existing root
- A rootStatementUpdate is warranted when an insight shows the root's current statement is outdated or has shifted
- A rootStatusUpdate (to "resolved" or "dormant") is warranted when an insight signals the concept is closed or quiet
- Use "noChange" for insights that support an existing root but don't require any modification to it
- Use "unassigned" for insights that don't fit any existing root and don't yet justify creating a new one

New insights (referenced by index):
{insights_json}

Existing roots (empty list if none):
{roots_json}

Return JSON:
{{
  "actions": [
    {{
      "action": "rootCreate",
      "title": "short label (max 100 chars)",
      "statement": "what is most true about this concept right now (max 1000 chars)",
      "type": "goal | desire | narrative",
      "themes": ["theme1"],
      "insight_indices": [0, 1],
      "note": "why this root is being created"
    }},
    {{
      "action": "rootStatementUpdate",
      "root_uri": "at://...",
      "new_statement": "updated statement",
      "insight_indices": [2],
      "note": "what changed and why"
    }},
    {{
      "action": "rootStatusUpdate",
      "root_uri": "at://...",
      "new_status": "resolved | dormant",
      "insight_indices": [3],
      "note": "why the status is changing"
    }},
    {{
      "action": "noChange",
      "root_uri": "at://...",
      "insight_indices": [4]
    }},
    {{
      "action": "unassigned",
      "insight_indices": [5, 6]
    }}
  ]
}}
"""


def _load_directory(directory: Path) -> list[tuple[str, str]]:
    """Load all date-named (.txt or .md) files from a directory, sorted by date."""
    entries: list[tuple[str, str]] = []
    skipped = 0

    all_files = sorted(list(directory.glob("*.txt")) + list(directory.glob("*.md")))
    for file_path in all_files:
        try:
            date.fromisoformat(file_path.stem)
        except ValueError:
            skipped += 1
            continue
        text = file_path.read_text(encoding="utf-8").strip()
        if text:
            entries.append((file_path.stem, text))

    if skipped:
        print(f"Skipped {skipped} file(s) with non-date filenames.", file=sys.stderr)
    if not entries:
        print(f"No date-named freewriting files found in {directory}", file=sys.stderr)
        sys.exit(1)

    entries.sort(key=lambda x: x[0])
    return entries


def load_corpus(arg: str | None) -> list[tuple[str, str]]:
    """Return [(source_date, text)] for the given arg (date string, file path, directory, or None for today)."""
    freewriting_dir = Path(os.environ.get("FREEWRITING_DIR", Path.home() / "freewriting"))

    if arg is None:
        source_date = date.today().isoformat()
        file_path = freewriting_dir / f"{source_date}.txt"
        if not file_path.exists():
            file_path = freewriting_dir / f"{source_date}.md"
    elif Path(arg).is_dir():
        return _load_directory(Path(arg))
    elif Path(arg).exists():
        file_path = Path(arg)
        source_date = file_path.stem if len(file_path.stem) == 10 else date.today().isoformat()
    else:
        source_date = arg
        file_path = freewriting_dir / f"{source_date}.txt"
        if not file_path.exists():
            file_path = freewriting_dir / f"{source_date}.md"

    if not file_path.exists():
        print(f"No freewriting file found at {file_path}", file=sys.stderr)
        sys.exit(1)

    text = file_path.read_text(encoding="utf-8").strip()
    if not text:
        print(f"Freewriting file is empty: {file_path}", file=sys.stderr)
        sys.exit(1)

    return [(source_date, text)]


def _parse_json_response(raw: str) -> dict:
    raw = raw.strip()
    if raw.startswith("```"):
        raw = raw.split("\n", 1)[1]
        raw = raw.rsplit("```", 1)[0]
    return json.loads(raw)


def extract_insights(corpus: list[tuple[str, str]], api_key: str) -> list[dict]:
    """Return insight dicts with sourceDates field, aggregated across all corpus entries."""
    ai = anthropic.Anthropic(api_key=api_key)
    all_insights: list[dict] = []

    for source_date, text in corpus:
        response = ai.messages.create(
            model="claude-sonnet-4-6",
            max_tokens=4096,
            messages=[{"role": "user", "content": EXTRACTION_PROMPT.format(text=text)}],
        )
        data = _parse_json_response(response.content[0].text)
        for insight in data.get("insights", []):
            insight["sourceDates"] = [source_date]
            all_insights.append(insight)

    return all_insights


def fetch_roots(client: Client, did: str) -> list[dict]:
    """Fetch all com.eigenposts.root records from PDS."""
    records = []
    cursor = None

    while True:
        params = {"repo": did, "collection": ROOT_COLLECTION, "limit": 100}
        if cursor:
            params["cursor"] = cursor
        resp = client.com.atproto.repo.list_records(params=params)
        records.extend(resp.records)
        if not resp.cursor:
            break
        cursor = resp.cursor

    return [{"uri": r.uri, "value": r.value} for r in records]


def plan_root_actions(
    insights: list[dict],
    existing_roots: list[dict],
    api_key: str,
) -> list[dict]:
    """Ask Claude to associate insights with roots and plan any root mutations."""
    if not insights:
        return []

    insights_for_prompt = [
        {
            "index": i,
            "type": ins.get("type"),
            "content": ins["content"],
            "themes": ins.get("themes", []),
        }
        for i, ins in enumerate(insights)
    ]
    # Only show active/dormant roots — resolved roots are closed
    roots_for_prompt = [
        {
            "uri": r["uri"],
            "title": r["value"].get("title"),
            "statement": r["value"].get("statement"),
            "status": r["value"].get("status"),
            "type": r["value"].get("type"),
        }
        for r in existing_roots
        if r["value"].get("status") != "resolved"
    ]

    ai = anthropic.Anthropic(api_key=api_key)
    response = ai.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=4096,
        messages=[{
            "role": "user",
            "content": ROOT_PLAN_PROMPT.format(
                insights_json=json.dumps(insights_for_prompt, indent=2),
                roots_json=json.dumps(roots_for_prompt, indent=2),
            ),
        }],
    )

    data = _parse_json_response(response.content[0].text)
    return data.get("actions", [])


def _rkey_from_uri(uri: str) -> str:
    return uri.rstrip("/").split("/")[-1]


def write_all(
    client: Client,
    insights: list[dict],
    root_actions: list[dict],
    existing_roots: list[dict],
) -> tuple[int, int, int]:
    """Write insights, new roots, and revisions to PDS.

    Write order:
      1. rootCreate — need URIs before insights reference them
      2. rootRevision + putRecord for mutations
      3. insights — all root URIs are now known

    Returns (insights_written, roots_written, revisions_written).
    """
    did = client.me.did
    now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")

    roots_by_uri: dict[str, dict] = {r["uri"]: r["value"] for r in existing_roots}
    insight_root_map: dict[int, str] = {}  # insight index → root AT-URI

    insights_written = 0
    roots_written = 0
    revisions_written = 0

    # --- 1. Create new roots ---
    for action in root_actions:
        if action.get("action") != "rootCreate":
            continue

        record = {
            "$type": ROOT_COLLECTION,
            "createdAt": now,
            "updatedAt": now,
            "title": action["title"][:100],
            "statement": action["statement"][:1000],
            "status": "active",
            "version": 1,
            "type": action.get("type", "goal"),
        }
        if action.get("themes"):
            record["themes"] = action["themes"][:8]

        resp = client.com.atproto.repo.create_record(data={
            "repo": did,
            "collection": ROOT_COLLECTION,
            "record": record,
        })
        roots_written += 1
        print(f"  [rootCreate] {action['title']}")

        for idx in action.get("insight_indices", []):
            if 0 <= idx < len(insights):
                insight_root_map[idx] = resp.uri

    # --- 2. Mutate existing roots (revision snapshot first, then putRecord) ---
    for action in root_actions:
        action_type = action.get("action")
        if action_type not in ("rootStatementUpdate", "rootStatusUpdate"):
            continue

        root_uri = action.get("root_uri", "")
        current = roots_by_uri.get(root_uri)
        if not current:
            print(f"  [warn] root not found for mutation: {root_uri}", file=sys.stderr)
            continue

        current_version = current.get("version", 1)

        # Write revision capturing the pre-update state
        # triggerInsight is omitted here — insight URIs don't exist yet at this point
        revision_record: dict = {
            "$type": REVISION_COLLECTION,
            "createdAt": now,
            "root": root_uri,
            "version": current_version,
            "statement": current.get("statement", ""),
            "status": current.get("status", "active"),
            "note": action.get("note", ""),
        }
        client.com.atproto.repo.create_record(data={
            "repo": did,
            "collection": REVISION_COLLECTION,
            "record": revision_record,
        })
        revisions_written += 1

        # Build updated root — start from current value, apply changes
        updated: dict = {k: v for k, v in current.items() if not k.startswith("$")}
        updated["$type"] = ROOT_COLLECTION
        updated["updatedAt"] = now
        updated["version"] = current_version + 1

        if action_type == "rootStatementUpdate":
            updated["statement"] = action["new_statement"][:1000]
            print(f"  [rootStatementUpdate] {current.get('title', root_uri)}")
        else:
            updated["status"] = action["new_status"]
            if action["new_status"] == "resolved":
                updated["resolvedAt"] = now
            print(f"  [rootStatusUpdate] {current.get('title', root_uri)} → {action['new_status']}")

        client.com.atproto.repo.put_record(data={
            "repo": did,
            "collection": ROOT_COLLECTION,
            "rkey": _rkey_from_uri(root_uri),
            "record": updated,
        })

        for idx in action.get("insight_indices", []):
            if 0 <= idx < len(insights):
                insight_root_map[idx] = root_uri

    # --- noChange: link insights to roots without mutating anything ---
    for action in root_actions:
        if action.get("action") != "noChange":
            continue
        root_uri = action.get("root_uri", "")
        for idx in action.get("insight_indices", []):
            if 0 <= idx < len(insights):
                insight_root_map[idx] = root_uri

    # --- 3. Write insights ---
    for i, insight in enumerate(insights):
        record: dict = {
            "$type": INSIGHT_COLLECTION,
            "createdAt": now,
            "sourceDates": insight["sourceDates"],
            "type": insight.get("type", "theme"),
            "content": insight["content"],
            "indexable": False,
        }
        if i in insight_root_map:
            record["root"] = insight_root_map[i]
        if insight.get("evidence"):
            record["evidence"] = insight["evidence"][:5]
        if insight.get("themes"):
            record["themes"] = insight["themes"][:8]
        if insight.get("frequency"):
            record["frequency"] = insight["frequency"]

        client.com.atproto.repo.create_record(data={
            "repo": did,
            "collection": INSIGHT_COLLECTION,
            "record": record,
        })
        insights_written += 1
        root_label = " → root" if i in insight_root_map else ""
        print(f"  [{insight.get('type', '?')}] {insight['content'][:80]}{root_label}")

    return insights_written, roots_written, revisions_written


def main():
    secrets = get_provider()
    api_key = secrets.get("ANTHROPIC_API_KEY")
    handle = secrets.get("BLUESKY_HANDLE")
    password = secrets.get("BLUESKY_APP_PASSWORD")

    arg = sys.argv[1] if len(sys.argv) > 1 else None
    corpus = load_corpus(arg)

    if len(corpus) > 3:
        dates_str = f"{corpus[0][0]} … {corpus[-1][0]} ({len(corpus)} files)"
    else:
        dates_str = ", ".join(d for d, _ in corpus)
    total_chars = sum(len(t) for _, t in corpus)
    print(f"Processing freewriting for {dates_str} ({total_chars} chars)...")

    insights = extract_insights(corpus, api_key)
    print(f"Extracted {len(insights)} insight(s).")

    if not insights:
        print("Nothing to write.")
        return

    client = Client()
    client.login(handle, password)

    print("Fetching existing roots from PDS...")
    existing_roots = fetch_roots(client, client.me.did)
    print(f"Found {len(existing_roots)} existing root(s).")

    print("Planning root associations...")
    root_actions = plan_root_actions(insights, existing_roots, api_key)

    print("Writing to PDS...")
    n_insights, n_roots, n_revisions = write_all(client, insights, root_actions, existing_roots)

    print(
        f"Done. {n_insights} insight(s), {n_roots} new root(s), "
        f"{n_revisions} revision(s) written to PDS."
    )


if __name__ == "__main__":
    main()
