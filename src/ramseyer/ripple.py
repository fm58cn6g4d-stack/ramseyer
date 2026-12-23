"""M9: the ripple graph (docs/08-ripple-graph.md). What the amended sections touch, so a change to a term or a section
number can be traced before it reaches Legislative Counsel.

Every edge comes from the index of the pinned release point, never from a guess:

| Edge | From | Label |
| --- | --- | --- |
| cites | refs, outbound from an amended section's text | Formal reference |
| cited by | refs, inbound to an amended section | Formal reference |
| definition use | definitions, then a phrase search of the term inside the definition's scope | Possible (text match, not a formal reference) |
| broken by redesignation | the dry-run's redesignations, against inbound refs to the moved unit | Warning |

Refs are taken from operative text only (context "text"); notes, source credits and tables of contents are left out
unless asked for. A ref inside the section it points to is not an edge (it is counted). A node is a section, or the
unit itself when a reference names something above a section (a chapter). Nothing is dropped by the node cap: hidden
nodes and their edges are kept in the data and listed.
"""
from __future__ import annotations

import re
import sqlite3
from dataclasses import asdict, dataclass, field

from ramseyer.data.index import Index

FORMAL = "Formal reference"
POSSIBLE = "Possible (text match, not a formal reference)"
WARNING = "Warning"
CAP = 300
DEF_LIMIT = 40          # sections listed per defined term; the rest are counted


@dataclass
class RNode:
    id: int
    identifier: str
    cite: str
    title: str
    heading: str
    kind: str                       # "amended" or "neighbor"
    unit: str                       # "section", "chapter", ...
    hop: int                        # 0 amended, 1 or 2 neighbor
    in_degree: int = 0              # formal references into this section in the whole Code
    connects: int = 0               # amended sections it is linked to
    snippet: str = ""
    hidden: bool = False


@dataclass
class REdge:
    src: int
    dst: int
    type: str                       # cites, cited_by, definition, redesignation
    label: str
    hop: int
    count: int = 1                  # references behind the edge
    cross_title: bool = False
    detail: str = ""                # the citing sentence, the term, or the moved unit


@dataclass
class Ripple:
    release_point: str
    generated: str
    nodes: list[RNode] = field(default_factory=list)
    edges: list[REdge] = field(default_factory=list)
    unresolved: list[str] = field(default_factory=list)   # amended identifiers the index does not hold, with why
    self_refs: int = 0              # references from an amended section to itself (not edges)
    notes: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {"release_point": self.release_point, "generated": self.generated,
                "nodes": [asdict(n) for n in self.nodes], "edges": [asdict(e) for e in self.edges],
                "unresolved": self.unresolved, "self_refs": self.self_refs, "notes": self.notes}


def _cite(identifier: str) -> str:
    m = re.match(r"/us/usc/t(\w+)/s([^/]+)$", identifier)
    if m:
        return f"{m[1]} U.S.C. {m[2]}"
    m = re.match(r"/us/usc/t(\w+)/(.+)$", identifier)
    return f"{m[1]} U.S.C. {m[2].replace('/', ' ')}" if m else identifier


def _sentence(text: str, anchor: str | None, before: int = 220, after: int = 160) -> str:
    """The text around the reference's anchor: a window of words, not a guessed sentence, since abbreviations such as
    "U.S.C." would cut a sentence short."""
    flat = " ".join((text or "").split())
    if not flat:
        return ""
    if not anchor or anchor not in flat:
        return flat[:200] + ("…" if len(flat) > 200 else "")
    i = flat.index(anchor)
    a, b = max(0, i - before), min(len(flat), i + len(anchor) + after)
    if a > 0:
        a = flat.find(" ", a) + 1 or a
    if b < len(flat):
        b = flat.rfind(" ", 0, b) if flat.rfind(" ", 0, b) > i + len(anchor) else b
    return ("…" if a > 0 else "") + flat[a:b] + ("…" if b < len(flat) else "")


class _Graph:
    def __init__(self, ix: Index, include_notes: bool):
        self.ix, self.db, self.rp = ix, ix.db, ix.rp_id
        self.contexts = ("text", "note") if include_notes else ("text",)
        self.nodes: dict[int, RNode] = {}
        self.edges: dict[tuple, REdge] = {}

    def unit_of(self, node_id: int) -> int:
        """The graph node for an indexed unit: its section, or itself above the section level."""
        row = self.db.execute("SELECT section_id FROM nodes WHERE id=?", (node_id,)).fetchone()
        return row[0] if row and row[0] is not None else node_id

    def node(self, nid: int, kind: str, hop: int) -> RNode:
        if nid in self.nodes:
            n = self.nodes[nid]
            if hop < n.hop:
                n.hop = hop
            if kind == "amended":
                n.kind = "amended"
            return n
        ident, title, unit, heading, text = self.db.execute(
            "SELECT identifier, title, kind, heading, text_plain FROM nodes WHERE id=?", (nid,)).fetchone()
        n = RNode(nid, ident, _cite(ident), title, heading or "", kind, unit, hop, snippet=" ".join(text.split())[:400])
        self.nodes[nid] = n
        return n

    def refs(self, section: int, outbound: bool):
        """(other unit's graph node, count, example sentence) for resolved refs out of or into `section`."""
        q = ",".join("?" * len(self.contexts))
        if outbound:
            rows = self.db.execute(
                f"SELECT f.dst_id, f.anchor_text, s.text_plain FROM refs f JOIN nodes s ON s.id=f.src_id "
                f"WHERE f.rp=? AND f.reason='resolved' AND f.context IN ({q}) AND (s.section_id=? OR s.id=?)",
                (self.rp, *self.contexts, section, section))
        else:
            rows = self.db.execute(
                f"SELECT f.src_id, f.anchor_text, s.text_plain FROM refs f JOIN nodes d ON d.id=f.dst_id "
                f"JOIN nodes s ON s.id=f.src_id WHERE f.rp=? AND f.reason='resolved' AND f.context IN ({q}) "
                f"AND (d.section_id=? OR d.id=?)", (self.rp, *self.contexts, section, section))
        out: dict[int, list] = {}
        for other, anchor, text in rows:
            u = self.unit_of(other)
            slot = out.setdefault(u, [0, ""])
            slot[0] += 1
            if not slot[1]:
                slot[1] = _sentence(text, anchor)
        return out

    def edge(self, src: int, dst: int, typ: str, label: str, hop: int, count: int, detail: str):
        key = (src, dst, typ, detail if typ in ("definition", "redesignation") else "")
        if key in self.edges:
            self.edges[key].count += count
            return
        cross = self.nodes[src].title != self.nodes[dst].title
        self.edges[key] = REdge(src, dst, typ, label, hop, count, cross, detail)

    def in_degree(self, nid: int) -> int:
        q = ",".join("?" * len(self.contexts))
        return self.db.execute(
            f"SELECT count(*) FROM refs f JOIN nodes d ON d.id=f.dst_id WHERE f.rp=? AND f.reason='resolved' AND "
            f"f.context IN ({q}) AND (d.section_id=? OR d.id=?)", (self.rp, *self.contexts, nid, nid)).fetchone()[0]


def _scope_sections(db: sqlite3.Connection, scope_id: int) -> list[int]:
    return [r[0] for r in db.execute(
        "WITH RECURSIVE sub(id) AS (SELECT ? UNION ALL SELECT n.id FROM nodes n JOIN sub ON n.parent_id=sub.id) "
        "SELECT n.id FROM sub JOIN nodes n ON n.id=sub.id WHERE n.kind='section'", (scope_id,))]


def _ancestors(db: sqlite3.Connection, node_id: int) -> list[int]:
    return [r[0] for r in db.execute(
        "WITH RECURSIVE up(id) AS (SELECT ? UNION ALL SELECT n.parent_id FROM nodes n JOIN up ON n.id=up.id "
        "WHERE n.parent_id IS NOT NULL) SELECT id FROM up", (node_id,))]


def _phrase(term: str) -> str:
    return '"' + term.replace('"', '""') + '"'


def build(ix: Index, amended: list[str], *, hops: int = 1, cap: int = CAP, include_notes: bool = False,
          redesignations: list[tuple[str, str, str]] = (), generated: str = "") -> Ripple:
    """The ripple graph of `amended` (section identifiers at the index's release point). `redesignations` are the
    dry-run's (section identifier, old path, new path), such as ("/us/usc/t42/s300", "(a)(2)", "(a)(3)")."""
    g = _Graph(ix, include_notes)
    out = Ripple(ix.release_point, generated)
    sections = []
    for ident in dict.fromkeys(amended):
        try:
            node = ix.by_identifier(ident)
        except Exception as e:                                  # noqa: BLE001 - reported, never dropped
            out.unresolved.append(f"{ident}: {e}")
            continue
        sections.append(node.id)
        g.node(node.id, "amended", 0)
    # Formal references, hop 1 and (optionally) hop 2.
    frontier = list(sections)
    seen: set[tuple[int, int]] = set()
    for hop in range(1, hops + 1):
        nxt = []
        for s in frontier:
            for direction in (True, False):
                for other, (count, sentence) in g.refs(s, direction).items():
                    if other == s:
                        out.self_refs += count if hop == 1 and direction else 0   # seen from both ends; once
                        continue
                    is_new = other not in g.nodes
                    g.node(other, "neighbor", hop)
                    src, dst = (s, other) if direction else (other, s)
                    if (src, dst) in seen:              # the same references, already met from the other end
                        continue
                    seen.add((src, dst))
                    # Named from the node being expanded: it cites the other, or is cited by it.
                    g.edge(src, dst, "cites" if direction else "cited_by", FORMAL, hop, count, sentence)
                    if is_new:
                        nxt.append(other)
        frontier = nxt
    # Definition use (possible, from text).
    for s in sections:
        for term, scope_id, did in g.db.execute(
                "SELECT d.term, d.scope_id, d.section_id FROM definitions d JOIN nodes n ON n.id=d.section_id "
                "WHERE d.reason='resolved' AND d.scope_id IS NOT NULL AND (n.section_id=? OR n.id=?)", (s, s)).fetchall():
            if len(term) < 3:
                continue
            scope = set(_scope_sections(g.db, scope_id))
            hits = [r[0] for r in g.db.execute("SELECT rowid FROM fts_nodes WHERE fts_nodes MATCH ?",
                                               (f"text_plain:{_phrase(term)}",)) if r[0] in scope and r[0] != s]
            for t in hits[:DEF_LIMIT]:
                g.node(t, "neighbor", 1)
                g.edge(s, t, "definition", POSSIBLE, 1, 1, f"“{term}” (defined here, used there)")
            if len(hits) > DEF_LIMIT:
                out.notes.append(f"{_cite(g.nodes[s].identifier)} defines “{term}”: {len(hits)} sections in its scope "
                                 f"use the phrase; the first {DEF_LIMIT} are shown")
        text = g.db.execute("SELECT text_plain FROM nodes WHERE id=?", (s,)).fetchone()[0].lower()
        anc = _ancestors(g.db, s)
        q = ",".join("?" * len(anc))
        for term, defsec in g.db.execute(
                f"SELECT d.term, d.section_id FROM definitions d WHERE d.reason='resolved' AND d.scope_id IN ({q})",
                anc).fetchall():
            u = g.unit_of(defsec)
            if u == s or len(term) < 3 or not re.search(rf"\b{re.escape(term.lower())}\b", text):
                continue
            g.node(u, "neighbor", 1)
            g.edge(s, u, "definition", POSSIBLE, 1, 1, f"“{term}” (defined there, used here)")
    # Redesignations that break an inbound reference.
    for ident, old, new in redesignations:
        try:
            s = ix.by_identifier(ident).id
        except Exception:                                       # noqa: BLE001 - not an amended section we hold
            continue
        for src, path, anchor, text in g.db.execute(
                "SELECT f.src_id, d.path, f.anchor_text, sn.text_plain FROM refs f JOIN nodes d ON d.id=f.dst_id "
                "JOIN nodes sn ON sn.id=f.src_id WHERE f.rp=? AND f.reason='resolved' AND d.section_id=? AND "
                "(d.path=? OR substr(d.path, 1, ?)=?)", (g.rp, s, old, len(old) + 1, old + "(")).fetchall():
            u = g.unit_of(src)
            g.node(s, "amended", 0)
            g.node(u, "neighbor", 1)
            g.edge(u, s, "redesignation", WARNING, 1, 1,
                   f"cites {g.nodes[s].cite}{path}; the bill redesignates {old} as {new}. {_sentence(text, anchor)}")
    # Metrics.
    for n in g.nodes.values():
        n.in_degree = g.in_degree(n.id)
    amended_ids = set(sections)
    for n in g.nodes.values():
        n.connects = len({e.src if e.dst == n.id else e.dst for e in g.edges.values()
                          if n.id in (e.src, e.dst)} & amended_ids) if n.kind != "amended" else 0
    # The cap: amended sections first, then neighbors by how many amended sections they connect, then in-degree.
    order = sorted(g.nodes.values(), key=lambda n: (n.kind != "amended", n.hop, -n.connects, -n.in_degree, n.id))
    for k, n in enumerate(order):
        n.hidden = k >= cap and n.kind != "amended"
    out.nodes = order
    out.edges = sorted(g.edges.values(), key=lambda e: (e.hop, e.type, e.src, e.dst))
    return out
