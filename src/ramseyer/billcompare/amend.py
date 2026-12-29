"""M13: an amendment applied to the bill it amends (docs/07-comparative-print.md, "Bill and amendment comparison").

The bill and the amendment are published bill XML: the bill as passed by one chamber (for example `eh`), the other
chamber's amendment to it (`eas`). Each amendment instruction gets a status:

- APPLIED: carried out exactly;
- NOT_FOUND: the place or the words it names are not in the bill;
- AMBIGUOUS: they occur more than once, or the place cannot be fixed to one provision;
- NOT_READ: a form this module does not carry out; the reason says which;
- TITLE: an amendment to the bill's title, which is not part of the text compared.

Nothing is guessed. An instruction that is not APPLIED leaves the bill as it was and is reported with its text.

Three forms are carried out:
1. whole-bill replacement ("Strike out all after the enacting clause and insert:");
2. structural changes by section, title or unit ("Strike section 2(c).", "In section 3, strike subsection (f) and
   insert the following:", "At the end, add the following:");
3. page-and-line changes ("On page 8, line 14, strike ... and insert ..."), placed with the page and line numbers
   of the printed bill (its PDF, read with the optional pdfplumber). The printed lines are aligned word by word with
   the bill's XML, and the struck words must occur exactly once in the named lines."""
from __future__ import annotations

import copy
import bisect
import difflib
import re
from dataclasses import dataclass, field
from pathlib import Path

from lxml import etree

APPLIED, NOT_FOUND, AMBIGUOUS, NOT_READ, TITLE = "APPLIED", "NOT_FOUND", "AMBIGUOUS", "NOT_READ", "TITLE"
EMPTY = "EMPTY"            # an empty instruction with an empty block, before a list numbered from (1): nothing to do
STRUCT_TAGS = {"division", "title", "subtitle", "part", "subpart", "chapter", "subchapter", "section", "subsection",
               "paragraph", "subparagraph", "clause", "subclause", "item", "subitem"}
PRIVATE = re.compile("[\ue000-\uf8ff]")         # GPO bracket glyphs ("striking \ue127 6 years \ue1bb")


@dataclass
class Step:
    n: int
    text: str                                      # the instruction as printed, phrases inline
    phrases: list[tuple[str, str]]                 # (deleted|added|quote, text), in order
    block: object | None                           # the <amendment-block>, if any
    status: str = NOT_READ
    reason: str = ""
    form: str = ""
    enum: str = ""                                 # the instruction's own number, "(1)", if it has one

    def as_dict(self) -> dict:
        return {"n": self.n, "instruction": self.text, "form": self.form, "status": self.status,
                "reason": self.reason, "has_block": self.block is not None}


def _plain(el) -> str:
    return " ".join(PRIVATE.sub("", "".join(el.itertext())).split())


def _instruction(el) -> tuple[str, str, list[tuple[str, str]]]:
    """(printed text, text with phrases as «k» placeholders, phrases). Phrases are the <deleted-phrase>,
    <added-phrase> and <quote> elements (a quote inside an added phrase belongs to that phrase)."""
    phrases: list[tuple[str, str]] = []
    parts: list[str] = []

    def walk(e, top=False):
        if not top:
            if e.tag in ("deleted-phrase", "added-phrase") or (e.tag == "quote" and not any(
                    a.tag in ("deleted-phrase", "added-phrase") for a in e.iterancestors())):
                kind = {"deleted-phrase": "deleted", "added-phrase": "added"}.get(e.tag, "quote")
                parts.append(f" «{len(phrases)}» ")
                phrases.append((kind, _phrase_text(e)))
                parts.append(e.tail or "")
                return
        parts.append(e.text or "" if e.tag != "enum" else "")
        for c in e:
            if isinstance(c.tag, str):
                walk(c)
            else:
                parts.append(c.tail or "")
        if not top:
            parts.append(e.tail or "")
    texts = [t for t in el if isinstance(t.tag, str) and t.tag == "text"] or [el]
    for t in texts:
        walk(t, top=True)
    keyed = " ".join(PRIVATE.sub("", "".join(parts)).split())
    return _plain(texts[0]) if len(texts) == 1 else _plain(el), keyed, phrases


def _phrase_text(e) -> str:
    """A phrase's words, with any nested quotation printed in marks, as the bill prints it."""
    out = [e.text or ""]
    for c in e:
        if isinstance(c.tag, str) and c.tag == "quote" and e.tag != "quote":
            out.append(_phrase_text(c))          # the quote is the phrase itself: no marks
        elif isinstance(c.tag, str) and c.tag == "quote":
            out.append("“" + _phrase_text(c) + "”")
        elif isinstance(c.tag, str):
            out.append(_phrase_text(c))
        out.append(c.tail or "")
    return " ".join(PRIVATE.sub("", "".join(out)).split())


def steps(eas_root) -> list[Step]:
    out: list[Step] = []
    for am in eas_root.iter("amendment"):
        if any(a.tag == "amendment" for a in am.iterancestors()):
            continue
        kids = [c for c in am if isinstance(c.tag, str)]
        i = 0
        while i < len(kids):
            c = kids[i]
            if c.tag == "amendment-instruction":
                printed, keyed, phrases = _instruction(c)
                block = kids[i + 1] if i + 1 < len(kids) and kids[i + 1].tag == "amendment-block" else None
                en = c.find("enum")
                out.append(Step(len(out) + 1, printed, phrases, block, form=keyed,
                                enum=(en.text or "").strip() if en is not None else ""))
                i += 2 if block is not None else 1
            elif c.tag == "amendment-block":
                out.append(Step(len(out) + 1, "", [], c, form=""))
                i += 1
            else:
                i += 1
    return out


# ---- the bill's body -------------------------------------------------------------------------------------------

def body_of(root):
    b = root.find(".//legis-body")
    if b is None:
        b = root.find(".//resolution-body")
    return b


INSERTED = "ramseyer-inserted"                   # marks inserted matter while warnings are worked out; removed after


def _block_units(block) -> list:
    """The provisions an amendment block inserts: its legis-body's children, or its own."""
    inner = block.find("legis-body")
    src = inner if inner is not None else block
    out = [copy.deepcopy(c) for c in src if isinstance(c.tag, str)]
    for u in out:
        u.set(INSERTED, "1")
    return out


def _enum(el) -> str:
    return (el.findtext("enum") or "").strip().rstrip(".").strip("()").replace(" ", "")


def _find(body, tag: str, enum: str, within=None) -> list:
    scope = within if within is not None else body
    return [e for e in scope.iter(tag) if e is not scope and _enum(e) == enum
            and not any(a.tag in ("quoted-block", "amendment-block") for a in e.iterancestors())]


def _locate(body, path: list[tuple[str, str]]):
    """The one element at a path such as [("section", "2"), ("subsection", "c")]; (element, None) or (None, why)."""
    cur = None
    for tag, enum in path:
        # Quoted matter (a Code subsection the bill inserts) is never the bill's own unit, at any step (review of #40).
        found = _find(body, tag, enum, cur)
        if not found:
            return None, f"{tag} {enum} is not in the bill"
        if len(found) > 1:
            return None, f"{tag} {enum} occurs {len(found)} times in the bill"
        cur = found[0]
    return cur, None


def _replace(el, new: list) -> None:
    parent = el.getparent()
    i = parent.index(el)
    tail = el.tail
    parent.remove(el)
    for k, n in enumerate(new):
        parent.insert(i + k, n)
    if new:
        new[-1].tail = tail


ORD = {"title": "title", "section": "section", "subtitle": "subtitle", "division": "division", "part": "part",
       "subsection": "subsection", "paragraph": "paragraph", "subparagraph": "subparagraph", "clause": "clause"}


def _cite(cite: str) -> list[tuple[str, str]] | None:
    """'section 2(c)' -> [("section","2"),("subsection","c")]; 'title IV' -> [("title","IV")]."""
    m = re.fullmatch(r"(section|title|subtitle|division|part) ([0-9A-Za-z\-]+)((?:\([0-9A-Za-z]+\))*)", cite.strip())
    if not m:
        return None
    path = [(m.group(1), m.group(2))]
    for k, sub in enumerate(re.findall(r"\(([0-9A-Za-z]+)\)", m.group(3))):
        path.append((["subsection", "paragraph", "subparagraph", "clause", "subclause"][k], sub))
    return path


def _section_words(body, st: Step, f: str) -> bool:
    """"In section 2(a)(2)(A), strike «0» [each place it appears] and insert «1»": the words changed within that
    provision of the bill (H.R. 5610, 111th; correction resolutions too)."""
    m = re.fullmatch(r"In (section [0-9A-Za-z\-]+(?:\([0-9A-Za-z]+\))*), strike «(\d+)»( each place (?:such term|it) "
                     r"appears)? and insert «(\d+)»\s*\.?", f)
    if not m:
        return False
    ph = [t for _, t in st.phrases]
    path = _cite(m.group(1))
    el, why = _locate(body, path) if path else (None, "the place is not read")
    if el is None:
        st.status, st.reason = (AMBIGUOUS if why and "times" in why else NOT_FOUND), why
        return True
    old, new = ph[int(m.group(2))], ph[int(m.group(4))]
    flat, pieces = _flat(el)
    hits = _find_in(flat, 0, len(flat), old)
    if not hits or (len(hits) > 1 and not m.group(3)):
        st.status, st.reason = ((NOT_FOUND, f"“{old}” is not in {m.group(1)}") if not hits else
                                (AMBIGUOUS, f"“{old}” occurs {len(hits)} times in {m.group(1)}"))
        return True
    spans = [(a, a + len(re.match(_pat(old), flat[a:]).group())) for a in sorted(hits, reverse=True)]
    if any(_piece(pieces, a, b) is None for a, b in spans):     # every place checked first: never half done
        st.status, st.reason = NOT_READ, "the words run across markup"
        return True
    for a, b in spans:
        _edit(pieces, a, b, new)
    st.status, st.reason = APPLIED, ""
    return True


def _structural(body, st: Step) -> bool:
    f = st.form.rstrip(".:").strip()
    f = re.sub(r"^\(\d+\)\s*", "", f)
    if _section_words(body, st, f):
        return True
    tc = re.fullmatch(r"Strike (title|subtitle|division) ([0-9A-Za-z\-]+) and (?:the )?corresponding table of contents"
                      r"(?: entries)?(?: on page \d+)?", f)
    if tc:
        # The provision, and the contents entries that point into it (H.R. 6523, 111th).
        path = _cite(f"{tc.group(1)} {tc.group(2)}")
        el, why = _locate(body, path) if path else (None, "the place is not read")
        if el is None:
            st.status, st.reason = (AMBIGUOUS if why and "times" in why else NOT_FOUND), why
            return True
        inside = {e.get("id") for e in el.iter() if isinstance(e.tag, str) and e.get("id")}
        entries = [t for t in body.iter("toc-entry") if t.get("idref") in inside]
        if not entries:
            st.status, st.reason = NOT_FOUND, "no contents entry points into it"
            return True
        _replace(el, [])
        for t in entries:
            t.getparent().remove(t)
        st.status = APPLIED
        return True
    af = re.fullmatch(r"Strike (section [0-9A-Za-z\-]+(?:\([0-9A-Za-z]+\))*) and all that follows and insert the "
                      r"following", f)
    if af:
        # The provision and everything after it in the bill (H.R. 6460, 110th).
        if st.block is None:
            st.status, st.reason = NOT_READ, "no matter to insert"
            return True
        path = _cite(af.group(1))
        el, why = _locate(body, path) if path else (None, "the place is not read")
        if el is None:
            st.status, st.reason = (AMBIGUOUS if why and "times" in why else NOT_FOUND), why
            return True
        parent = el.getparent()
        i = list(parent).index(el)
        drop = list(parent)[i:]
        up = parent
        while up is not None and up is not body:
            gp = up.getparent()
            if gp is None:
                break
            drop += list(gp)[list(gp).index(up) + 1:]
            up = gp
        for d in drop:
            d.getparent().remove(d)
        for k, u in enumerate(_block_units(st.block)):
            parent.insert(i + k, u)
        st.status = APPLIED
        return True
    m = re.fullmatch(r"Strike (sections|section|title|subtitle|division|part) (.+?)(?: of the bill)?"
                     r"( and insert the following)?", f)
    pre = None
    m2 = re.fullmatch(r"In (section [0-9A-Za-z\-]+(?:\([0-9A-Za-z]+\))*), strike (subsection|paragraph|subparagraph) "
                      r"\(([0-9A-Za-z]+)\)( and insert the following)?", f)
    if m2:
        pre = _cite(m2.group(1))
        targets = [pre + [(m2.group(2), m2.group(3))]]
        insert = bool(m2.group(4))
    elif m:
        kind = "section" if m.group(1) == "sections" else m.group(1)
        names = [x for x in re.split(r",\s*(?:and\s+)?|\s+and\s+", m.group(2)) if x]
        targets = []
        for nm in names:
            p = _cite(f"{kind} {nm}")
            if not p:
                return False
            targets.append(p)
        insert = bool(m.group(3))
    elif re.fullmatch(r"At the end,? add the following", f):
        if st.block is None:
            st.status, st.reason = NOT_READ, "no matter to add"
            return True
        units = _block_units(st.block)
        if units and all(u.tag in ("section", "title", "division") for u in units):
            for u in units:
                body.append(u)
            st.status = APPLIED
        else:
            st.status, st.reason = AMBIGUOUS, "“at the end” of what is not said, and the matter is not whole sections"
        return True
    else:
        return False
    if insert and (st.block is None or len(targets) != 1):
        st.status, st.reason = NOT_READ, "a strike-and-insert needs one target and the matter to insert"
        return True
    found = []
    for path in targets:
        el, why = _locate(body, path)
        if el is None:
            st.status, st.reason = (AMBIGUOUS if "times" in why else NOT_FOUND), why
            return True
        found.append(el)
    for el in found:
        _replace(el, _block_units(st.block) if insert else [])
    st.status = APPLIED
    return True


# ---- page and line ---------------------------------------------------------------------------------------------

def _norm(w: str) -> str:
    return re.sub(r"[^0-9a-z]", "", w.lower())


@dataclass
class Printed:
    """The printed bill's numbered lines: (page, line) -> its words; and the words in reading order."""
    words: list[tuple[str, int, int]] = field(default_factory=list)          # (normalized word, page, line)

    def on(self, page: int, lines: tuple[int, int]) -> list[int]:
        return [i for i, (_, p, ln) in enumerate(self.words) if p == page and lines[0] <= ln <= lines[1]]


def read_printed(pdf_path: Path) -> Printed:
    try:
        import pdfplumber
    except ImportError as e:
        raise ValueError("reading the printed bill needs pdfplumber: pip install 'ramseyer[answerkey]'") from e
    out = Printed()
    with pdfplumber.open(str(pdf_path)) as pdf:
        for idx, pg in enumerate(pdf.pages):
            # Words of one printed line, within a few points of each other: a line number can sit a little above
            # its text (H.R. 1207, 115th: "1" at 70 points, "SECTION 1." at 73).
            rows: dict[int, list] = {}
            last = None
            for w in sorted(pg.extract_words(), key=lambda w: w["top"]):
                if last is None or w["top"] - last > 4:
                    last = w["top"]
                rows.setdefault(round(last), []).append(w)
            page_no = idx + 1
            tops = sorted(rows)
            if tops:
                first = sorted(rows[tops[0]], key=lambda w: w["x0"])
                if len(first) == 1 and first[0]["text"].isdigit():
                    page_no = int(first[0]["text"])
            pending = None                              # a word broken at the end of the last line
            for top in tops:
                ws = sorted(rows[top], key=lambda w: w["x0"])
                if len(ws) < 2 or not ws[0]["text"].isdigit() or ws[0]["x0"] > 200:
                    continue
                ln = int(ws[0]["text"])
                toks = [w["text"] for w in ws[1:]]
                if pending is not None:
                    w0, p0, l0 = pending
                    out.words.append((w0 + _norm(toks[0]), p0, l0))
                    toks = toks[1:]
                    pending = None
                for k, t in enumerate(toks):
                    if k == len(toks) - 1 and t.endswith("-") and len(t) > 1:
                        pending = (_norm(t[:-1]), page_no, ln)
                    elif _norm(t):
                        out.words.append((_norm(t), page_no, ln))
            if pending is not None:
                out.words.append(pending)
                pending = None
    return out


def _in_head(el) -> bool:
    return el.tag in ("enum", "header") or any(a.tag in ("enum", "header") for a in el.iterancestors())


def _whole_provision(flat: str, pieces, s: int, dot: int) -> bool:
    """True when [s, dot] runs from a provision's number to the period ending its text: the period is in its
    text, not a number or heading, and nothing of that provision but closing marks follows it."""
    at = next(((s0, e0, el) for s0, e0, el, _ in pieces if s0 <= dot < e0), None)
    first = next((el for s0, e0, el, _ in pieces if e0 > s), None)
    if at is None or first is None or _in_head(at[2]) or first.tag != "enum":
        return False
    prov = first.getparent()
    if prov is None or prov.tag not in STRUCT_TAGS:
        return False
    if flat[dot + 1:at[1]].strip(" \u201d\u2019\"'.;"):
        return False                               # more words follow in the same text ("act. Then more.")
    return not any(s0 >= at[1] and (el is prov or any(x is prov for x in el.iterancestors()))
                   for s0, e0, el, _ in pieces)   # nor any sub-provision after it


def _flat(body):
    """The body's text as one string, with each piece's node: [(start, end, element, "text"|"tail")]. A space
    stands between elements, so words of adjoining elements never run together."""
    pieces, buf, pos = [], [], 0

    def add(s, el, attr):
        nonlocal pos
        if s:
            pieces.append((pos, pos + len(s), el, attr))
            buf.append(s)
            pos += len(s)

    def sep():
        nonlocal pos
        buf.append(" ")
        pos += 1

    def walk(e):
        sep()
        add(e.text, e, "text")
        for c in e:
            if isinstance(c.tag, str):
                walk(c)
            add(c.tail, c, "tail")
        sep()
    walk(body)
    return "".join(buf), pieces


def _tokens(flat: str):
    return [(m.start(), m.end(), _norm(m.group())) for m in re.finditer(r"\S+", flat) if _norm(m.group())]


def _inserted_at(pieces, pos: int) -> bool:
    o = _owner(pieces, pos)
    return o is not None and any(INSERTED in a.attrib for a in [o, *o.iterancestors()])


def _window(body, printed: Printed, page: int, lines: tuple[int, int]):
    flat, pieces = _flat(body)
    toks = _tokens(flat)
    want = printed.on(page, lines)
    if not want:
        return None, f"page {page}, line{'s' if lines[0] != lines[1] else ''} {lines[0]}" + (
            f"-{lines[1]}" if lines[0] != lines[1] else "") + " is not in the printed bill", flat, pieces, toks
    pw = [w for w, _, _ in printed.words]
    # Page and line numbers name the printed bill, so its words are aligned with the bill's own words only, not with
    # matter an earlier instruction inserted (H.R. 1233, 113th: the new paragraph (1) drew page 11, line 2 away).
    own = [k for k, t in enumerate(toks) if not _inserted_at(pieces, t[0])]
    xw = [toks[k][2] for k in own]
    # Aligned near the page named, not the whole print against the whole bill: that took minutes per instruction on
    # the largest bills (110th-112th). The pages around it are anchored by their longest run of words in common with
    # the bill, then aligned with the stretch of the bill around that anchor.
    near = [i for i, (_, p, _) in enumerate(printed.words) if page - 2 <= p <= page + 2]
    i0, i1 = near[0], near[-1] + 1
    sm = difflib.SequenceMatcher(None, pw[i0:i1], xw, autojunk=False)
    anchor = sm.find_longest_match(0, i1 - i0, 0, len(xw))
    span = 2 * (i1 - i0)
    j0 = max(0, anchor.b - anchor.a - span)
    j1 = min(len(xw), anchor.b + (i1 - i0 - anchor.a) + span)
    sm = difflib.SequenceMatcher(None, pw[i0:i1], xw[j0:j1], autojunk=False)
    m = {}
    for a, b, size in sm.get_matching_blocks():
        for k in range(size):
            m[i0 + a + k] = own[j0 + b + k]
    hit = [m[i] for i in want if i in m]
    # The matched words must cover one short passage of the bill: no longer than the printed lines plus two words
    # (a print has words the XML lacks, "SEC.", and glues a heading to its text, "DOLOR.—The"). Scattered matches
    # would stretch the window over other provisions (review of #40).
    if len(hit) * 2 < len(want) or hit[-1] - hit[0] + 1 > len(want) + 2:
        return None, "the printed lines do not match one passage of the bill's text", flat, pieces, toks
    lo, hi = hit[0], hit[-1]
    # The print sets two numbers as one word, "(B)(i)", where the bill has "(B)" and "(i)": a first printed word left
    # unmatched that the bill's words just before the window spell together belongs to the window (H.R. 5715, 110th).
    if want[0] not in m:
        for n in (2, 3):
            if lo - n >= 0 and "".join(t[2] for t in toks[lo - n:lo]) == pw[want[0]]:
                lo -= n
                break
    return (toks[lo][0], toks[hi][1], lo, hi), None, flat, pieces, toks


def _pat(phrase: str) -> str:
    """The phrase as a pattern: any spacing between words, and whole words only at its ends ("strike 2" must not
    match the 2 of "20")."""
    def word(w: str) -> str:
        # An apostrophe is straight in one and curly in the other ("agency's", H.R. 5715, 110th); double quotation
        # marks may be markup in the bill (<quote>27 years</quote>, H.R. 2944, 112th), so they may be absent.
        out = ""
        for ch in w:
            out += "[\u2019']" if ch in "'\u2019" else '[\u201c\u201d"]?' if ch in '"\u201c\u201d' else re.escape(ch)
        return out
    pat = r"\s+".join(word(w) for w in phrase.split())
    if re.match(r"\w", phrase):
        pat = r"(?<!\w)" + pat
    if re.search(r"\w$", phrase):
        pat += r"(?!\w)"
    if phrase.isupper() and len(phrase) > 1:
        # A heading is printed in capitals, and the amendment quotes it so ("strike SPECIALIST", H.R. 1207, 115th);
        # the bill's XML has it in ordinary case.
        pat = "(?i:" + pat + ")"
    return pat


def _find_in(flat: str, s: int, e: int, phrase: str) -> list[int]:
    """Where the phrase begins within [s, e). It may run on past e: words named on a line often end on the next
    ("line 14, strike lenders willing to make loans", the last words on line 15: H.R. 5715, 110th)."""
    return [s + m.start() for m in re.finditer(_pat(phrase), flat[s:]) if s + m.start() < e]


_ENDS: list = [None, None]          # [pieces, their end offsets]: the last pieces list looked up


def _piece(pieces, a: int, b: int):
    """The first piece of text holding a..b. Pieces lie in order without overlap, so it is the first piece that ends
    at or after b, if it begins at or before a (found by bisection: a scan per word made the largest bills take
    minutes per instruction)."""
    if _ENDS[0] is not pieces:
        _ENDS[0], _ENDS[1] = pieces, [e for _, e, _, _ in pieces]
    k = bisect.bisect_left(_ENDS[1], b)
    if k < len(pieces) and pieces[k][0] <= a:
        s, _, el, attr = pieces[k]
        return s, el, attr
    return None


def _edit(pieces, a: int, b: int, new: str) -> bool:
    p = _piece(pieces, a, b)
    if p is None:
        return False
    s, el, attr = p
    old = getattr(el, attr)
    i, j = a - s, b - s
    if not new:                                    # strike: no double space, no space before punctuation
        if i > 0 and old[i - 1] == " " and (j >= len(old) or old[j] in " ,.;:)"):
            i -= 1
    setattr(el, attr, old[:i] + new + old[j:])
    return True


def _tail_and_siblings(pieces, toks, a: int, b: int, new: str) -> bool:
    """Strike from `a`, inside one provision with no provisions under it, to `b`, the end of whole provisions that
    follow it at the same level ("strike the semicolon and all that follows through line 19 and insert a period",
    the semicolon ending paragraph (2) and the lines after it paragraph (3): H.R. 2056, 112th). The provision's
    words from `a` on are replaced by `new` and the following provisions removed. False, changing nothing, unless
    the struck matter is exactly that."""
    own = _owner(pieces, a)
    p = next((x for x in [own, *own.iterancestors()] if x.tag in STRUCT_TAGS), None) if own is not None else None
    if p is None or p.getparent() is None or any(c.tag in STRUCT_TAGS for c in p.iter() if c is not p):
        return False
    t_end = max((k for k, t in enumerate(toks) if t[1] <= b), default=None)
    pa, pe = _span(p, pieces, toks)
    if t_end is None or pe < 0 or pe >= t_end or toks[pe][1] <= a:
        return False
    run = _run(pieces, toks, pe + 1, t_end, tag=p.tag)
    if run is None or run[0] is not p.getparent() or run[1] != list(p.getparent()).index(p) + 1:
        return False
    parent, i, j = run
    gone = list(parent)[i:j + 1]
    if not _replace_span(pieces, a, toks[pe][1], new):
        return False
    for g in gone:
        parent.remove(g)
    return True


def _cut(pieces, a: int, b: int) -> bool:
    """Strike the text from a to b where it runs across markup (a number, a heading and opening words), all within
    one provision; a number or heading left with no text is removed. False, changing nothing, otherwise."""
    hit = [(s, e, el, attr) for s, e, el, attr in pieces if s < b and e > a]
    owners = [el if attr == "text" else el.getparent() for _, _, el, attr in hit]
    top = {next((x for x in [o, *o.iterancestors()] if x.tag in STRUCT_TAGS), None) for o in owners}
    if not hit or len(top) != 1 or None in top:
        return False
    for s, e, el, attr in sorted(hit, key=lambda h: -h[0]):
        old = getattr(el, attr) or ""
        i, j = max(a, s) - s, min(b, e) - s
        setattr(el, attr, old[:i] + old[j:])
    for el in {el for _, _, el, _ in hit}:
        # A number, a heading or inline markup (a quotation, a cross-reference) left with no words goes.
        if (el.tag in ("enum", "header", "quote", "external-xref", "internal-xref", "term")
                and not "".join(el.itertext()).strip() and not (el.tail or "").strip() and el.getparent() is not None):
            el.getparent().remove(el)
    return True


def _replace_span(pieces, a: int, b: int, new: str) -> bool:
    """Replace the words a..b with `new`, also where they run across inline markup within one provision ("strike
    “27 years” or “27-year period”", the bill quoting each with <quote>: H.R. 2944, 112th). The new words go where
    the struck ones began, in the run of text before them if there is one. False, changing nothing, otherwise."""
    if _edit(pieces, a, b, new):
        return True
    # Where the new words go: inside the run of text the struck words begin in, if they begin after its start
    # (the cut keeps that run's first part); else at the end of the run just before them, which the cut does not
    # touch. Either way the place is chosen before anything changes, so nothing is ever half done.
    inner = next(((s, el, attr) for s, e, el, attr in pieces if s < a < e), None)
    before = next(((s, e, el, attr) for s, e, el, attr in reversed(pieces) if e <= a), None)

    def prov(el, attr):
        o = el if attr == "text" else el.getparent()
        return next((x for x in [o, *o.iterancestors()] if x.tag in STRUCT_TAGS), None) if o is not None else None
    if before is not None:
        at = next(((el, attr) for s, e, el, attr in pieces if s <= a < e), None)
        bo = before[2] if before[3] == "text" else before[2].getparent()
        if at is None or _in_head(bo) or prov(before[2], before[3]) is not prov(*at):
            before = None                           # never into a heading, a number or another provision
    if inner is None and before is None:
        return False
    if not _cut(pieces, a, b):
        return False
    if inner is not None:
        s0, el, attr = inner
        cur = getattr(el, attr) or ""
        k = a - s0
    else:
        _, _, el, attr = before
        cur = getattr(el, attr) or ""
        k = len(cur)
    head, tail = cur[:k], cur[k:]
    gap = "" if not head or head.endswith((" ", "\n", "\t")) or new[:1] in ",.;:)" else " "
    setattr(el, attr, head + gap + new + tail)
    return True


PLACE = r"On page (\d+),? "
MARKS = {"the period": ".", "the comma": ",", "the semicolon": ";", "the colon": ":"}


def _words_block(block) -> str | None:
    """The words of a block that inserts words, not provisions: bare text, or one continuation-text."""
    t = _plain_block_text(block)
    if t is not None:
        return t
    kids = [c for c in block if isinstance(c.tag, str)]
    if len(kids) == 1 and kids[0].tag == "continuation-text":
        return " ".join("".join(kids[0].itertext()).split()) or None
    return None


def _plain_block_text(block) -> str | None:
    """The words of a block that holds words, not provisions (an amendment-block of bare text): its text, else None."""
    if block is None or any(isinstance(c.tag, str) for c in block):
        return None
    t = " ".join((block.text or "").split())
    return t or None


def _canon(st: Step) -> str:
    """The instruction in one standard wording, so one reader takes apart place, anchor, verb and matter (fourth
    round). Older bills write the same instruction many ways: a comma left out or put in ("line 3 strike", "after
    «0», insert"), "thru", "lines 17–19", "between lines 16 and 17", "strike «0» insert", the inserted words
    unquoted after a colon ("insert: first disbursed") or held in a block of bare text. Unquoted matter becomes a
    phrase of its own, cut from the instruction as written, before any of this rewriting (review of #43: "2019-2020"
    must not become "2019 through 2020"); the instruction's own words are not changed otherwise."""
    f = re.sub(r"^\(\d+\)\s*", "", st.form).strip()
    raw = re.search(r"\binsert(?: the following)?:\s*(.*)$", f)
    raw_words = None
    if raw and "«" not in raw.group(1):
        raw_words = raw.group(1).strip() or None
        f = f[:raw.start(1)].rstrip()
    f = re.sub(r"\bthru\b", "through", f)
    f = re.sub(r"(\d+)\s*[\u2013\u2014-]\s*(\d+)", r"\1 through \2", f)
    f = re.sub(r"\s+([,.;:])", r"\1", f)                      # "«0» ," -> "«0»,"
    f = re.sub(r"^On page (\d+),? line (\d+) through (?:line )?(\d+),? strike and insert", r"On page \1, strike lines \2 "
               r"through \3 and insert", f)
    f = re.sub(r"^On page (\d+),? line (\d+) through page (\d+),? line (\d+),? strike and insert", r"On page \1, strike "
               r"line \2 and all that follows through page \3, line \4, and insert", f)
    f = re.sub(r"^On page (\d+),? between lines (\d+) and \d+,? insert", r"On page \1, after line \2, insert", f)
    f = re.sub(r"^On page (\d+),? strike line (\d+) (?:through the end of|and all that follows through) line (\d+)\b",
               r"On page \1, strike lines \2 through \3", f)
    f = re.sub(r"^On page (\d+),? strike lines (\d+) through (\d+), and insert", r"On page \1, strike lines \2 through \3 "
               r"and insert", f)
    # place, then a comma, then the verb
    f = re.sub(r"^(On page \d+),? (lines? \d+(?: (?:and|through) (?:line )?\d+)?|after line \d+|beginning on line \d+),? "
               r"(?=strike|insert|after|before)", r"\1, \2, ", f)
    f = re.sub(r"\bstrike «(\d+)»,? insert\b", r"strike «\1» and insert", f)
    f = re.sub(r"\bstrike «(\d+)», and insert\b", r"strike «\1» and insert", f)
    f = re.sub(r"\binsert the following:? «", "insert «", f)
    f = re.sub(r"\binsert: ?«", "insert «", f)
    f = re.sub(r", (after|before) «(\d+)»,? insert «(\d+)»", r", insert «\3» \1 «\2»", f)
    f = re.sub(r", before (the period|the comma|the semicolon) insert «(\d+)»", r", insert «\2» before \1", f)
    # unquoted matter after "insert:" (or a block holding only words): a phrase of its own
    m = re.search(r"\binsert(?: the following)?:\s*(.*)$", f)
    if m and "«" not in m.group(1):
        words = raw_words or m.group(1).strip() or _plain_block_text(st.block)
        if words:
            st.phrases.append(("unquoted", words))
            k = len(st.phrases) - 1
            tail = f[:m.start()]
            mm = re.search(r", (after|before) «(\d+)»,? $", tail)
            f = (tail[:mm.start()] + f", insert «{k}» {mm.group(1)} «{mm.group(2)}»" if mm else tail + f"insert «{k}»")
    return f.rstrip(".").strip()


def _new_phrase(ph: dict, text: str) -> int:
    k = max(ph, default=-1) + 1
    ph[k] = text
    return k


def _pageline(body, st: Step, printed: Printed | None) -> bool:
    f = _canon(st) if st.form.lstrip("(0123456789) ").startswith("On page") else re.sub(r"^\(\d+\)\s*", "", st.form).strip()
    m = re.match(r"On page (\d+), (?:lines? (\d+)(?: (?:and|through) (?:line )?(\d+))?|after line (\d+)|beginning on "
                 r"line (\d+)), (.*)$", f)
    b = re.match(r"(?:Beginning on|On) page (\d+), strike line (\d+),? and all that follows through (the end|page "
                 r"(\d+),? line (\d+)),? and insert(?: the following)?:?$", f)
    fr = re.match(r"On page (\d+),? from line (\d+) through page (\d+),? line (\d+),? strike all and insert"
                  r"(?: the following)?:?$", f)
    ln = re.match(r"On page (\d+), strike lines? (\d+)(?: (?:and|through) (\d+))?(?: through page (\d+), line (\d+))?"
                  r"(?:,? and insert(?: the following)?:?)?\.?$", f)
    em = re.match(r"On page (\d+), strike line (\d+) and all that follows through the end of the matter following "
                  r"line (\d+),? and insert the following:?$", f)
    lw = re.match(r"On page (\d+), strike lines? (\d+)(?: (?:and|through) (\d+))? and insert «(\d+)»$", f)
    if not m and not b and not ln and not em and not fr and not lw:
        return False
    if printed is None:
        st.status, st.reason = NOT_READ, "needs the printed bill (its PDF) for page and line numbers"
        return True
    if lw:
        # Whole lines replaced by words, not provisions ("strike lines 5 and 6 and insert the following: «...»",
        # H.R. 1777, 110th): carried out when the lines' words are one run of text.
        if st.block is not None and _block_units(st.block):
            st.status, st.reason = NOT_READ, "inserts both words and provisions in place of the lines"
            return True
        pg, l1 = int(lw.group(1)), int(lw.group(2))
        win, why, flat, pieces, _ = _window(body, printed, pg, (l1, int(lw.group(3) or l1)))
        if win is None:
            st.status, st.reason = NOT_FOUND, why
            return True
        new = st.phrases[int(lw.group(4))][1]
        if not _replace_span(pieces, win[0], win[1], new):
            st.status, st.reason = NOT_READ, "the struck lines run across more than one provision"
        else:
            st.status = APPLIED
        return True
    if em:
        # "the end of the matter following line 6": through the end of the provision that line 6 leads into, the
        # quoted matter after it included (H.R. 1238, 115th).
        if st.block is None:
            st.status, st.reason = NOT_READ, "no matter to insert"
            return True
        pg = int(em.group(1))
        return _strike_lines(body, st, printed, pg, (int(em.group(2)), int(em.group(2))), (pg, int(em.group(3))),
                             contain=True)
    if fr:
        # "On page 10 from line 8 through page 11 line 1, strike all and insert:" (H.R. 1233, 113th).
        if st.block is None:
            st.status, st.reason = NOT_READ, "no matter to insert"
            return True
        return _strike_lines(body, st, printed, int(fr.group(1)), (int(fr.group(2)), int(fr.group(2))),
                             (int(fr.group(3)), int(fr.group(4))))
    if ln and st.block is not None and _words_block(st.block) is not None:
        # The lines are replaced by words the block holds as bare text or a continuation ("strike lines 10 and 11 and
        # insert the following:" and a <continuation-text>, H.R. 1383, 112th): carried out as words.
        pg, l1 = int(ln.group(1)), int(ln.group(2))
        if ln.group(4):
            st.status, st.reason = NOT_READ, "words in place of lines running onto another page: not carried out"
            return True
        win, why, flat, pieces, _ = _window(body, printed, pg, (l1, int(ln.group(3) or l1)))
        if win is None:
            st.status, st.reason = NOT_FOUND, why
            return True
        if not _replace_span(pieces, win[0], win[1], _words_block(st.block)):
            st.status, st.reason = NOT_READ, "the struck lines run across more than one provision"
        else:
            st.status = APPLIED
        return True
    if ln:
        if " and insert" in f and st.block is None:
            st.status, st.reason = NOT_READ, "no matter to insert"
            return True
        to = (int(ln.group(4)), int(ln.group(5))) if ln.group(4) else None
        return _strike_lines(body, st, printed, int(ln.group(1)), (int(ln.group(2)), int(ln.group(3) or ln.group(2))),
                             to)
    ph = {int(k): v for k, v in ((i, t) for i, (_, t) in enumerate(st.phrases))}
    if b:
        if b.group(3) == "the end":
            return _range_strike(body, st, printed, int(b.group(1)), int(b.group(2)), None)
        if st.block is None:
            st.status, st.reason = NOT_READ, "no matter to insert"
            return True
        return _strike_lines(body, st, printed, int(b.group(1)), (int(b.group(2)), int(b.group(2))),
                             (int(b.group(4)), int(b.group(5))))
    page = int(m.group(1))
    if m.group(4):                                  # after line N, insert the following: (block)
        return _insert_after_line(body, st, printed, page, int(m.group(4)))
    begins = m.group(5) is not None                 # "beginning on line 25": the words start there, may run on
    lines = (int(m.group(5)),) * 2 if begins else (int(m.group(2)), int(m.group(3) or m.group(2)))
    rest = m.group(6).rstrip(".:").strip()
    win, why, flat, pieces, toks = _window(body, printed, page, lines)
    if win is None:
        st.status, st.reason = NOT_FOUND, why
        return True
    s, e = win[0], win[1]
    # a mark named in words is the anchor ("insert «0» after the semicolon", "before the period")
    for name, mark in MARKS.items():
        if re.search(rf"\b(?:after|before|strike) {name}\b", rest):
            k = max(ph, default=-1) + 1
            ph[k] = mark
            rest = re.sub(rf"\b(after|before|strike) {name}\b", rf"\1 «{k}»", rest, count=1)
    rest = re.sub(r" and insert a period$", f" and insert «{_new_phrase(ph, '.')}»", rest)
    rest = re.sub(r"and all that follows (?:to|through) (?:the end period|the period at the end)\b",
                  "and all that follows through the end period", rest)
    rg = re.fullmatch(r"strike «(\d+)» and all that follows through (?:«(\d+)»(?: on line (\d+))?|(?:the end of )?line "
                      r"(\d+)|(the end period))(?: and insert «(\d+)»)?", rest)
    if rg:
        # From the first words through the last, both quoted; the first begins in the lines named, the last may lie
        # on a later line of the same page ("on line 17").
        x = ph[int(rg.group(1))]
        y = ph[int(rg.group(2))] if rg.group(2) else None
        new = ph[int(rg.group(6))] if rg.group(6) else ""
        e2 = e
        upto = rg.group(3) or rg.group(4)
        if upto:
            w2, why2, *_ = _window(body, printed, page, (int(upto), int(upto)))
            if w2 is None:
                st.status, st.reason = NOT_FOUND, why2
                return True
            e2 = w2[1]
        hits = _find_in(flat, s, e, x)
        if len(hits) != 1:
            st.status, st.reason = ((NOT_FOUND, f"“{x[:60]}” is not on page {page}, line {lines[0]}") if not hits else
                                    (AMBIGUOUS, f"“{x[:60]}” occurs {len(hits)} times there"))
            return True
        if rg.group(5):
            # "to the end period": through the period that ends the words of the provision the first words are in
            # (H.R. 5834, 110th).
            pc = _piece(pieces, hits[0], hits[0] + 1)
            run_end = pc[0] + len(getattr(pc[1], pc[2]) or "") if pc else None
            last = flat[:run_end].rstrip() if run_end else ""
            if not last.endswith("."):
                st.status, st.reason = NOT_FOUND, "the words do not end with a period there"
                return True
            ends, y = [len(last)], "the end period"
        elif y is None:
            # "through line 19": to the end of that line's words (H.R. 2056, 112th)
            ends = [e2] if e2 > hits[0] else []
            y = f"line {upto}"
        else:
            ends = [a + len(re.match(_pat(y), flat[a:]).group()) for a in _find_in(flat, hits[0], e2, y)]
        if not ends:
            st.status, st.reason = NOT_FOUND, f"“{y[:60]}” does not follow “{x[:40]}” there"
            return True
        if len(ends) > 1:
            st.status, st.reason = AMBIGUOUS, f"“{y[:60]}” occurs {len(ends)} times after “{x[:40]}” there"
            return True
        if _replace_span(pieces, hits[0], ends[0], new):
            st.status = APPLIED
        elif _tail_and_siblings(pieces, toks, hits[0], ends[0], new):
            st.status = APPLIED
        else:
            st.status, st.reason = NOT_READ, "the words run across more than one provision"
        return True
    if begins:
        sm = re.fullmatch(r"strik(?:e|ing) «(\d+)»", rest)
        if not sm:
            st.status, st.reason = NOT_READ, "a page-and-line form not carried out: " + rest[:80]
            return True
        anchor = ph[int(sm.group(1))]
        hits = [a for a in _find_in(flat, s, len(flat), anchor) if a <= e]
        if len(hits) != 1:
            st.status, st.reason = ((NOT_FOUND, f"“{anchor[:60]}” does not begin on page {page}, line {lines[0]}")
                                    if not hits else (AMBIGUOUS, f"“{anchor[:60]}” begins {len(hits)} times there"))
            return True
        end = hits[0] + len(re.match(_pat(anchor), flat[hits[0]:]).group())
        if not _edit(pieces, hits[0], end, ""):
            st.status, st.reason = NOT_READ, "the words run across markup"
        else:
            st.status = APPLIED
        return True
    if re.fullmatch(r"strike everything up to the first period", rest):
        # From the first printed word of the lines up to the first period after it, the period kept (H.R. 1233,
        # 113th): carried out only when those words are one run of text.
        dot = flat.find(".", s)
        if dot < 0 or dot > e:
            st.status, st.reason = NOT_FOUND, f"no period on page {page}, lines {lines[0]}-{lines[1]}"
            return True
        # A number or a heading in the struck span makes "the first period" uncertain: the print ends a heading with
        # a period ("IN GENERAL.—") that the bill's text does not have, and a number can hold one ("3."). Carried
        # out then only when the span is one whole provision, from its number to the period that ends it, as in
        # H.R. 1233; otherwise not (review of #42).
        if any(_in_head(el) for s0, e0, el, _ in pieces if s0 < dot and e0 > s) and not _whole_provision(flat, pieces, s, dot):
            st.status, st.reason = AMBIGUOUS, ("a number or heading lies before the first period: which period is "
                                               "meant is not certain")
            return True
        if not _cut(pieces, s, dot):
            st.status, st.reason = NOT_READ, "the words run across more than one provision"
        else:
            st.status = APPLIED
        return True
    bare = re.fullmatch(r"(insert(?:ing)?:? «\d+» (?:after|before)) ([^«»\s]+?)\.?", rest)
    if bare:
        # The anchor word printed without phrase markup ("insert shall after heads.", H.R. 366, 115th).
        k = max(ph, default=-1) + 1
        ph[k] = bare.group(2)
        rest = f"{bare.group(1)} «{k}»"
    ops = [
        (r"strik(?:e|ing) «(\d+)»(?: each place it appears)? and insert(?:ing)?:? «(\d+)»", "replace"),
        (r"strik(?:e|ing) «(\d+)»", "strike"),
        (r"insert(?:ing)?:? «(\d+)» after «(\d+)»", "after"),
        (r"insert(?:ing)?:? «(\d+)» before «(\d+)»", "before"),
    ]
    for pat, op in ops:
        mm = re.fullmatch(pat, rest)
        if not mm:
            continue
        x, y = ph[int(mm.group(1))], ph[int(mm.group(2))] if mm.lastindex and mm.lastindex > 1 else ""
        anchor = x if op in ("replace", "strike") else y
        new = y if op == "replace" else "" if op == "strike" else x
        hits = _find_in(flat, s, e, anchor)
        if "each place it appears" in rest and op == "replace" and hits:
            spans = [(a, a + len(re.match(_pat(anchor), flat[a:]).group())) for a in sorted(hits, reverse=True)]
            # Every place is checked before any is changed: never half done.
            if any(_piece(pieces, a, end) is None for a, end in spans):
                st.status, st.reason = NOT_READ, "the words run across markup"
                return True
            for a, end in spans:
                _edit(pieces, a, end, new)
            st.status = APPLIED
            return True
        if not hits:
            st.status, st.reason = NOT_FOUND, f"“{anchor}” is not on page {page}, line {lines[0]}" + (
                f"-{lines[1]}" if lines[1] != lines[0] else "")
            return True
        if len(hits) > 1:
            st.status, st.reason = AMBIGUOUS, f"“{anchor}” occurs {len(hits)} times there"
            return True
        a = hits[0]
        end = a + len(re.match(_pat(anchor), flat[a:]).group())
        if op == "after":
            gap = "" if new[:1] in ",.;:)" else " "
            ok = _edit(pieces, end, end, gap + new)
        elif op == "before":
            ok = _edit(pieces, a, a, new + " ")
        else:
            ok = _replace_span(pieces, a, end, new)
        if not ok:
            st.status, st.reason = NOT_READ, "the words run across markup"
        else:
            st.status = APPLIED
        return True
    if re.fullmatch(r"strik(?:e|ing) «\d+» and insert", rest) and st.block is not None:
        st.status, st.reason = NOT_READ, ("strikes words and inserts whole provisions in their place: where the "
                                          "provisions end is not stated")
    elif re.match(r"strike \S+ to end of line", rest):
        st.status, st.reason = NOT_READ, "strikes from a word to the end of a line: not carried out"
    else:
        st.status, st.reason = NOT_READ, "a page-and-line form not carried out: " + rest[:80]
    return True


def _owner(pieces, pos: int):
    p = _piece(pieces, pos, pos)
    if p is None:
        return None
    _, el, attr = p
    return el if attr == "text" else el.getparent()


_OWNERS: list = [None, None, None]  # [pieces, toks, each word's owning element]: the last pair looked up


def _span(el, pieces, toks) -> tuple[int, int]:
    if _OWNERS[0] is not pieces or _OWNERS[1] is not toks:
        _OWNERS[:] = [pieces, toks, [_owner(pieces, t[0]) for t in toks]]
    ids = {id(x) for x in el.iter()}
    mine = [i for i, o in enumerate(_OWNERS[2]) if o is not None and id(o) in ids]
    return (min(mine), max(mine)) if mine else (-1, -1)


def _quoted_after(el, pieces, toks, last: int, end: int) -> bool:
    """Every word of `el` after word `last` is quoted matter: "the matter following line Y" is the quotation the
    line leads into, never more of the provision's own text (review of #41)."""
    for k in range(last + 1, end + 1):
        o = _owner(pieces, toks[k][0])
        if o is None or not any(a.tag in ("quoted-block", "after-quoted-block") for a in [o, *o.iterancestors()]):
            return False
    return True


def _run(pieces, toks, first: int, last: int, contain: bool = False, tag: str | None = None):
    """The run of whole sibling provisions that covers exactly the bill's words first..last: (parent, i, j), or None.
    With `contain`, the run ends with the provision that holds word `last`, and quoted matter right after it goes
    too ("the end of the matter following line 6"). With `tag`, the run must start with that kind of provision (the
    kind the block inserts), so (b) is replaced by (b), not its header and text by a new (b) inside it; otherwise
    the lowest run is taken."""
    found = []
    el = _owner(pieces, toks[first][0])
    while el is not None and el.getparent() is not None:
        if _span(el, pieces, toks)[0] == first:
            sibs = list(el.getparent())
            i = sibs.index(el)
            for j in range(i, len(sibs)):
                if not isinstance(sibs[j].tag, str):
                    continue
                a, end = _span(sibs[j], pieces, toks)
                if end == last or (contain and end > last and a <= last and _quoted_after(sibs[j], pieces, toks,
                                                                                            last, end)):
                    while contain and j + 1 < len(sibs) and sibs[j + 1].tag == "quoted-block":
                        j += 1
                    found.append((el.getparent(), i, j))
                    break
                if end > last:
                    break
        el = el.getparent()
    if tag is not None and any(list(f[0])[f[1]].tag == tag for f in found):
        found = [f for f in found if list(f[0])[f[1]].tag == tag]
    return found[0] if found else None


HEAD = {"enum", "header", "text"}


def _head_run(pieces, toks, first: int, last: int):
    """Whole sibling provisions from word `first`, then the head (number, heading, opening words) of the next one,
    ending at word `last`, its own sub-provisions left after: (parent, i, j), with sibling j the one whose head
    ends there; or None."""
    el = _owner(pieces, toks[first][0])
    while el is not None and el.getparent() is not None:
        if _span(el, pieces, toks)[0] == first:
            sibs = [c for c in el.getparent()]
            i = sibs.index(el)
            for j in range(i, len(sibs)):
                x = sibs[j]
                if not isinstance(x.tag, str):
                    continue
                kids = [c for c in x if isinstance(c.tag, str)]
                head = [c for c in kids if c.tag in HEAD]
                rest = [c for c in kids if c.tag not in HEAD]
                if head and rest and kids[:len(head)] == head and _span(head[-1], pieces, toks)[1] == last:
                    return el.getparent(), i, j
                if _span(x, pieces, toks)[1] >= last:
                    break
        el = el.getparent()
    return None


def _strike_lines(body, st: Step, printed, page: int, lines: tuple[int, int], to=None, contain=False) -> bool:
    """Strike whole printed lines (lines on `page`, or from lines[0] through `to` = (page, line)), and insert the
    block if there is one. Carried out only when the struck lines are exactly whole provisions."""
    win, why, flat, pieces, toks = _window(body, printed, page, (lines[0], lines[0] if to else lines[1]))
    if win is None:
        st.status, st.reason = NOT_FOUND, why
        return True
    first, last = win[2], win[3]
    if to is not None:
        w2, why2, *_ = _window(body, printed, to[0], (to[1], to[1]))
        if w2 is None:
            st.status, st.reason = NOT_FOUND, why2
            return True
        last = w2[3]
    units0 = _block_units(st.block) if st.block is not None else []
    run = _run(pieces, toks, first, last, contain, units0[0].tag if units0 else None)
    if run is None and units0 and not contain:
        # The lines end with the head of a provision whose sub-provisions stay, and the block ends with that
        # provision, same kind and number, holding a new head and the sub-provisions to put first (H.R. 1233, 113th:
        # page 10, line 8 through page 11, line 1 strikes (a), (b) and "(c) Definitions.—In this section:"; the block
        # is (a), (b) and (c) with its new paragraph (1)).
        hr = _head_run(pieces, toks, first, last)
        if hr is not None:
            parent, i, j = hr
            x, u = list(parent)[j], units0[-1]
            if u.tag == x.tag and _enum(u) == _enum(x):
                for d in list(parent)[i:j]:
                    parent.remove(d)
                for k, v in enumerate(units0[:-1]):
                    parent.insert(i + k, v)
                for c in [c for c in x if isinstance(c.tag, str) and c.tag in HEAD]:
                    x.remove(c)
                new_head = [c for c in u if isinstance(c.tag, str) and c.tag in HEAD]
                new_subs = [c for c in u if isinstance(c.tag, str) and c.tag not in HEAD]
                for k, c in enumerate(new_head + new_subs):
                    c.set(INSERTED, "1")
                    x.insert(k, c)
                st.status = APPLIED
                return True
    if run is None:
        st.status, st.reason = AMBIGUOUS, "the struck lines are not whole provisions"
        return True
    parent, i, j = run
    units = _block_units(st.block) if st.block is not None else []
    inside_quote = parent.tag == "quoted-block" or any(a.tag == "quoted-block" for a in parent.iterancestors())
    if inside_quote and len(units) == 1 and units[0].tag == "quoted-block":
        # The struck lines are inside quoted matter and the block quotes its replacement again: the replacement is
        # what the quotation holds, not a second quotation (H.R. 770, 115th).
        units = [c for c in units[0] if isinstance(c.tag, str)]
        for u in units:
            u.set(INSERTED, "1")
    for d in list(parent)[i:j + 1]:
        parent.remove(d)
    for k, u in enumerate(units):
        parent.insert(i + k, u)
    st.status = APPLIED
    return True


def _follows(a: str, b: str) -> bool:
    """b is the number after a: 2 then 3, (b) then (c), (B) then (C)."""
    if a.isdigit() and b.isdigit():
        return int(b) == int(a) + 1
    return len(a) == len(b) == 1 and a.isalpha() and b.isalpha() and ord(b) == ord(a) + 1


def _insert_after_line(body, st: Step, printed, page: int, line: int) -> bool:
    if st.block is None:
        st.status, st.reason = NOT_READ, "no matter to insert"
        return True
    units = _block_units(st.block)
    win, why, flat, pieces, toks = _window(body, printed, page, (line, line))
    if win is None:
        st.status, st.reason = NOT_FOUND, why
        return True
    last = win[3]
    el = _owner(pieces, toks[last][0])
    while el is not None and not (el.tag == units[0].tag and _span(el, pieces, toks)[1] == last):
        el = el.getparent()
    if el is None:
        # No provision of the inserted kind ends there; one that does end there and is numbered just before the
        # inserted one is where it goes ((b) ends at line 16 and the block inserts (c): H.R. 2229, 115th). The
        # numbering is the evidence; without it nothing is placed. Numbers in digits name sections and paragraphs
        # alike, so for them the kind must match too (review of #41).
        el = _owner(pieces, toks[last][0])
        while el is not None and not (_span(el, pieces, toks)[1] == last and _follows(_enum(el), _enum(units[0]))
                                      and (el.tag == units[0].tag or not _enum(el).isdigit())):
            el = el.getparent()
    if el is None:
        st.status, st.reason = AMBIGUOUS, f"no {units[0].tag} ends at page {page}, line {line}"
        return True
    parent, i = el.getparent(), el.getparent().index(el)
    for k, u in enumerate(units):
        parent.insert(i + 1 + k, u)
    st.status = APPLIED
    return True


def _range_strike(body, st: Step, printed, page: int, line: int, through) -> bool:
    if st.block is None:
        st.status, st.reason = NOT_READ, "no matter to insert"
        return True
    units = _block_units(st.block)
    win, why, flat, pieces, toks = _window(body, printed, page, (line, line))
    if win is None:
        st.status, st.reason = NOT_FOUND, why
        return True
    first = win[2]
    el = _owner(pieces, toks[first][0])
    while el is not None and not (el.tag == units[0].tag and _span(el, pieces, toks)[0] == first):
        el = el.getparent()
    if el is None:
        st.status, st.reason = AMBIGUOUS, f"no {units[0].tag} begins at page {page}, line {line}"
        return True
    parent = el.getparent()
    sibs = list(parent)
    i = sibs.index(el)
    if through is None:
        drop = sibs[i:]
        # through the end of the bill: later provisions of the enclosing units go too
        up = parent
        while up is not None and up is not body.getparent() and up is not body:
            gp = up.getparent()
            if gp is None:
                break
            drop += list(gp)[list(gp).index(up) + 1:]
            up = gp
    else:
        w2, why2, *_ = _window(body, printed, through[0], (through[1], through[1]))
        if w2 is None:
            st.status, st.reason = NOT_FOUND, why2
            return True
        endk = w2[3]
        j = next((k for k in range(i, len(sibs)) if _span(sibs[k], pieces, toks)[1] == endk), None)
        if j is None:
            st.status, st.reason = AMBIGUOUS, f"the struck matter does not end with a whole {units[0].tag}"
            return True
        drop = sibs[i:j + 1]
    for d in drop:
        d.getparent().remove(d)
    for k, u in enumerate(units):
        parent.insert(i + k, u)
    st.status = APPLIED
    return True


# ---- apply -----------------------------------------------------------------------------------------------------

@dataclass
class Result:
    root: object
    steps: list[Step]
    warnings: list[dict] = field(default_factory=list)

    def counts(self) -> dict[str, int]:
        c: dict[str, int] = {}
        for s in self.steps:
            c[s.status] = c.get(s.status, 0) + 1
        return c

    @property
    def all_applied(self) -> bool:
        return all(s.status in (APPLIED, TITLE, EMPTY) for s in self.steps) and any(s.status != EMPTY for s in self.steps)


def whole_substitute_reported(reported_root) -> bool:
    """The Senate-reported bill (`rs`) shows its committee amendment struck all after the enacting clause: the action
    says so and every top-level provision is marked deleted (the House text) or added (the committee's).
    Then "the matter proposed to be inserted" is the whole of the bill's text (H.R. 4007 and H.R. 4194, 113th)."""
    if reported_root is None:
        return False
    said = any(re.search(r"Strike out all after the enacting clause", _plain(e))
               for e in reported_root.iter("action-instruction"))
    # The House text and the committee's text are two bodies: every provision of one is marked deleted, of the
    # other added.
    bodies = sorted("/".join(sorted({c.get("changed") or "" for c in b if isinstance(c.tag, str)}))
                    for b in reported_root.iter("legis-body"))
    return said and bodies == ["added", "deleted"]


def apply(bill_root, amendment_root, printed: Printed | None = None, reported=None) -> Result:
    """`reported` is the Senate-reported bill (`rs`), needed only for "in lieu of the matter proposed to be
    inserted", where the matter is the committee amendment's."""
    root = copy.deepcopy(bill_root)
    body = body_of(root)
    out = steps(amendment_root)
    for k, st in enumerate(out):
        f = st.form
        if not f.strip():
            # An empty instruction whose block is empty too, with the next instruction numbered (1), is a blank pair
            # left before the numbered list (H.R. 5715, 110th): nothing was dropped from the list. Any other empty
            # instruction may have lost its words, and stays NOT_READ.
            nxt = out[k + 1] if k + 1 < len(out) else None
            blank = st.block is None or (not (st.block.text or "").strip() and len(st.block) == 0)
            if blank and nxt is not None and (nxt.enum == "(1)" or re.match(r"\(1\)\s", nxt.form)):
                st.status, st.reason = EMPTY, "an empty instruction and an empty block before the numbered list"
            else:
                st.status, st.reason = NOT_READ, "the instruction has no text"
            continue
        lieu = re.fullmatch(r"(\(\d+\)\s*)?In lieu of (?:the )?matter proposed to be inserted,? insert the following:?",
                            f.strip(), re.I)
        if lieu and not whole_substitute_reported(reported):
            st.status, st.reason = NOT_READ, ("replaces the matter a committee amendment proposed to insert: needs the "
                                              "Senate-reported bill showing that matter was the whole text")
            continue
        if lieu or re.search(r"\ball after the (enacting|resolving) clause\b|\ball after the first word\b", f, re.I):
            if st.block is None:
                st.status, st.reason = NOT_READ, "no replacement text"
                continue
            keep = None
            first = next((c for c in body if isinstance(c.tag, str)), None)
            opening = (first is not None and first.tag == "section" and not (first.findtext("enum") or "").strip()
                       and first.find("header") is None and first.find("text") is not None
                       and list(first).index(first.find("text")) <= 1)
            if re.search(r"\ball after the first word\b", f, re.I) and opening:
                # The body opens with an undesignated section's words ("That the following sums ..."): the first
                # word stays, as that section's text, and the rest is replaced (H.J. Res. 76, 113th). A body that
                # opens with a numbered section does not print the first word ("That") at all, so all of it is
                # replaced (H.R. 1319, 117th; H.R. 1, 119th).
                words = "".join(first.find("text").itertext()).split()
                if not words:
                    st.status, st.reason = AMBIGUOUS, "the bill's opening section has no words"
                    continue
                keep = etree.Element("section", {k: v for k, v in first.attrib.items()})
                if first.find("enum") is not None:
                    etree.SubElement(keep, "enum")
                etree.SubElement(keep, "text").text = words[0]
            for c in list(body):
                body.remove(c)
            if keep is not None:
                body.append(keep)
            for u in _block_units(st.block):
                body.append(u)
            st.status = APPLIED
            continue
        if re.match(r"(\(\d+\)\s*)?Amend the title", f, re.I):
            st.status, st.reason = TITLE, "amends the bill's title, which is not part of the text compared"
            continue
        if re.search(r"\bpage \d+\b", f):
            if _pageline(body, st, printed):
                continue
        if _structural(body, st):
            continue
        st.status, st.reason = NOT_READ, "a form not carried out"
    before = {w["key"] for w in conforming(bill_root)}
    warns = [w for w in conforming(root) if w["key"] not in before]
    for e in root.iter():
        if isinstance(e.tag, str) and INSERTED in e.attrib:
            del e.attrib[INSERTED]
    return Result(root, out, warns)


# ---- conforming changes ------------------------------------------------------------------------------------------
# An amendment that strikes, inserts or redesignates leaves other text to conform: the table of contents, section
# numbers, references within the bill. The enrolling clerk makes those changes (H.R. 589, 115th: "Strike title IV."
# and title IV's contents entries went too; H.R. 5334, 119th: the section left after the strike was renumbered). The
# amendment's text does not say how, so they are never made here; each is reported as a warning naming the lines.
# Only warnings the amendment caused are reported: one already true of the bill before is not the amendment's.

def _own(el) -> bool:
    return not any(a.tag in ("quoted-block", "amendment-block") for a in el.iterancestors())


def _inserted(el) -> bool:
    """Matter an amendment inserted. Its own table of contents and numbering are the amendment's drafting, not
    something left to conform."""
    return el.get(INSERTED) is not None or any(a.get(INSERTED) is not None for a in el.iterancestors())


def _header_line(el) -> str:
    enum = (el.findtext("enum") or "").strip()
    head = PRIVATE.sub("", "".join(el.find("header").itertext())).strip() if el.find("header") is not None else ""
    return " ".join(x for x in (("SEC." if el.tag == "section" else el.tag.upper()), enum, head) if x)


def _int(enum: str) -> int | None:
    e = enum.strip().rstrip(".")
    return int(e) if e.isdigit() else None


def conforming(root) -> list[dict]:
    """Conforming changes a reader would expect to have been made: [{key, kind, message, lines}]. `lines` is the
    text of the lines the warning is about, as rendered."""
    body = body_of(root)
    if body is None:
        return []
    out = []
    ids = {e.get("id") for e in root.iter() if isinstance(e.tag, str) and e.get("id") and _own(e)}
    listed = set()
    for toc in (t for t in body.iter("toc") if _own(t) and not _inserted(t)):
        for ent in toc.iter("toc-entry"):
            ref = ent.get("idref")
            listed.add(ref)
            text = PRIVATE.sub("", "".join(ent.itertext())).strip()
            if ref and ref not in ids:
                out.append({"key": ("toc-stale", ref), "kind": "table of contents",
                            "message": f"the table of contents still lists “{text}”, which is no longer in the bill",
                            "lines": [text]})
    if listed:
        for el in body.iter("section", "title", "subtitle", "division"):
            if _own(el) and el.get("id") and el.get("id") not in listed and el.getparent() is not None \
                    and el.find("header") is not None and not any(a.tag == "toc" for a in el.iterancestors()):
                line = _header_line(el)
                out.append({"key": ("toc-missing", el.get("id")), "kind": "table of contents",
                            "message": f"the table of contents does not list “{line}”", "lines": [line]})
    # Section numbers within each container (the bill, a division, a title...) run on from where they start.
    for cont in [body] + [e for e in body.iter("division", "title", "subtitle", "part") if _own(e)]:
        secs = [c for c in cont if c.tag == "section"]
        nums = [_int(_enum(c)) for c in secs]
        if not secs or any(n is None for n in nums) or all(_inserted(c) for c in secs):
            continue
        start = 1 if cont is body or cont.tag == "division" else None
        expect = start if start is not None else nums[0]
        for c, n in zip(secs, nums):
            if n != expect:
                line = _header_line(c)
                where = "the bill" if cont is body else f"{cont.tag} {_enum(cont)}"
                out.append({"key": ("number", cont.get("id") or cont.tag, c.get("id") or line), "kind": "numbering",
                            "message": f"“{line}” in {where}: sections are no longer numbered in order "
                                       f"(section {expect} expected here)", "lines": [line]})
            expect = n + 1
    # References to this Act's sections that are no longer there.
    have = {_enum(c) for c in body.iter("section") if _own(c)}
    for t in (x for x in body.iter("text") if _own(x) and not _inserted(x)):
        txt = "".join(t.itertext())
        for m in re.finditer(r"\bsection (\d+[A-Z]?)(?:\([0-9a-zA-Z]+\))* of this (?:Act|division)", txt, re.I):
            if m.group(1) not in have:
                out.append({"key": ("ref", m.group(0), txt[:80]), "kind": "reference",
                            "message": f"“{m.group(0)}”: there is no section {m.group(1)} now", "lines": []})
    return out


def needs_print(amendment_root) -> bool:
    return any(re.search(r"\bpage \d+\b", s.form) for s in steps(amendment_root))


# ---- correction resolutions --------------------------------------------------------------------------------------
# A concurrent resolution can direct the enrolling clerk to correct the enrollment after both chambers passed the
# bill ("In section 1207, strike “May 31, 2019” each place such term appears and insert “June 14, 2019”", H. Con.
# Res. 45, 116th). Its instructions are carried out the same way as an amendment's; any it does not read stay
# NOT_READ, and the difference they would explain stays unexplained.

def correction_steps(conres_root) -> list[Step]:
    body = body_of(conres_root)
    out: list[Step] = []
    if body is None:
        return out
    for sec in body:
        if not isinstance(sec.tag, str):
            continue
        paras = [p for p in sec if isinstance(p.tag, str) and p.tag == "paragraph"]
        units = paras or [sec]
        for u in units:
            printed, keyed, phrases = _instruction(u)
            keyed = re.sub(r"^That,? in the enrollment of .*?shall make the following corrections?(?: to)?:?\s*",
                           "", keyed)
            block = next((c for c in u if isinstance(c.tag, str) and c.tag == "quoted-block"), None)
            out.append(Step(len(out) + 1, printed, phrases, block, form=keyed))
    return out


def apply_corrections(root, conres_root) -> list[Step]:
    """Carry out a correction resolution's instructions on `root` (the bill as amended), in place."""
    body = body_of(root)
    out = correction_steps(conres_root)
    for st in out:
        f = re.sub(r"^\(\d+\)\s*", "", st.form).strip()
        ph = [t for _, t in st.phrases]
        if _section_words(body, st, f):
            continue
        if re.match(r"At the end, add the following", f) and st.block is not None:
            units = _block_units(st.block)
            if units and all(u.tag in ("section", "title", "division") for u in units):
                for u in units:
                    body.append(u)
                st.status = APPLIED
                if "conform the table of contents" in f:
                    st.reason = "the table of contents is to be conformed too: not done (a conforming change)"
            else:
                st.status, st.reason = AMBIGUOUS, "“at the end” of what is not said, and the matter is not whole sections"
            continue
        if re.match(r"(?:to )?the title\b|Amend the title\b", f) or re.search(r"\bthe title of the (?:bill|Act)\b", f):
            st.status, st.reason = TITLE, "corrects the bill's title, which is not part of the text compared"
            continue
        if re.match(r"Page \d+", f):
            st.status, st.reason = NOT_READ, "names pages and lines of the enrolled print"
            continue
        st.status, st.reason = NOT_READ, "a correction form not carried out"
    for e in root.iter():
        if isinstance(e.tag, str) and INSERTED in e.attrib:
            del e.attrib[INSERTED]
    return out
