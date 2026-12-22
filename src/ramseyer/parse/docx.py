"""M7: a Word draft (.docx) -> the plain text the parser reads, one line per paragraph.

Read straight from the document's XML (word/document.xml, numbering.xml, styles.xml), because python-docx's paragraph
text drops what a draft's meaning depends on:

- **Tracked changes.** Accepted by default (inserted text kept, deleted text dropped, moves kept at their new place);
  `changes="reject"` gives the text before the changes. Either way the counts are reported, never silently applied.
- **Automatic numbering.** A paragraph numbered by Word ("(a)", "(1)", "(A)", "(i)") gets its label written out as
  text, computed from numbering.xml the way Word counts it, so it reads like manual numbering typed as text.
- **Soft line breaks, tabs and non-breaking spaces** become spaces, so an instruction split across a line break stays
  one line.
- **Comments and footnotes** are not draft text: their references are dropped and they are counted in the report.
- **Tables** are read cell by cell, one line per cell paragraph, in reading order.

Nothing is sent anywhere; the draft stays on this machine.
"""
from __future__ import annotations

import io
import re
import zipfile
from dataclasses import dataclass, field

from lxml import etree

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
q = f"{{{W}}}".__add__


@dataclass
class DocxText:
    text: str
    changes: str                                       # "accept" or "reject"
    report: dict[str, int] = field(default_factory=dict)   # insertions, deletions, moves, comments, footnotes, ...


def _roman(n: int) -> str:
    out = ""
    for v, s in ((1000, "m"), (900, "cm"), (500, "d"), (400, "cd"), (100, "c"), (90, "xc"), (50, "l"), (40, "xl"),
                 (10, "x"), (9, "ix"), (5, "v"), (4, "iv"), (1, "i")):
        while n >= v:
            out, n = out + s, n - v
    return out


def _letters(n: int) -> str:
    """Word's letter numbering: a..z, then aa..zz, aaa..."""
    return chr(ord("a") + (n - 1) % 26) * ((n - 1) // 26 + 1)


def _fmt(n: int, fmt: str) -> str:
    return {"decimal": str(n), "lowerLetter": _letters(n), "upperLetter": _letters(n).upper(),
            "lowerRoman": _roman(n), "upperRoman": _roman(n).upper(),
            "decimalZero": f"{n:02d}"}.get(fmt, str(n))


class Numbering:
    """Word's list counters: each numId has its levels (format, text, start), from its abstractNum and overrides."""

    def __init__(self, xml: bytes | None):
        self.levels: dict[str, dict[int, tuple[str, str, int]]] = {}
        self.count: dict[str, dict[int, int]] = {}
        if not xml:
            return
        root = etree.fromstring(xml)
        abstract = {}
        for a in root.iter(q("abstractNum")):
            abstract[a.get(q("abstractNumId"))] = {int(lv.get(q("ilvl"))): self._level(lv) for lv in a.iter(q("lvl"))}
        for num in root.iter(q("num")):
            nid = num.get(q("numId"))
            ref = num.find(q("abstractNumId"))
            lv = dict(abstract.get(ref.get(q("val")) if ref is not None else "", {}))
            for o in num.iter(q("lvlOverride")):
                i = int(o.get(q("ilvl")))
                inner = o.find(q("lvl"))
                if inner is not None:
                    lv[i] = self._level(inner)
                start = o.find(q("startOverride"))
                if start is not None and i in lv:
                    lv[i] = (lv[i][0], lv[i][1], int(start.get(q("val"))))
            self.levels[nid] = lv

    @staticmethod
    def _level(lv) -> tuple[str, str, int]:
        def val(tag, default):
            e = lv.find(q(tag))
            return e.get(q("val")) if e is not None and e.get(q("val")) is not None else default
        return val("numFmt", "decimal"), val("lvlText", ""), int(val("start", "1"))

    def label(self, nid: str, ilvl: int) -> str:
        levels = self.levels.get(nid)
        if not levels or ilvl not in levels or nid == "0":
            return ""
        fmt, text, start = levels[ilvl]
        counts = self.count.setdefault(nid, {})
        counts[ilvl] = counts.get(ilvl, start - 1) + 1
        for deeper in [k for k in counts if k > ilvl]:          # a new item restarts the levels below it
            del counts[deeper]
        if fmt in ("none", "bullet"):
            return "" if fmt == "none" else ""
        out = text
        for k in range(ilvl + 1):
            lvl_fmt = levels.get(k, ("decimal", "", 1))[0]
            n = counts.get(k, levels.get(k, ("", "", 1))[2])
            out = out.replace(f"%{k + 1}", _fmt(n, lvl_fmt))
        return out


def _style_numbering(styles_xml: bytes | None) -> dict[str, tuple[str, int]]:
    """Paragraph styles that carry numbering (numId, ilvl)."""
    out: dict[str, tuple[str, int]] = {}
    if not styles_xml:
        return out
    for st in etree.fromstring(styles_xml).iter(q("style")):
        num = st.find(f"{q('pPr')}/{q('numPr')}")
        if num is not None and num.find(q("numId")) is not None:
            il = num.find(q("ilvl"))
            out[st.get(q("styleId"))] = (num.find(q("numId")).get(q("val")), int(il.get(q("val"))) if il is not None else 0)
    return out


def read_docx(data: bytes, changes: str = "accept") -> DocxText:
    """The draft's text, with tracked changes accepted ("accept", the default) or rejected ("reject")."""
    if changes not in ("accept", "reject"):
        raise ValueError("changes must be 'accept' or 'reject'")
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = set(z.namelist())
        body = etree.fromstring(z.read("word/document.xml")).find(q("body"))
        numbering = Numbering(z.read("word/numbering.xml") if "word/numbering.xml" in names else None)
        styled = _style_numbering(z.read("word/styles.xml") if "word/styles.xml" in names else None)
    report = {k: 0 for k in ("insertions", "deletions", "moves", "comments", "footnotes", "endnotes", "tables",
                             "auto_numbered", "soft_breaks")}
    added = {"ins", "moveTo"} if changes == "accept" else {"del", "moveFrom"}
    dropped = {"del", "moveFrom"} if changes == "accept" else {"ins", "moveTo"}

    def run_text(el) -> str:
        parts = []
        for c in el.iter():
            tag = etree.QName(c).localname if isinstance(c.tag, str) else ""
            if tag in ("t", "delText", "instrText"):
                if tag == "instrText":
                    continue                                    # a field's code, not its shown result
                # Only text whose nearest change wrapper is kept counts (an ins inside a del is dropped, etc.).
                if _kept(c):
                    parts.append(c.text or "")
            elif tag in ("tab", "ptab") and _kept(c):
                parts.append(" ")
            elif tag in ("br", "cr") and _kept(c):
                if c.get(q("type")) in (None, "textWrapping"):
                    report["soft_breaks"] += 1
                    parts.append(" ")
            elif tag == "noBreakHyphen" and _kept(c):
                parts.append("-")
            elif tag == "softHyphen":
                pass
        return "".join(parts)

    def _kept(node) -> bool:
        for anc in node.iterancestors():
            name = etree.QName(anc).localname
            if name in dropped:
                return False
            if name in added or name == "p":
                return True
        return True

    def paragraph(p) -> str | None:
        ppr = p.find(q("pPr"))
        for name in ("ins", "del", "moveFrom", "moveTo"):
            for _ in p.iter(q(name)):
                report["insertions" if name == "ins" else "deletions" if name == "del" else "moves"] += 1
        report["comments"] += sum(1 for _ in p.iter(q("commentReference")))
        report["footnotes"] += sum(1 for _ in p.iter(q("footnoteReference")))
        report["endnotes"] += sum(1 for _ in p.iter(q("endnoteReference")))
        # A paragraph whose own mark is a tracked insertion that is rejected (or a deletion that is accepted) is gone
        # when it holds no kept text; its kept text, if any, still reads as its own line.
        text = re.sub(r"[\s\u00a0\u2007\u202f]+", " ", run_text(p)).strip()
        label = ""
        num = ppr.find(q("numPr")) if ppr is not None else None
        style = ppr.find(q("pStyle")) if ppr is not None else None
        if num is not None and num.find(q("numId")) is not None:
            il = num.find(q("ilvl"))
            label = numbering.label(num.find(q("numId")).get(q("val")), int(il.get(q("val"))) if il is not None else 0)
        elif style is not None and style.get(q("val")) in styled:
            nid, il = styled[style.get(q("val"))]
            label = numbering.label(nid, il)
        if label:
            report["auto_numbered"] += 1
        if not text and not label:
            return None
        return f"{label} {text}".strip() if label else text

    lines: list[str] = []
    for child in body:
        name = etree.QName(child).localname
        if name == "p":
            line = paragraph(child)
            if line is not None:
                lines.append(line)
        elif name == "tbl":
            report["tables"] += 1
            for p in child.iter(q("p")):
                line = paragraph(p)
                if line is not None:
                    lines.append(line)
        elif name == "sdt":                                     # a content control wrapping paragraphs
            for p in child.iter(q("p")):
                line = paragraph(p)
                if line is not None:
                    lines.append(line)
    return DocxText("\n".join(lines) + "\n", changes, report)
