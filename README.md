# ramseyer

Maps draft bills onto the U.S. Code. Every statute text comes from a local index of an official
OLRC release point, and every output names that release point. The build plan is in `docs/`;
measured results per milestone are in `records/milestones.md`.

Status: M0–M12 built; see `records/milestones.md`. Merge rules: `CONTRIBUTING.md`.

## Quickstart (10 minutes)

Not a programmer? Follow [INSTALL.md](INSTALL.md), the step-by-step guide. Otherwise, on macOS or Linux:

```sh
bash scripts/install.sh            # uv, Python 3.11, ramseyer in .venv, the Code (~3 min, ~2 GB), a Desktop icon
.venv/bin/ramseyer analyze examples/sample-draft.xml --out report
open report/summary.html           # Linux: xdg-open
.venv/bin/ramseyer app             # the local app: drop a draft on the page, click Analyze
```

The report folder holds the following files:

| File | Contents |
| --- | --- |
| `summary.html` | Clean, Needs review and Broken, with counts, the release point and the input hash; accept or reject each item that needs review |
| `comparative.html`, `comparative-working.html`, `comparative.docx` | The comparative print (committee style and working redline) and its Word version |
| `ripple.html` | The ripple graph |
| `ledger.csv`, `ledger.json`, `flags.json` | The authorization ledger and flags |
| `ir.json`, `instructions.json` | Parsed instructions with statuses |
| `run.log`, `run.json` | Versions, timings, model calls and costs |

Review loop: choices made in `summary.html` are saved as `decisions.json`. Apply them with
`ramseyer analyze DRAFT --decisions decisions.json`. In the app, choices apply at once. A decision applies only to
the same, unchanged instruction that needs review; any other is reported and never applied.

Comparing versions (M13): `ramseyer compare FIRST SECOND --out cmp` aligns two versions of a bill section by section
(renumbered and moved sections included) with a word redline (`compare.html`), and `--effect` adds what each version
does to current law. `ramseyer amend BILL.xml AMENDMENT.xml --print BILL.pdf --out amended` applies an amendment
to the bill it amends and lists each instruction as applied, not found, ambiguous or not read, with the reason
(`amend.html`, `amended.txt`). It also warns about conforming changes the amendment leaves to be made, such as a
table of contents that still lists a struck title or sections no longer numbered in order, without making them.
The app has the same Compare view below the analysis.

Keeping current: `ramseyer sync --release current --update-pin` indexes OLRC's newest release point and uses it
from then on (stored in `var/local.toml`). The app shows a reminder with an Update button. Run
`bash scripts/install.sh --no-sync --no-launcher --weekly-update` to schedule it every Monday.

## Setup (development)

```sh
uv venv -p python3.11 .venv && uv pip install -p .venv/bin/python -e '.[dev]'
cp .env.example .env            # API_DATA_GOV_KEY (free, api.data.gov), RAMSEYER_CONTACT
.venv/bin/ramseyer sync          # download and index the pinned release point (~3 min, ~1.6 GB); --release current for the newest
```

## Statute tools

The same functions work from Python (`ramseyer.statute.StatuteService`), the CLI and MCP.

```sh
.venv/bin/ramseyer statute resolve_cite citation="49 U.S.C. 24101(a)"
.venv/bin/ramseyer statute get_section citation="4 U.S.C. 1" format=plain
.venv/bin/ramseyer statute search query="intercity rail passenger" title=49 limit=5
```

Tools: `resolve_cite`, `get_section` (operative, plain or xml; `as_of` a loaded release point),
`get_pincite`, `cross_refs`, `cited_by`, `definitions`, `neighbors`, `search`, `changes`,
`coverage`, `act_to_code`. Over MCP there is also `analyze_draft`: it runs the full pipeline on a draft file on this
machine (no model is called) and returns the buckets, the items that need review or are broken, and the report folder. Errors come back as `{"error": "not_found" | "ambiguous" | "repealed" |
"out_of_range", "message": ..., "release_point": ...}`.

### Claude Code

```sh
claude mcp add ramseyer -- /path/to/ramseyer/.venv/bin/ramseyer serve-mcp
```

### Claude Desktop (`claude_desktop_config.json`)

```json
{
  "mcpServers": {
    "ramseyer": {
      "command": "/path/to/ramseyer/.venv/bin/ramseyer",
      "args": ["serve-mcp"]
    }
  }
}
```

## Checks

```sh
.venv/bin/python -m pytest -q             # offline unit tests
.venv/bin/python scripts/probe_sources.py # M0
.venv/bin/python scripts/m1_gate.py       # M1
.venv/bin/python scripts/m2_gate.py       # M2 (fetches 50 pages from uscode.house.gov, cached)
```
