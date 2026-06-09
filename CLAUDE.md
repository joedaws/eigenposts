# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

**eigenposts** is a local pipeline that reads personal daily freewriting, extracts insights via Claude, and stores them as AT Protocol records on a Bluesky PDS. It is a Python CLI project managed with `uv`.

The two entry points are:
- `eigenposts` → `eigenposts/pipeline.py:main` — runs the full extraction+write pipeline
- `eigenposts-view` → `eigenposts/viewer.py:main` — reads and displays insights from the PDS

## Key Data Model

Three AT Protocol record types, each with a lexicon in `lexicon/com/eigenposts/`:

| Collection | Lexicon file | Description |
|---|---|---|
| `com.eigenposts.insight` | `insight.json` | Extracted insight; immutable after creation |
| `com.eigenposts.root` | `root.json` | Mutable crystallized concept; updated via `putRecord` |
| `com.eigenposts.rootRevision` | `rootRevision.json` | Append-only snapshot written before each root mutation |

**Write order in `write_all()`**: new roots first → root mutations (revision snapshot + `putRecord`) → insights. This ordering ensures insight records can reference root AT-URIs that already exist.

## Pipeline Flow

1. `load_corpus()` — reads freewriting file(s) from `FREEWRITING_DIR`
2. `extract_insights()` — sends text to Claude; returns insight dicts with `sourceDates` field
3. `fetch_roots()` — paginates `com.atproto.repo.listRecords` for all existing roots
4. `plan_root_actions()` — sends insights + existing roots to Claude; returns action list (see action types below)
5. `write_all()` — executes actions and writes all records to PDS

**Root action types** returned by `plan_root_actions()`:
- `rootCreate` — new root record; needs `title`, `statement`, `type`, `insight_indices`
- `rootStatementUpdate` — mutates an existing root's statement; writes a revision first
- `rootStatusUpdate` — changes status to `resolved` or `dormant`; writes a revision first
- `noChange` — links insights to an existing root without touching it
- `unassigned` — insight doesn't fit any root and doesn't justify a new one

## Running the Pipeline

```bash
# Install dependencies
uv sync

# Run (requires env vars or gopass secrets)
eigenposts                    # today's freewriting
eigenposts 2026-06-08         # specific date
eigenposts path/to/file.txt   # arbitrary file (.txt or .md)
eigenposts path/to/notes/     # all date-named files in a directory

# View insights
eigenposts-view
eigenposts-view --type desire --since 2026-06-01
```

## Required Secrets

Secrets are read from environment variables (or `.env`) by default, or from gopass when `EIGENPOSTS_SECRETS_PROVIDER=gopass`.

| Variable | Description |
|---|---|
| `ANTHROPIC_API_KEY` | Used by both `extract_insights()` and `plan_root_actions()` |
| `BLUESKY_HANDLE` | AT Protocol handle, e.g. `you.bsky.social` |
| `BLUESKY_APP_PASSWORD` | App password (not account password) |
| `FREEWRITING_DIR` | Directory containing `YYYY-MM-DD.txt` files |

The secrets provider abstraction lives in `eigenposts/secret_providers.py`. To add a new provider, subclass `SecretsProvider` and register it in `_PROVIDERS`.

## AT Protocol Notes

- All records are written with `indexable: false` by default — they will not be indexed by Bluesky's AppView
- Roots are updated via `putRecord` (mutable); insights and revisions use `createRecord` (immutable)
- `_rkey_from_uri()` extracts the record key from an AT-URI for use with `putRecord`
- `plan_root_actions()` filters out `resolved` roots before sending them to Claude

## Lexicon Changes

When modifying a lexicon file under `lexicon/com/eigenposts/`:
- Keep the `$type` field in every record consistent with its collection name
- `sourceDates` is an array of `YYYY-MM-DD` strings (replaces the old `sourceDate` scalar); `viewer.py` has `_primary_date()` for backwards compat with old records
- Field length limits enforced in `write_all()`: `title` ≤ 100 chars, `statement` ≤ 1000 chars, `evidence` ≤ 5 items, `themes` ≤ 8 items

## Chainlink Issue Tracking

Use `chainlink` cli to track tasks across AI sessions. Data in `.chainlink/issues.db`.

```bash
# Issues
chainlink create "title" [-p high] [-d "desc"]
chainlink list [-s all|closed] [-l label] [-p priority]
chainlink show|update|close|reopen|delete <id>
chainlink subissue <parent> "title"

# Organization
chainlink comment <id> "text"
chainlink label|unlabel <id> <label>
chainlink block|unblock <id> <blocker>
chainlink blocked|ready

# Sessions
chainlink session start|end|status|work <id>
chainlink session end --notes "handoff context"
```

**Session workflow:**
1. `session start` → see previous handoff
2. `session work <id>` → mark focus
3. Work, add comments
4. `session end --notes "..."` → save context

- Use `ready` to find unblocked issues
- Use subissues for tasks >500 lines
- End with handoff notes before context compresses

---

*Language rules, security requirements, and testing guidelines are in `.chainlink/rules/` and auto-injected based on detected project languages.*
