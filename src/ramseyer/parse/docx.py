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
    """Word's list counters. Each numId has its levels (format, text, start) from its abstractNum and overrides. All
    numIds that share an abstractNum advance one count, as Word does (review of #29); a numId's startOverride resets
    that count at the numId's first paragraph. Word writes a restarted list either way: one numId with the override
    throughout, or (as LibreOffice re-saves it) the override on the first item and a plain numId after it."""

    def __init__(self, xml: bytes | None):
        self.levels: dict[str, dict[int, tuple[str, str, int]]] = {}
        self.key: dict[str, str] = {}                       # numId -> the counter it advances (its abstractNum)
        self.reset: dict[str, dict[int, int]] = {}          # numId -> {level: start} applied at its first use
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
            aid = ref.get(q("val")) if ref is not None else ""
            lv = dict(abstract.get(aid, {}))
            reset = {}
            for o in num.iter(q("lvlOverride")):
                i = int(o.get(q("ilvl")))
                inner = o.find(q("lvl"))
                if inner is not None:
                    lv[i] = self._level(inner)
                    reset[i] = lv[i][2]
                start = o.find(q("startOverride"))
                if start is not None and i in lv:
                    lv[i] = (lv[i][0], lv[i][1], int(start.get(q("val"))))
                    reset[i] = lv[i][2]
            self.levels[nid] = lv
            self.key[nid] = f"abs:{aid}"
            self.reset[nid] = reset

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
        counts = self.count.setdefault(self.key[nid], {})
        for lv, s in self.reset.pop(nid, {}).items():       # the override restarts the count, once
            counts[lv] = s - 1
        counts[ilvl] = counts.get(ilvl, start - 1) + 1
        for deeper in [k for k in counts if k > ilvl]:          # a new item restarts the levels below it
            del counts[deeper]
        if fmt in ("none", "bullet"):
            return ""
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
                             "auto_numbered", "soft_breaks", "text_boxes", "hidden", "joined_paragraphs",
                             "skipped_blocks")}
    # Accepting keeps insertions and drops deletions; rejecting does the opposite. A text is kept only when no change
    # wrapper around it is dropped, so text inserted and then deleted is gone either way (review of #29).
    dropped = {"del", "moveFrom"} if changes == "accept" else {"ins", "moveTo"}
    MC = "http://schemas.openxmlformats.org/markup-compatibility/2006"

    def kept(node) -> bool:
        for anc in node.iterancestors():
            name = etree.QName(anc).localname
            if name in dropped:
                return False
            if name == "p":
                return True
        return True

    def hidden(run) -> bool:
        v = run.find(f"{q('rPr')}/{q('vanish')}")
        return v is not None and v.get(q("val"), "true") not in ("0", "false", "off")

    def walk(el, parts: list[str]) -> None:
        for c in el:
            if not isinstance(c.tag, str):
                continue
            tag = etree.QName(c).localname
            if tag == "txbxContent":                            # a text box: not the paragraph's own text
                report["text_boxes"] += 1
                continue
            if c.tag == f"{{{MC}}}Fallback":                    # the old-Word copy of a drawing's content
                continue
            if tag == "subDoc":                                 # a linked subdocument inside a paragraph: not read
                report["skipped_blocks"] += 1
                continue
            if tag == "r" and hidden(c):
                report["hidden"] += 1
                continue
            if tag in ("t", "delText"):
                if kept(c):
                    parts.append(c.text or "")
            elif tag in ("instrText", "delInstrText", "pPr", "rPr"):
                continue                                        # a field's code, or properties: not text
            elif tag in ("tab", "ptab"):
                if kept(c):
                    parts.append(" ")
            elif tag in ("br", "cr"):
                if kept(c) and c.get(q("type")) in (None, "textWrapping"):
                    report["soft_breaks"] += 1
                    parts.append(" ")
            elif tag == "noBreakHyphen":
                if kept(c):
                    parts.append("\u2011")            # Word's non-breaking hyphen is that character
            else:
                walk(c, parts)

    def mark_removed(p) -> bool:
        """The paragraph's own mark is gone in this reading, so it runs on into the next paragraph."""
        rpr = p.find(f"{q('pPr')}/{q('rPr')}")
        return rpr is not None and any(rpr.find(q(n)) is not None for n in dropped)

    def label_of(p) -> str:
        ppr = p.find(q("pPr"))
        num = ppr.find(q("numPr")) if ppr is not None else None
        style = ppr.find(q("pStyle")) if ppr is not None else None
        if num is not None and num.find(q("numId")) is not None:
            il = num.find(q("ilvl"))
            return numbering.label(num.find(q("numId")).get(q("val")), int(il.get(q("val"))) if il is not None else 0)
        if style is not None and style.get(q("val")) in styled:
            nid, il = styled[style.get(q("val"))]
            return numbering.label(nid, il)
        return ""

    lines: list[str] = []

    def read(paragraphs) -> None:
        """One container's paragraphs in order. A paragraph whose mark is removed joins the next one, which keeps
        its own numbering; the removed one takes no number (review of #29)."""
        pending = ""
        for p in paragraphs:
            for name in ("ins", "del", "moveFrom", "moveTo"):
                for _ in p.iter(q(name)):
                    report["insertions" if name == "ins" else "deletions" if name == "del" else "moves"] += 1
            report["comments"] += sum(1 for _ in p.iter(q("commentReference")))
            report["footnotes"] += sum(1 for _ in p.iter(q("footnoteReference")))
            report["endnotes"] += sum(1 for _ in p.iter(q("endnoteReference")))
            parts: list[str] = []
            walk(p, parts)
            text = pending + "".join(parts)
            if mark_removed(p):
                report["joined_paragraphs"] += 1
                pending = text
                continue
            pending = ""
            text = re.sub(r"[\s\u00a0\u2007\u202f]+", " ", text).strip()
            label = label_of(p)
            if label:
                report["auto_numbered"] += 1
            if text or label:
                lines.append(f"{label} {text}".strip() if label else text)
        if pending.strip():
            lines.append(re.sub(r"[\s\u00a0\u2007\u202f]+", " ", pending).strip())

    def container(el) -> None:
        """A block container's content in document order: paragraphs, and inside tables (cell by cell, nested tables
        in place), content controls (w:sdt) and custom XML wrappers, at any depth (review of #29). Paragraphs in a row
        are read together, so a removed paragraph mark joins only within the same container."""
        run: list = []
        for child in el:
            if not isinstance(child.tag, str):
                continue
            name = etree.QName(child).localname
            if name == "p":
                run.append(child)
                continue
            if name in ("tbl", "tr", "tc", "sdt", "sdtContent", "customXml", "smartTag"):
                read(run)
                run = []
                if name == "tbl":
                    report["tables"] += 1
                container(child)
            elif name == "altChunk":
                # Content imported from another file (an embedded document): not read, but counted so the reader
                # never drops text silently (review of #29).
                report["skipped_blocks"] += 1
            # anything else (properties, bookmarks, section properties) holds no draft text
        read(run)

    container(body)
    return DocxText("\n".join(lines) + "\n", changes, report)
