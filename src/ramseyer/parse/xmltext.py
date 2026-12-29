"""Published bill XML (GPO bill DTD) -> the plain text a staffer would paste, plus an independent count.

`render` emits one line per heading or enumerated unit, inline <quote> as curly quotes (single quotes
inside quoted blocks), and each paragraph of a <quoted-block> opened with “ and the block closed with ”
plus its after-quoted-block text, as bills print. The parser only ever sees that text.

`xml_counts` counts instructions per bill location from the XML markup itself: quote boundaries come
from <quote> and <quoted-block> elements, not from text. Comparing it with the parser's count checks the
parser's segmentation and quote detection against an independent reading.
"""
from __future__ import annotations

import re

from lxml import etree

from ramseyer.parse.ops import AMENDED, OPEN_HEAD, count_ops

HEADINGS = {"division": "DIVISION", "title": "TITLE", "subtitle": "Subtitle", "part": "PART",
            "subpart": "Subpart", "chapter": "CHAPTER", "subchapter": "Subchapter"}
LOC_PREFIX = {"division": "div", "title": "title", "subtitle": "subt", "part": "part", "subpart": "subpart",
              "chapter": "ch", "subchapter": "subch", "section": "sec"}
UNITS = {"subsection", "paragraph", "subparagraph", "clause", "subclause", "item", "subitem", "subsubitem"}
STRUCT = set(HEADINGS) | {"section"} | UNITS
SKIP = {"enum", "header", "toc", "quoted-block", "after-quoted-block", "continuation-text"}


def enum_key(enum: str | None) -> str:
    return (enum or "").strip().strip("().").replace(" ", "") or "_"


def _squash(s: str) -> str:
    """Collapse whitespace runs to one space, keeping a leading or trailing space (it is quoted matter:
    “ and members” differs from “and members”)."""
    return re.sub(r"\s+", " ", s)


def inline(el, quote_open="\u201c", quote_close="\u201d", inner=False, top=True) -> str:
    """Text of an inline container: <quote> becomes quotes; nested quoted blocks are not inline."""
    parts = [el.text or ""]
    for c in el:
        if not isinstance(c.tag, str):
            parts.append(c.tail or "")
            continue
        if c.tag == "quote":
            o, cl = ("\u2018", "\u2019") if inner else (quote_open, quote_close)
            parts.append(o + inline(c, inner=True, top=False) + cl)
        elif c.tag in ("quoted-block", "toc"):
            pass
        elif c.tag == "term":            # defined terms print in quotes
            o, cl = ("\u2018", "\u2019") if inner else (quote_open, quote_close)
            # A space at a term's edge is markup, not the term: "<term>promotion board </term>means" (Pub. L.
            # 116-283 § 505) prints “promotion board” means.
            t = inline(c, inner=True, top=False)
            lead, trail = t[:len(t) - len(t.lstrip())], t[len(t.rstrip()):]
            parts.append(lead + o + t.strip() + cl + trail)
        else:
            parts.append(inline(c, inner=inner, top=False))
        parts.append(c.tail or "")
    text = _squash("".join(parts))
    return text.strip() if top else text


def _head_line(el, in_block=False) -> str:
    enum = (el.findtext("enum") or "").strip()
    # Quoted words in a header keep their marks ("(a) Certain “hit-to-kill” technology", Pub. L. 114-92 § 1671, 10 U.S.C.
    # 130h): inside a quoted block they are the block's inner quotation, as in its text.
    header = " ".join(inline(el.find("header"), inner=bool(in_block)).split()) if el.find("header") is not None else ""
    tag = el.tag
    if tag in HEADINGS:
        return f"{HEADINGS[tag]} {enum.rstrip('.')}—{header.upper() if tag in ('division', 'title') else header}"
    if tag == "section" and in_block == "USC":
        # A new Code section in a quoted block prints in Code form, with its header's own case.
        return f"§ {enum.rstrip('.')}. {header}" if header else f"§ {enum.rstrip('.')}."
    if tag == "section" and in_block:             # a quoted Act section keeps its header's case
        return f"SEC. {enum.rstrip('.')}. {header}." if header else f"SEC. {enum.rstrip('.')}."
    if tag == "section":
        return f"SEC. {enum.rstrip('.')}. {header.upper()}." if header else f"SEC. {enum.rstrip('.')}."
    return ""


def _render(el, lines: list[str], in_block: bool, containers: bool = False) -> None:
    tag = el.tag
    q = in_block
    if tag in STRUCT:
        text_el = el.find("text")
        text = inline(text_el, inner=q) if text_el is not None else ""
        if tag in HEADINGS or tag == "section":
            lines.append(_head_line(el, in_block))
            if text:
                lines.append(text)
        else:
            enum = (el.findtext("enum") or "").strip()
            header_el = el.find("header")
            header = " ".join(inline(header_el, inner=q).split()) if header_el is not None else ""   # quotes kept
            line = enum
            if header:
                line += f" {header}.—"
                line += text
            elif text:
                line += f" {text}"
            lines.append(line.strip())
    for c in el:
        if not isinstance(c.tag, str):
            continue
        if c.tag in STRUCT:
            _render(c, lines, in_block, containers)
        elif c.tag == "quoted-block":
            _block(c, lines, containers)
        elif c.tag == "toc":
            for e in c.iter("toc-entry"):
                lines.append(" ".join("".join(e.itertext()).split()))
        elif c.tag == "continuation-text":
            lines.append(inline(c, inner=q))
        elif c.tag == "table-omitted":
            lines.append(c.text)
        elif containers and c.tag in ("header", "text"):
            # A provision's own heading and words are rendered above. Those of a container that is not a provision
            # are rendered here: an appropriations Act's headings ("DEPARTMENT OF DEFENSE") and the words under them,
            # among them a short title (H.R. 3081, 111th: "This Act may be cited as ..." in an
            # <appropriations-small>), whether the container stands in the body or inside a section (H.J. Res. 76,
            # 113th, enrolled). Never dropped.
            if tag not in STRUCT and tag not in SKIP:
                lines.append(" ".join(inline(c, inner=q).split()) if c.tag == "header" else inline(c, inner=q))
        elif containers and c.tag == "list":
            for item in c.iter("list-item"):          # a list inside a provision, as render_root does in the body
                lines.append(inline(item, inner=q))
        elif containers and c.tag not in SKIP:
            _render(c, lines, in_block, containers)
        elif c.tag not in SKIP and tag not in STRUCT:
            # Without `containers`, as the parser has always read published XML: a container's words are not
            # rendered (M13 fourth round: law 119-74, an appropriations Act, loses 943 of 1,692 lines this way;
            # the parser has to read such headings as boundaries before it can take them).
            _render(c, lines, in_block)


def _block(qb, lines: list[str], containers: bool = False) -> None:
    inner: list[str] = []
    for c in qb:
        if not isinstance(c.tag, str) or c.tag == "after-quoted-block":
            continue
        if c.tag in STRUCT:
            _render(c, inner, qb.get("style") or True, containers)
        elif c.tag == "text":
            inner.append(inline(c, inner=True))
        elif c.tag == "quoted-block":
            _block(c, inner, containers)
        else:
            t = " ".join("".join(c.itertext()).split())
            if t:
                inner.append(t)
    inner = [x for x in inner if x]
    after = qb.find("after-quoted-block")
    after_text = inline(after) if after is not None else ""
    if not inner:
        inner = [""]
    inner = ["“" + x for x in inner]
    inner[-1] += "”" + after_text
    lines.extend(inner)


def _body(root, xml_path):
    """A bill's <legis-body>, or a joint resolution's <resolution-body> (H.J. Res. 124, 113th Congress)."""
    body = root.find(".//legis-body")
    if body is None:
        body = root.find(".//resolution-body")
    if body is None:
        raise ValueError(f"{xml_path}: no <legis-body> or <resolution-body>")
    return body


TABLE_OMITTED = "[table omitted from the dry run"


def _mark_tables(body, containers: bool = False) -> None:
    """A <table> is not rendered as text; a marker line keeps its place, so an instruction carrying one is never
    taken as complete (Pub. L. 113-67 § 402(b)(2): “(C) ... shall be as follows:” and a one-row table)."""
    for t in list(body.iter("table")):
        rows = len(t.findall(".//row"))
        marker = etree.Element("table-omitted")
        # A table with no words, named so in the comparison reading only (H.R. 6523, 111th); the parser's reading
        # is unchanged (review of #43).
        empty = ", no text" if containers and not "".join(t.itertext()).strip() else ""
        marker.text = f"{TABLE_OMITTED}: {rows} row{'s' if rows != 1 else ''}{empty}]"
        marker.tail = t.tail
        t.getparent().replace(t, marker)


def render(xml_path, containers: bool = False) -> str:
    return render_root(etree.parse(str(xml_path)).getroot(), xml_path, containers)


def render_root(root, name="bill", containers: bool = False) -> str:
    """`render` for a parsed bill (M13 renders a bill after applying an amendment to its tree). With `containers`,
    the headings and words of containers that are not provisions (an appropriations Act's accounts, a short title
    in an <appropriations-small>, a list inside a provision) are rendered too: bill comparison and the amendment
    report use it, so no words of either version are left out (M13 fourth round). The parser does not yet, and
    reads the text as before."""
    import copy
    root = copy.deepcopy(root)
    body = _body(root, name)
    _mark_tables(body, containers)
    lines: list[str] = []
    for c in body:
        if c.tag == "continuation-text":
            # Words directly in the body, outside any provision: an appropriations Act's opening ("The following
            # sums in this Act are appropriated ...", H.R. 2157, 116th, as the Senate amendment has it). Never
            # dropped.
            lines.append(inline(c))
        elif c.tag == "list":
            # A list directly in the body: a joint resolution's opening words, as the Senate amendment holds them
            # ("the following sum is appropriated ...", H.J. Res. 76, 113th). Never dropped.
            for item in c.iter("list-item"):
                lines.append(inline(item))
        elif isinstance(c.tag, str):
            _render(c, lines, False, containers)
    return "\n".join(line for line in lines if line.strip()) + "\n"


def _loc(el) -> str:
    parts = []
    for a in reversed([el] + list(el.iterancestors())):
        if a.tag in LOC_PREFIX:
            parts.append(LOC_PREFIX[a.tag] + enum_key(a.findtext("enum")))
        elif a.tag in UNITS:
            parts.append(enum_key(a.findtext("enum")))
    return ".".join(parts)


def xml_counts(xml_path) -> dict[str, int]:
    """Instructions per bill location, read from markup: <quote> and <quoted-block> content excluded."""
    root = etree.parse(str(xml_path)).getroot()
    body = _body(root, xml_path)
    counts: dict[str, int] = {}
    for el in body.iter():
        if not isinstance(el.tag, str) or el.tag not in STRUCT:
            continue
        if any(a.tag == "quoted-block" for a in el.iterancestors()):
            continue
        texts = [t for t in (el.find("text"), *el.findall("continuation-text")) if t is not None]
        if not texts:
            continue
        quote_free = " ".join(inline_without_quotes(t) for t in texts)
        n = count_ops(quote_free)
        if not n and not any(c.tag in STRUCT for c in el):
            parent = el.getparent()
            ptext = parent.find("text") if parent is not None and parent.tag in STRUCT else None
            if AMENDED.search(quote_free) or (ptext is not None and OPEN_HEAD.search(inline_without_quotes(ptext))):
                n = 1                   # amendatory wording with no known verb: the parser reports it UNPARSED
        if n:
            key = _loc(el)
            counts[key] = counts.get(key, 0) + n
    return counts


def inline_without_quotes(el) -> str:
    parts = [el.text or ""]
    for c in el:
        if isinstance(c.tag, str):
            if c.tag in ("quote", "term"):
                parts.append(" Q ")
            elif c.tag not in ("quoted-block", "toc"):
                parts.append(inline_without_quotes(c))
        parts.append(c.tail or "")
    return " ".join("".join(parts).split())
