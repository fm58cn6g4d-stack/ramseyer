"""`ramseyer residue report` (docs/10-model-fallback.md, promotion): the residue log grouped by instruction shape.

A shape seen at least `min_count` times whose model proposals verified at least `min_verified` of the time is a
grammar-rule candidate: its source texts and verified readings are written under var/residue/candidates/ as fixture
drafts for a person to turn into a rule (rules are written by hand and pass the M4/M6 gates like any other change;
CI blocks one that lowers corpus accuracy). Nothing here changes the grammar.
"""
from __future__ import annotations

import collections
import json
from pathlib import Path


def load(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def report(log: Path, out_dir: Path, min_count: int = 3, min_verified: float = 0.9) -> tuple[str, list[Path]]:
    rows = load(log)
    # The latest line per (bill, item): a bill analyzed twice counts once.
    latest: dict[tuple[str, str], dict] = {}
    for r in rows:
        latest[(r.get("bill_hash", ""), r["item"])] = r
    shapes: dict[str, list[dict]] = collections.defaultdict(list)
    for r in latest.values():
        shapes[f"{r['kind']}:{r['shape_hash']}"].append(r)
    lines = [f"Residue log {log}: {len(rows)} lines, {len(latest)} distinct items, {len(shapes)} shapes.", "",
             "| shape | kind | items | proposed | verified | share | tokens | example |", "|---|---|---|---|---|---|---|---|"]
    written = []
    for key, rs in sorted(shapes.items(), key=lambda kv: -len(kv[1])):
        kind, shape = key.split(":", 1)
        tried = [r for r in rs if r.get("attempts")]
        ok = [r for r in tried if r.get("verified")]
        share = len(ok) / len(tried) if tried else 0.0
        ex = " ".join(rs[0]["text"].split())[:90].replace("|", "/")
        lines.append(f"| {shape} | {kind} | {len(rs)} | {len(tried)} | {len(ok)} | {share:.0%} | "
                     f"{sum(r.get('tokens', 0) for r in rs)} | {ex} |")
        if kind == "unparsed" and len(rs) >= min_count and tried and share >= min_verified:
            out_dir.mkdir(parents=True, exist_ok=True)
            p = out_dir / f"{shape}.json"
            p.write_text(json.dumps({"shape_hash": shape, "items": len(rs), "verified_share": round(share, 3),
                                     "note": "Fixture drafts for a grammar rule: each source text with the reading "
                                             "the model proposed and the engine verified. Check each by hand.",
                                     "fixtures": [{"text": r["text"], "proposal": r.get("proposal", [])}
                                                  for r in ok]}, indent=1, ensure_ascii=False) + "\n")
            written.append(p)
    if written:
        lines += ["", f"Grammar-rule candidates (at least {min_count} items, {min_verified:.0%} verified): "
                  + ", ".join(str(p) for p in written)]
    else:
        lines += ["", f"No grammar-rule candidates yet (need at least {min_count} items of one unparsed shape with "
                      f"{min_verified:.0%} of proposals verified)."]
    return "\n".join(lines), written
