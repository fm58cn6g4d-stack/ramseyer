"""M13: the effect comparison. What each version of a bill does to current law, Code section by Code section.

Each version is analyzed as a draft (parse, resolve, dry-run against the pinned release point). Its instructions are
then paired between the versions:

- **same**: the same words in both (spacing and the instruction's own enumerator aside), with the same outcome;
- **run differently**: the same words, but a different outcome (for example, clean in one and not found in the other,
  because a preceding instruction changed);
- **changed**: different words reaching the same Code section, paired by similarity;
- **only in** one version.

Every instruction of each version is in exactly one row (never drop): the M13 gate checks it."""
from __future__ import annotations

import difflib
import re
from dataclasses import dataclass

SECTION_RE = re.compile(r"^(\d+[A-Za-z]? U\.S\.C\. [^\s(]+(?: note)?)")
ENUM_RE = re.compile(r"^\s*(?:\((?:[0-9]+|[a-zA-Z]{1,4})\)\s*)+")


def _key(source: str) -> str:
    """An instruction's words for matching: its enumerators ("(3)(A)") and spacing removed, since renumbering and
    reflowing a bill do not change what an instruction does."""
    return re.sub(r"\s+", "", ENUM_RE.sub("", source))


def _sections(run) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for tr in getattr(run, "traces", []) or []:
        res = getattr(tr, "resolution", None)
        cite = getattr(res, "cite", None) if res is not None else None
        if cite:
            m = SECTION_RE.match(cite)
            sec = m.group(1) if m else cite
            lst = out.setdefault(tr.instruction.id, [])
            if sec not in lst:
                lst.append(sec)
    return out


@dataclass
class EffectRow:
    kind: str                         # same | run differently | changed | only in first | only in second
    section: str                      # the Code section (or "(not resolved)")
    a: dict | None
    b: dict | None

    def as_dict(self) -> dict:
        pick = ("id", "status", "target", "source", "detail")
        return {"kind": self.kind, "section": self.section,
                "first": {k: self.a.get(k) for k in pick} if self.a else None,
                "second": {k: self.b.get(k) for k in pick} if self.b else None}


def pair(a_rows: list[dict], a_secs: dict, b_rows: list[dict], b_secs: dict) -> list[EffectRow]:
    out: list[EffectRow] = []
    used_b: set[int] = set()
    sec = lambda secs, r: (secs.get(r["id"]) or ["(not resolved)"])[0]
    by_key: dict[str, list[int]] = {}
    for j, r in enumerate(b_rows):
        by_key.setdefault(_key(r.get("source_full") or r["source"]), []).append(j)
    rest_a = []
    for r in a_rows:
        js = [j for j in by_key.get(_key(r.get("source_full") or r["source"]), []) if j not in used_b]
        if js:
            j = js[0]
            used_b.add(j)
            kind = "same" if r["status"] == b_rows[j]["status"] else "run differently"
            out.append(EffectRow(kind, sec(a_secs, r), r, b_rows[j]))
        else:
            rest_a.append(r)
    for r in rest_a:
        s = sec(a_secs, r)
        best, score = None, 0.5
        for j, q in enumerate(b_rows):
            if j in used_b or sec(b_secs, q) != s or s == "(not resolved)":
                continue
            x = difflib.SequenceMatcher(None, r["source"].split(), q["source"].split(), autojunk=False).ratio()
            if x > score:
                best, score = j, x
        if best is None:
            out.append(EffectRow("only in first", s, r, None))
        else:
            used_b.add(best)
            out.append(EffectRow("changed", s, r, b_rows[best]))
    out += [EffectRow("only in second", sec(b_secs, q), None, q) for j, q in enumerate(b_rows) if j not in used_b]
    out.sort(key=lambda e: (e.section == "(not resolved)", e.section))
    return out


def effect(a_name: str, a_data: bytes, b_name: str, b_data: bytes) -> dict:
    """Both versions analyzed and their instructions paired. Needs the local Code index."""
    from ramseyer.analyze import analyze
    A = analyze(a_name, a_data, model=False)
    B = analyze(b_name, b_data, model=False)
    rows = pair(A.instructions, _sections(A.run), B.instructions, _sections(B.run))
    counts: dict[str, int] = {}
    for r in rows:
        counts[r.kind] = counts.get(r.kind, 0) + 1
    complete = (sorted(r.a["id"] for r in rows if r.a) == sorted(i["id"] for i in A.instructions)
                and sorted(r.b["id"] for r in rows if r.b) == sorted(i["id"] for i in B.instructions))
    return {"release_point": A.release_point, "first": a_name, "second": b_name, "counts": counts,
            "complete": complete, "first_instructions": len(A.instructions),
            "second_instructions": len(B.instructions), "rows": [r.as_dict() for r in rows]}


def effect_html(e: dict) -> str:
    import html as h
    trs = []
    for r in e["rows"]:
        a, b = r["first"], r["second"]
        cell = lambda x: (f"<b>{h.escape(x['status'].replace('_', ' ').lower())}</b><br>{h.escape(x['source'][:300])}"
                          if x else "<i>—</i>")
        trs.append(f"<tr><td>{h.escape(r['section'])}</td><td>{h.escape(r['kind'])}</td><td>{cell(a)}</td>"
                   f"<td>{cell(b)}</td></tr>")
    counts = ", ".join(f"{v} {k}" for k, v in sorted(e["counts"].items()))
    return (f"<h2 style='font:600 1.1rem system-ui'>Effect on current law (release point {h.escape(e['release_point'])})"
            f": {h.escape(counts)}</h2><table style='border-collapse:collapse;font:.9rem system-ui' border=1 "
            f"cellpadding=6><tr><th>Code section</th><th>Comparison</th><th>{h.escape(e['first'])}</th>"
            f"<th>{h.escape(e['second'])}</th></tr>{''.join(trs)}</table>")
