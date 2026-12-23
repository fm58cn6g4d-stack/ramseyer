"""M9 gate: the ripple graph (docs/08-ripple-graph.md). "Interactive HTML for 50 amended sections loads in seconds;
edges match the refs table."

- **Sections:** the first 50 Code sections the tuning corpus's laws amend (OLRC's classification rows, notes left
  out), in manifest order, that the pinned index holds.
- **Edges equal the refs table:** the graph's formal edges (cites and cited by) are compared with an independent SQL
  reading of the refs table: every resolved reference in operative text out of or into an amended section, grouped by
  the section at each end. Both directions must match exactly, edge set and reference counts.
- **A heavily cited section returns its expected neighbors:** 42 U.S.C. 1395x (Medicare definitions) is cited by
  42 U.S.C. 1395y (exclusions from coverage), 1395l and 1395m (payment), as the statute's own text shows.
- **Loads in seconds:** the page for the 50 sections opens in headless Chromium and finishes its layout in under
  5 seconds, with no script error.
- **Stress set:** the same three checks (edges, load time) on the 50 most-cited sections in the Code, which reach
  thousands of neighbors, so the drawing cap, the show-more control and the hidden list are exercised.

Run:  .venv/bin/python scripts/m9_gate.py      Writes var/m9_gate.md and var/m9_ripple.html.
"""
from __future__ import annotations

import json
import subprocess
import sys
import time

from ramseyer import config, ripple
from ramseyer.data.index import Index
from ramseyer.oracle.corpus import MANIFEST, Corpus
from ramseyer.ripple_html import render

N = 50
HEAVY = "/us/usc/t42/s1395x"
EXPECTED = ["/us/usc/t42/s1395y", "/us/usc/t42/s1395l", "/us/usc/t42/s1395m"]
BUDGET_MS = 5000


def amended_sections(ix: Index) -> list[str]:
    out = []
    for law in Corpus.load(MANIFEST).laws:
        for row in law.rows:
            if row.description.startswith("nt"):
                continue
            ident = f"/us/usc/t{row.title.lower()}/s{row.section}"
            if ident not in out and ix.db.execute("SELECT 1 FROM node_ident WHERE rp=? AND identifier=?",
                                                  (ix.rp_id, ident)).fetchone():
                out.append(ident)
    return out[:N]


def most_cited(ix: Index) -> list[str]:
    return [r[0] for r in ix.db.execute(
        "SELECT s.identifier FROM refs f JOIN nodes d ON d.id=f.dst_id JOIN nodes s ON s.id=d.section_id "
        "WHERE f.rp=? AND f.reason='resolved' AND f.context='text' GROUP BY s.id ORDER BY count(*) DESC, s.id LIMIT ?",
        (ix.rp_id, N))]


def sql_edges(ix: Index, idents: list[str]) -> dict[tuple[int, int], int]:
    """Formal edges read straight from refs, with no code shared with ramseyer.ripple."""
    ids = [ix.db.execute("SELECT node_id FROM node_ident WHERE rp=? AND identifier=?", (ix.rp_id, i)).fetchone()[0]
           for i in idents]
    q = ",".join("?" * len(ids))
    out: dict[tuple[int, int], int] = {}
    for a, b in ix.db.execute(
            f"SELECT coalesce(s.section_id, s.id), coalesce(d.section_id, d.id) FROM refs f "
            f"JOIN nodes s ON s.id=f.src_id JOIN nodes d ON d.id=f.dst_id WHERE f.rp=? AND f.reason='resolved' AND "
            f"f.context='text' AND (coalesce(s.section_id, s.id) IN ({q}) OR coalesce(d.section_id, d.id) IN ({q}))",
            (ix.rp_id, *ids, *ids)):
        if a != b:
            out[(a, b)] = out.get((a, b), 0) + 1
    return out


def load_time(path) -> dict:
    js = """
const { chromium } = require('playwright');
(async () => {
  const b = await chromium.launch(); const p = await b.newPage(); const errors = [];
  p.on('pageerror', e => errors.push(String(e)));
  const t0 = Date.now();
  await p.goto('file://' + process.argv[1]);
  await p.waitForFunction(() => window.rippleReady !== undefined, null, {timeout: 60000});
  const ms = Date.now() - t0;
  const drawn = await p.evaluate(() => [cy.nodes(':visible').length, cy.edges(':visible').length]);
  console.log(JSON.stringify({ms, drawn, errors})); await b.close();
})();"""
    out = subprocess.run(["node", "-e", js, str(path)], capture_output=True, text=True, timeout=180)
    if out.returncode != 0:
        return {"ms": None, "drawn": None, "errors": [out.stderr[-500:]]}
    return json.loads(out.stdout.strip().splitlines()[-1])


def main() -> int:
    cfg = config.load()
    ix = Index(cfg.index_path, cfg.release_pin)
    idents = amended_sections(ix)
    t0 = time.time()
    r = ripple.build(ix, idents, generated=time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()))
    build_s = time.time() - t0
    page = cfg.var / "m9_ripple.html"
    page.write_text(render(r, title="Ripple graph: M9 gate, 50 sections"), encoding="utf-8")
    checks = []
    # 1. Formal edges equal the refs table.
    graph = {(e.src, e.dst): e.count for e in r.edges if e.type in ("cites", "cited_by")}
    want = sql_edges(ix, idents)
    missing = [k for k in want if k not in graph]
    extra = [k for k in graph if k not in want]
    counts = [k for k in want if k in graph and graph[k] != want[k]]
    checks.append(("Formal edges equal the refs table (both directions, with counts)",
                   not missing and not extra and not counts and len(idents) == N,
                   f"{len(idents)} sections; {len(want):,} edges from SQL, {len(graph):,} in the graph; missing "
                   f"{len(missing)}, extra {len(extra)}, count differences {len(counts)}; "
                   f"{r.self_refs} references within the same section"))
    # 2. A heavily cited section and its expected neighbors.
    h = ripple.build(ix, [HEAVY])
    heavy_id = next(n.id for n in h.nodes if n.identifier == HEAVY)
    citers = {h.nodes[k].identifier for k in range(len(h.nodes))
              if any(e.src == h.nodes[k].id and e.dst == heavy_id and e.type == "cited_by" for e in h.edges)}
    got = [x for x in EXPECTED if x in citers]
    heavy_sql = len({a for a, b in sql_edges(ix, [HEAVY]) if b == heavy_id})
    checks.append((f"{ripple._cite(HEAVY)} returns its expected neighbors", len(got) == len(EXPECTED) and
                   len(citers) == heavy_sql, f"cited by {len(citers)} sections ({heavy_sql} by SQL); expected "
                   f"{', '.join(ripple._cite(x) for x in EXPECTED)}: found {len(got)}"))
    # 3. Loads in seconds.
    t = load_time(page)
    checks.append((f"The page for {N} sections loads and lays out in under {BUDGET_MS / 1000:.0f} s",
                   t["ms"] is not None and t["ms"] < BUDGET_MS and not t["errors"],
                   f"{t['ms']} ms in headless Chromium; drawn {t['drawn']} (nodes, links); errors: "
                   f"{t['errors'] or 'none'}; {page.stat().st_size / 1e6:.1f} MB"))
    # 4. Two hops, as `ramseyer analyze` builds it: edges equal the refs table over the amended sections and their
    # first-hop neighbors (review of #33).
    two = ripple.build(ix, idents, hops=2, generated=r.generated)
    tg = {(e.src, e.dst): e.count for e in two.edges if e.type in ("cites", "cited_by")}
    # The second hop follows formal references only, so the first hop is the amended sections and their formal
    # neighbors (a section reached only by a defined term is not expanded).
    formal1 = {x for e in r.edges if e.type in ("cites", "cited_by") for x in (e.src, e.dst)}
    first = [n.identifier for n in r.nodes if n.kind == "amended" or n.id in formal1]
    tw = sql_edges(ix, first)
    tpage = cfg.var / "m9_ripple_two_hops.html"
    tpage.write_text(render(two, title="Ripple graph: M9 gate, 50 sections, two hops"), encoding="utf-8")
    tt = load_time(tpage)
    checks.append(("Two hops (as reports build it): edges equal the refs table", tg == tw,
                   f"{len(tw):,} edges from SQL over the amended sections and their {len(first) - N:,} formal first-hop "
                   f"neighbors; {len(tg):,} in the graph; {len(two.nodes):,} nodes"))
    checks.append((f"Two-hop page loads and lays out in under {BUDGET_MS / 1000:.0f} s",
                   tt["ms"] is not None and tt["ms"] < BUDGET_MS and not tt["errors"],
                   f"{tt['ms']} ms; drawn {tt['drawn']}; errors: {tt['errors'] or 'none'}"))
    # 5. Stress set: the 50 most-cited sections.
    heavy = most_cited(ix)
    t0 = time.time()
    s = ripple.build(ix, heavy, generated=r.generated)
    stress_s = time.time() - t0
    spage = cfg.var / "m9_ripple_stress.html"
    spage.write_text(render(s, title="Ripple graph: M9 stress set, the 50 most-cited sections"), encoding="utf-8")
    sg = {(e.src, e.dst): e.count for e in s.edges if e.type in ("cites", "cited_by")}
    sw = sql_edges(ix, heavy)
    st = load_time(spage)
    shidden = sum(n.hidden for n in s.nodes)
    checks.append(("Stress set (50 most-cited sections): edges equal the refs table", sg == sw,
                   f"{len(sw):,} edges from SQL, {len(sg):,} in the graph; {len(s.nodes) - N:,} neighbors, "
                   f"{shidden:,} hidden above the cap and listed; built in {stress_s:.1f} s"))
    checks.append((f"Stress set loads and lays out in under {BUDGET_MS / 1000:.0f} s",
                   st["ms"] is not None and st["ms"] < BUDGET_MS and not st["errors"],
                   f"{st['ms']} ms; drawn {st['drawn']} (nodes, links); errors: {st['errors'] or 'none'}; "
                   f"{spage.stat().st_size / 1e6:.1f} MB"))
    from collections import Counter
    types = Counter(e.type for e in r.edges)
    hidden = sum(n.hidden for n in r.nodes)
    lines = ["# M9 gate: ripple graph", "",
             f"Release point {r.release_point}. {N} amended sections, {len(r.nodes) - N:,} neighbors "
             f"({hidden:,} above the {ripple.CAP}-node drawing cap, listed on the page), {len(r.edges):,} links: "
             + ", ".join(f"{k} {v:,}" for k, v in sorted(types.items())) + f". Built in {build_s:.1f} s.", "",
             "| Check | Result | Detail |", "| --- | --- | --- |"] + [
             f"| {name} | {'PASS' if ok else 'FAIL'} | {detail} |" for name, ok, detail in checks] + ["",
             *[f"- {n}" for n in r.notes[:20]], *[f"- not in the index: {u}" for u in r.unresolved]]
    (cfg.var / "m9_gate.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))
    return 0 if all(ok for _, ok, _ in checks) else 1


if __name__ == "__main__":
    sys.exit(main())
