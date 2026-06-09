#!/usr/bin/env python3
"""
eigenposts pipeline
Reads today's (or a specified) freewriting file, extracts insights via Claude,
and writes them as com.eigenposts.insight records to your AT Protocol PDS.

Usage:
    python pipeline.py                    # process today's file
    python pipeline.py 2026-06-08         # process a specific date
    python pipeline.py path/to/file.txt   # process an arbitrary file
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

COLLECTION = "com.eigenposts.insight"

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
{
  "insights": [
    {
      "type": "desire | belief | fact | theme | question",
      "content": "string — one clear sentence",
      "evidence": ["string", ...],
      "themes": ["string", ...],
      "frequency": "first-mention | recurring"
    }
  ]
}

Freewriting text:
---
{text}
---
"""


def load_freewriting(arg: str | None) -> tuple[str, str]:
    """Return (text, source_date) for the given arg (date string, file path, or None for today)."""
    freewriting_dir = Path(os.environ.get("FREEWRITING_DIR", Path.home() / "freewriting"))

    if arg is None:
        source_date = date.today().isoformat()
        file_path = freewriting_dir / f"{source_date}.txt"
    elif Path(arg).exists():
        file_path = Path(arg)
        source_date = file_path.stem if len(file_path.stem) == 10 else date.today().isoformat()
    else:
        source_date = arg
        file_path = freewriting_dir / f"{source_date}.txt"

    if not file_path.exists():
        print(f"No freewriting file found at {file_path}", file=sys.stderr)
        sys.exit(1)

    text = file_path.read_text(encoding="utf-8").strip()
    if not text:
        print(f"Freewriting file is empty: {file_path}", file=sys.stderr)
        sys.exit(1)

    return text, source_date


def extract_insights(text: str, api_key: str) -> list[dict]:
    client = anthropic.Anthropic(api_key=api_key)
    response = client.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=4096,
        messages=[
            {
                "role": "user",
                "content": EXTRACTION_PROMPT.format(text=text),
            }
        ],
    )

    raw = response.content[0].text.strip()

    # Strip markdown code fences if present
    if raw.startswith("```"):
        raw = raw.split("\n", 1)[1]
        raw = raw.rsplit("```", 1)[0]

    data = json.loads(raw)
    return data.get("insights", [])


def write_to_pds(insights: list[dict], source_date: str, handle: str, password: str) -> int:
    client = Client()
    client.login(handle, password)

    now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    written = 0

    for insight in insights:
        record = {
            "$type": COLLECTION,
            "createdAt": now,
            "sourceDate": source_date,
            "type": insight.get("type", "theme"),
            "content": insight["content"],
            "indexable": False,
        }
        if insight.get("evidence"):
            record["evidence"] = insight["evidence"][:5]
        if insight.get("themes"):
            record["themes"] = insight["themes"][:8]
        if insight.get("frequency"):
            record["frequency"] = insight["frequency"]

        client.com.atproto.repo.create_record(
            data={
                "repo": client.me.did,
                "collection": COLLECTION,
                "record": record,
            }
        )
        written += 1
        print(f"  [{insight.get('type', '?')}] {insight['content'][:80]}")

    return written


def main():
    secrets = get_provider()
    api_key = secrets.get("ANTHROPIC_API_KEY")
    handle = secrets.get("BLUESKY_HANDLE")
    password = secrets.get("BLUESKY_APP_PASSWORD")

    arg = sys.argv[1] if len(sys.argv) > 1 else None
    text, source_date = load_freewriting(arg)

    print(f"Processing freewriting for {source_date} ({len(text)} chars)...")
    insights = extract_insights(text, api_key)
    print(f"Extracted {len(insights)} insights. Writing to PDS...")

    written = write_to_pds(insights, source_date, handle, password)
    print(f"Done. {written} records written to {COLLECTION}.")


if __name__ == "__main__":
    main()
