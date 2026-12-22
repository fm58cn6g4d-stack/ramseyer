# ramseyer

Maps draft bills onto the U.S. Code. Every statute text comes from a local index of an official
OLRC release point, and every output names that release point. The build plan is in `docs/`;
measured results per milestone are in `records/milestones.md`.

Status: M0–M6c built; see `records/milestones.md`. Merge rules: `CONTRIBUTING.md`.

## Setup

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
`coverage`, `act_to_code`. Errors come back as `{"error": "not_found" | "ambiguous" | "repealed" |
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
