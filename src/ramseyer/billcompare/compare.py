"""M13: bill-to-bill comparison (docs/07-comparative-print.md, "Bill and amendment comparison").

Both versions are read as the text the parser sees: published bill XML through `parse.xmltext.render`, a Word or
text draft through `analyze.read_draft`. The text is split into sections at heading lines: SEC., TITLE, DIVISION,
Subtitle, PART, CHAPTER and so on, outside quoted matter.

Sections are aligned between the versions in four passes, each pass taking only what the earlier ones left:
1. the same text, whatever the number, which catches a section moved or renumbered unchanged;
2. the same heading;
3. the same number with similar text;
4. the most similar remaining pair, above a threshold.

Anything left is added or dropped. Within an aligned pair, lines are aligned, and each changed line gets a word
redline.

Nothing is lost: `rebuild(cmp)` gives the second version's text exactly, and every section of each version is in
exactly one row. Both are checked by the M13 gate and the tests."""
from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field

HEAD_RE = re.compile(r"^(SEC\. \S+\.|SECTION \S+\.|(?:DIVISION|TITLE|Subtitle|PART|Subpart|CHAPTER|Subchapter) \S+—)")
NUM_RE = re.compile(r"^(?:SEC\.|SECTION|DIVISION|TITLE|Subtitle|PART|Subpart|CHAPTER|Subchapter) ([^.—\s]+)")
SIMILAR = 0.6           # pass 4: word-sequence similarity for an unnumbered match
SAME_NUMBER = 0.4       # pass 3: a lower bar when the number is the same


@dataclass
class Section:
    lines: list[str]
    index: int                       # position in its version

    @property
    def head(self) -> str:
        return self.lines[0] if self.lines and HEAD_RE.match(self.lines[0]) else ""

    @property
    def number(self) -> str | None:
        m = NUM_RE.match(self.head)
        return f"{self.head.split()[0]} {m.group(1)}" if m else None

    @property
    def heading(self) -> str:
        """The heading words without the number: "SEC. 3. SHORT TITLE." -> "short title"."""
        h = HEAD_RE.sub("", self.head).strip(" .—")
        return " ".join(h.lower().split())

    @property
    def body(self) -> str:
        """The section's text without its number, to match a renumbered section."""
        return "\n".join([self.heading] + self.lines[1:])


TOC_ENTRY = re.compile(r"^Sec\. \S+\.")


def sections(text: str) -> list[Section]:
    """A bill's text split at heading lines. A table of contents lists the bill's titles and subtitles too ("TITLE
    I—Civil Aviation Matters", then "Sec. 101. ..."): inside one, a heading line starts a section only if the next
    line that is not a heading is a real section ("SEC. 101.") rather than a contents entry ("Sec. 101.")."""
    lines = [line for line in text.splitlines() if line.strip()]
    out: list[list[str]] = [[]]
    in_toc = False
    for i, line in enumerate(lines):
        if TOC_ENTRY.match(line):
            in_toc = True
        head = bool(HEAD_RE.match(line))
        if head and in_toc and not line.startswith(("SEC.", "SECTION")):
            nxt = next((x for x in lines[i + 1:] if not HEAD_RE.match(x) or x.startswith(("SEC.", "SECTION"))), "")
            head = nxt.startswith(("SEC.", "SECTION"))
        if head:
            in_toc = False
            if out[-1]:
                out.append([])
        out[-1].append(line)
    return [Section(s, i) for i, s in enumerate(out) if s]


def _ratio(a: str, b: str) -> float:
    aw, bw = a.split(), b.split()
    if not aw and not bw:
        return 1.0
    return difflib.SequenceMatcher(None, aw, bw, autojunk=False).ratio()


@dataclass
class Row:
    kind: str                        # unchanged | changed | moved | renumbered | added | dropped
    old: Section | None
    new: Section | None
    lines: list[dict] = field(default_factory=list)     # {"op": same|change|add|drop, "old", "new", "words"}
    how: str = ""                    # how the pair was matched
    moved: bool = False              # its order among the matched sections changed
    renumbered: bool = False

    def as_dict(self) -> dict:
        return {"kind": self.kind, "how": self.how, "old_number": self.old.number if self.old else None,
                "new_number": self.new.number if self.new else None,
                "old_head": self.old.head if self.old else None, "new_head": self.new.head if self.new else None,
                "moved": self.moved, "renumbered": self.renumbered,
                "lines": self.lines}


def _tokens(s: str) -> list[str]:
    """Words with the whitespace after them, and any leading whitespace as its own piece: they join back to s."""
    return re.findall(r"\S+\s*|\s+", s)


def word_ops(a: str, b: str) -> list[list]:
    """[op, text] pieces turning line a into line b, op one of =, -, +. Whitespace is kept with each word, so the
    pieces rebuild b exactly."""
    aw, bw = _tokens(a), _tokens(b)
    out = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, aw, bw, autojunk=False).get_opcodes():
        if tag == "equal":
            out.append(["=", "".join(bw[j1:j2])])
        else:
            if i2 > i1:
                out.append(["-", "".join(aw[i1:i2])])
            if j2 > j1:
                out.append(["+", "".join(bw[j1:j2])])
    return out


def _lines(old: list[str], new: list[str]) -> list[dict]:
    out = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        if tag == "equal":
            out += [{"op": "same", "old": x, "new": x} for x in old[i1:i2]]
            continue
        a, b = old[i1:i2], new[j1:j2]
        # Pair changed lines in order where they are alike; the rest are added or dropped.
        i = 0
        for y in b:
            best = next((k for k in range(i, len(a)) if _ratio(a[k], y) >= 0.5), None)
            if best is None:
                out.append({"op": "add", "new": y})
                continue
            out += [{"op": "drop", "old": x} for x in a[i:best]]
            out.append({"op": "change", "old": a[best], "new": y, "words": word_ops(a[best], y)})
            i = best + 1
        out += [{"op": "drop", "old": x} for x in a[i:]]
    return out


def align(old: list[Section], new: list[Section]) -> list[tuple[Section | None, Section | None, str]]:
    """Pairs (old, new, how) in the new version's order; a dropped section follows the last matched section before
    it in the old version."""
    pair: dict[int, tuple[int, str]] = {}          # new index -> (old index, how)
    used: set[int] = set()

    def take(test, how):
        for n in new:
            if n.index in pair:
                continue
            for o in old:
                if o.index not in used and test(o, n):
                    pair[n.index] = (o.index, how)
                    used.add(o.index)
                    break

    take(lambda o, n: o.body == n.body and (o.head != "") == (n.head != ""), "same text")
    take(lambda o, n: o.heading and o.heading == n.heading, "same heading")
    take(lambda o, n: o.number and o.number == n.number and _ratio(o.body, n.body) >= SAME_NUMBER, "same number")
    # Pass 4: the best remaining pair first.
    cands = sorted(((_ratio(o.body, n.body), o.index, n.index) for n in new if n.index not in pair
                    for o in old if o.index not in used), reverse=True)
    for r, oi, ni in cands:
        if r < SIMILAR:
            break
        if ni not in pair and oi not in used:
            pair[ni] = (oi, f"similar text ({r:.2f})")
            used.add(oi)
    out: list[tuple[Section | None, Section | None, str]] = []
    dropped = [o for o in old if o.index not in used]
    for n in new:
        if n.index in pair:
            oi, how = pair[n.index]
            # A dropped section is shown just before the first matched section that came after it.
            while dropped and dropped[0].index < oi:
                out.append((dropped.pop(0), None, ""))
            out.append((old[oi], n, how))
        else:
            out.append((None, n, ""))
    out += [(d, None, "") for d in dropped]
    return out


def _in_order(pairs: list[tuple[int, int]]) -> set[int]:
    """Old indices of the matched sections that kept their order: the longest increasing run, in the new order.
    The others moved."""
    seq = [o for o, _ in pairs]
    prev: dict[int, int | None] = {}
    import bisect
    tails: list[int] = []
    tail_ix: list[int] = []
    for i, v in enumerate(seq):
        k = bisect.bisect_left(tails, v)
        prev[i] = tail_ix[k - 1] if k else None
        if k == len(tails):
            tails.append(v)
            tail_ix.append(i)
        else:
            tails[k] = v
            tail_ix[k] = i
    keep, i = set(), tail_ix[-1] if tail_ix else None
    while i is not None:
        keep.add(seq[i])
        i = prev[i]
    return keep


@dataclass
class Comparison:
    old_name: str
    new_name: str
    rows: list[Row]
    old_text: str
    new_text: str

    def counts(self) -> dict[str, int]:
        c: dict[str, int] = {}
        for r in self.rows:
            c[r.kind] = c.get(r.kind, 0) + 1
        return c


def compare(old_text: str, new_text: str, old_name: str = "old", new_name: str = "new") -> Comparison:
    old, new = sections(old_text), sections(new_text)
    pairs = align(old, new)
    kept = _in_order([(o.index, n.index) for o, n, _ in pairs if o is not None and n is not None])
    rows = []
    for o, n, how in pairs:
        if o is None:
            rows.append(Row("added", None, n, [{"op": "add", "new": x} for x in n.lines]))
        elif n is None:
            rows.append(Row("dropped", o, None, [{"op": "drop", "old": x} for x in o.lines]))
        else:
            lines = _lines(o.lines, n.lines)
            same = o.body == n.body                 # a new number alone is not a change of text
            moved = o.index not in kept
            renumbered = o.number != n.number
            kind = "changed" if not same else "moved" if moved else "renumbered" if renumbered else "unchanged"
            r = Row(kind, o, n, lines, how)
            r.moved, r.renumbered = moved, renumbered
            rows.append(r)
    return Comparison(old_name, new_name, rows, old_text, new_text)


def rebuild(cmp: Comparison) -> str:
    """The second version's text, rebuilt from the first version's lines and the comparison alone: the gate's check
    that the comparison loses nothing."""
    out = []
    for r in cmp.rows:
        for x in r.lines:
            if x["op"] == "same":
                out.append(x["old"])
            elif x["op"] == "change":
                out.append(_apply(x["old"], x["words"]))
            elif x["op"] == "add":
                out.append(x["new"])
    return "\n".join(out)


def rebuild_old(cmp: Comparison) -> str:
    """The first version's text, rebuilt from the comparison alone: with `rebuild`, the check runs both ways."""
    out = []
    for r in sorted((r for r in cmp.rows if r.old is not None), key=lambda r: r.old.index):   # the first order
        for x in r.lines:
            if x["op"] in ("same", "drop"):
                out.append(x["old"])
            elif x["op"] == "change":
                out.append("".join(t for op, t in x["words"] if op in "=-"))
    return "\n".join(out)


def _apply(old: str, words: list[list]) -> str:
    """Line `old` with the word pieces applied; the removed pieces must be found in order, or this fails."""
    out, pos = [], 0
    joined = old
    for op, t in words:
        if op in "=-":
            if not joined.startswith(t, pos):
                raise ValueError("the comparison does not fit the first version's text")
            if op == "=":
                out.append(t)
            pos += len(t)
        else:
            out.append(t)
    if pos != len(joined):
        raise ValueError("the comparison leaves part of the first version's line unaccounted for")
    return "".join(out)


def normal_text(text: str) -> str:
    """The lines a comparison works on (blank lines dropped), joined: what `rebuild` must reproduce."""
    return "\n".join(line for line in text.splitlines() if line.strip())
