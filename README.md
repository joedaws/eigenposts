# eigenposts

A local pipeline that reads your daily freewriting, extracts personal insights via Claude, and stores them
as `com.eigenposts.insight` records on your AT Protocol PDS (Bluesky).

Records are written under a custom lexicon namespace so they are **not** indexed by Bluesky's AppView — they
stay private on your PDS unless you explicitly mark them `indexable: true`.

> Note well: Private in this context does not mean cryptogrphically secure. Instead `indexable: false` records
will not be indexed. Do not store secrets or private in the PDS.

## What happens during a run (work in progress)

The `com.eigenposts.insight` record is a salient concept, idea, or fact that is extracted from one or more freewriting
sessions. The record points back to the specific files that support the insight. An insight is not unique and simliar
insights maybe be detected from multiple sources with the freewriting corpus.

Each time the crawler is run, it examines the entire corpus of notes within the directory it is pointed toward.
It then produces insights from by querying a language model like claude. The insights produced should be of the
`com.eigenposts.insights` record but not yet pushed to the PDS. 

To group the insights together we have two additional record types, the `root` and `rootRevision`.

**`com.eigenposts.root`** — a crystallized concept or idea that emerges across freewriting sessions.
A root has a short title, a current `statement` (what is most true about this concept right now),
a `status` (`active | dormant | resolved`), and a `version` counter that increments each time the
root is revised via `putRecord`. Unlike insights, roots are mutable —
they are updated in place as the concept evolves. Individual insight records will reference roots by AT-URI.
The lexicon lives at `eigenposts/lexicon/com/eigenposts/root.json`.

**`com.eigenposts.rootRevision`** — an append-only snapshot written each time a root changes. Before
calling `putRecord` on a root, the pipeline writes a revision capturing the current state,
the version number, and a note explaining what changed and which insight triggered the update. The
full mutation history of any root is reconstructable by fetching all `rootRevision` records whose
`root` AT-URI matches. Revision records are never updated after creation. The lexicon lives
at `eigenposts/lexicon/com/eigenposts/rootRevision.json`.

After generating new insights from the posts, the script then moves to associate insights with existing root records
or to create a new root record.

From here a variety of actions can happen.

- **rootStatusUpdate** - If the insight indicates a root record has come to a close then a `rootRevision` should be
  made to reflect the status change.
- **rootStatementUpdate** - If the insight reflects that a root record statement is now out of date, for instance
  suppose you used to desire to be   a clown but now you want to be a court jester, then an update to the root is
  warrented and a `rootRevision` should be created with a note indicating the change and referencing why it is now
  chnaged. The script should then consider which insights are still relevant to the changed root. It is okay for
  old insights to be left out, they will still be associated with the old revisoin, but will not be associated with the
  new revision.
- **rootCreate** - If the insight(s) is not related to any existing root then a new root should be created. This should
  really only be done in the case when multiple new insights seem unrelated to existing ones. And should only in very
  rare cases be created from a single insight.

In general roots and insights have the following relations:
- A root represents a goal, desire, or narrative present in the freewriting.
- An insight is associated to a root as evidence of it's truth.
- New roots should be emerge slowly and should only be created when multiple insights reflect a new desire, goal,
  or narrative being expressed.
- Roots can change overtime. A mutation to a root represents a pivot or refinement of the expression of
  the desire or goal. If the first root is about a certain kind of job but the specific job changes that is a good
  candidate for a mutation and not a new root.
- New roots can be created/mutated on each invocation.

## Setup

**Prerequisites:** Python 3.11+, [uv](https://github.com/astral-sh/uv), a Bluesky account (or any AT Protocol PDS), and an Anthropic API key.

### 1. Install

```sh
git clone <repo>
cd eigenposts
uv sync
```

### 2. Configure

Copy the example env file and fill in your credentials:

```sh
cp eigenposts/.env.example .env
```

| Variable | Description |
|---|---|
| `BLUESKY_HANDLE` | Your handle, e.g. `you.bsky.social` |
| `BLUESKY_APP_PASSWORD` | App password from [bsky.app/settings/app-passwords](https://bsky.app/settings/app-passwords) |
| `ANTHROPIC_API_KEY` | Your Anthropic API key |
| `FREEWRITING_DIR` | Directory containing your `YYYY-MM-DD.txt` freewriting files |

By default secrets are read from environment variables / `.env`. To use [gopass](https://github.com/gopasspw/gopass) instead:

```sh
EIGENPOSTS_SECRETS_PROVIDER=gopass
EIGENPOSTS_GOPASS_PREFIX=eigenposts   # secrets stored as eigenposts/<key_lowercase>
```

## Usage

### Run the pipeline

```sh
# Process today's freewriting file
eigenposts

# Process a specific date
eigenposts 2026-06-08

# Process an arbitrary file (.txt or .md)
eigenposts path/to/file.txt

# Process all date-named files in a directory (e.g. a zk daily notes folder)
eigenposts path/to/notes/
```

### View your insights

```sh
# All insights, newest first
eigenposts-view

# Filter by type
eigenposts-view --type desire

# Filter by theme
eigenposts-view --theme career

# Filter by date or date range
eigenposts-view --date 2026-06-09
eigenposts-view --since 2026-06-01

# Combine flags
eigenposts-view --type belief --since 2026-06-01 --no-evidence --limit 20
```

Insight types: `desire`, `belief`, `fact`, `theme`, `question`

Themes: `career`, `identity`, `health`, `relationships`, `creativity`, `money`, `learning`, `spirituality`, `family`, `politics`, `time`, `body`, `other`

## Lexicon

Records are written to the `com.eigenposts.insight` collection. Each record includes:

| Field | Required | Description |
|---|---|---|
| `createdAt` | yes | ISO 8601 timestamp of when the record was written |
| `sourceDates` | yes | Dates of the freewriting sessions this insight was extracted from (`YYYY-MM-DD`). Supports one or more dates. |
| `type` | yes | `desire \| belief \| fact \| theme \| question` |
| `content` | yes | The insight as a single clear sentence |
| `root` | no | AT-URI of the `com.eigenposts.root` this insight is associated with |
| `evidence` | no | Verbatim quotes from the freewriting (up to 5) |
| `themes` | no | Thematic tags (up to 8) |
| `frequency` | no | `first-mention \| recurring` |
| `indexable` | no | If `true`, opted in to indexing by a feed generator or AppView (default `false`) |

The full lexicon definition lives at `eigenposts/lexicon/com/eigenposts/insight.json`.

## Automation (systemd)

To run the pipeline daily, install the provided systemd user units:

```sh
cp eigenposts/systemd/eigenposts.{service,timer} ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now eigenposts.timer
```

The timer fires at 07:00 by default — edit `eigenposts.timer` to change the schedule. If the machine is off at the scheduled time, the job runs on next boot (`Persistent=true`).

Check logs with:

```sh
journalctl --user -u eigenposts
```
