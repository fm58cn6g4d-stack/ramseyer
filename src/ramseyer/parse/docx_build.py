"""M7: build Word drafts (.docx) from a draft's text, with the hazards real drafts carry, for tests and the M7 gate.

Real drafts arrive as Word files; public bills do not. This writes a bill's text into a minimal, valid .docx in one of
these forms (`variant`):

- "plain": one paragraph per line;
- "tabbed": manual numbering typed as text with a tab after it ("(a)<tab>In general");
- "auto": Word's own numbering in place of the typed enumerators, so the reader must rebuild each label from
  numbering.xml;
- "hazards": GPO's ``double-grave'' quotes, a soft line break inside long lines, tracked changes (a deleted word, an
  inserted word that was already there before it was tracked), a comment, a footnote reference on headings and
  non-breaking spaces. With changes accepted it must read exactly as the original text.

Statute text never comes from here: the builder only reshapes text it is given.
"""
from __future__ import annotations

import io
import re
import zipfile
from xml.sax.saxutils import escape

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
ENUM = re.compile(r"^\(([0-9]+|[a-z]+|[A-Z]+)\) ")
ROMAN = re.compile(r"^(?=[ivxlcdm]+$)m{0,3}(cm|cd|d?c{0,3})(xc|xl|l?x{0,3})(ix|iv|v?i{0,3})$")


def _letter_n(s: str) -> int | None:
    """The count Word's letter numbering shows as `s` (a=1 .. z=26, aa=27 ...), or None."""
    low = s.lower()
    if len(set(low)) != 1:
        return None
    return (len(low) - 1) * 26 + (ord(low[0]) - ord("a") + 1)


def _roman_n(s: str) -> int | None:
    low = s.lower()
    if not low or not ROMAN.match(low):
        return None
    vals = {"i": 1, "v": 5, "x": 10, "l": 50, "c": 100, "d": 500, "m": 1000}
    total = 0
    for a, b in zip(low, low[1:] + " "):
        total += -vals[a] if b != " " and vals[a] < vals[b] else vals[a]
    return total


def _numbered(label: str) -> tuple[str, int] | None:
    """(numFmt, value) that makes Word print "(label)", or None when no Word format does."""
    if label.isdigit():
        return "decimal", int(label)
    n = _letter_n(label)
    if n is not None:
        return ("lowerLetter" if label.islower() else "upperLetter"), n
    n = _roman_n(label)
    if n is not None:
        return ("lowerRoman" if label.islower() else "upperRoman"), n
    return None


def _run(text: str, extra: str = "") -> str:
    return f'<w:r>{extra}<w:t xml:space="preserve">{escape(text)}</w:t></w:r>' if text else ""


def build_docx(text: str, variant: str = "plain") -> bytes:
    if variant not in ("plain", "tabbed", "auto", "hazards"):
        raise ValueError(variant)
    paras, nums = [], []
    rev = [0]

    def rid() -> int:
        rev[0] += 1
        return rev[0]

    for k, line in enumerate(text.splitlines()):
        if not line.strip():
            continue
        m = ENUM.match(line)
        if variant == "tabbed" and m:
            paras.append(f"<w:p>{_run(m.group(0)[:-1])}<w:r><w:tab/></w:r>{_run(line[m.end():])}</w:p>")
            continue
        if variant == "auto" and m and (fmt := _numbered(m.group(1))):
            nid = len(nums) + 1
            nums.append((nid, fmt[0], fmt[1]))
            ppr = f'<w:pPr><w:numPr><w:ilvl w:val="0"/><w:numId w:val="{nid}"/></w:numPr></w:pPr>'
            paras.append(f"<w:p>{ppr}{_run(line[m.end():])}</w:p>")
            continue
        if variant != "hazards":
            paras.append(f"<w:p>{_run(line)}</w:p>")
            continue
        # Hazards. GPO-style quotes (the parser's normalizer reads ``…'' as “…”).
        line = line.replace("\u201c", "``").replace("\u201d", "''")
        words = line.split(" ")
        runs = []
        if len(words) > 8 and k % 3 == 0:
            # A soft line break where a space was: one instruction split over two lines in Word.
            half = len(words) // 2
            runs.append(_run(" ".join(words[:half])) + "<w:r><w:br/></w:r>" + _run(" ".join(words[half:])))
        elif len(words) > 3 and k % 3 == 1:
            # Tracked changes: a deleted word that accepting removes, and a word shown as a tracked insertion.
            first, second, rest = words[0], words[1], " ".join(words[2:])
            runs.append(_run(first + " "))
            runs.append(f'<w:del w:id="{rid()}" w:author="x" w:date="2026-01-01T00:00:00Z"><w:r>'
                        f'<w:delText xml:space="preserve">OBSOLETEWORD </w:delText></w:r></w:del>')
            runs.append(f'<w:ins w:id="{rid()}" w:author="x" w:date="2026-01-01T00:00:00Z">{_run(second + " ")}</w:ins>')
            runs.append(_run(rest))
        elif len(words) > 3 and k % 3 == 2:
            # A non-breaking space for the first space, and a comment anchored on the line.
            cid = rid()
            runs.append(f'<w:commentRangeStart w:id="{cid}"/>' + _run(words[0] + "\u00a0" + " ".join(words[1:])) +
                        f'<w:commentRangeEnd w:id="{cid}"/><w:r><w:commentReference w:id="{cid}"/></w:r>')
        else:
            runs.append(_run(line))
        if line.startswith(("SEC. ", "TITLE ", "Subtitle ", "DIVISION ")):
            runs.append('<w:r><w:footnoteReference w:id="1"/></w:r>')
        paras.append(f"<w:p>{''.join(runs)}</w:p>")

    doc = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document xmlns:w="{W}"><w:body>'
           f"{''.join(paras)}<w:sectPr/></w:body></w:document>")
    numbering = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:numbering xmlns:w="{W}">' + "".join(
        f'<w:abstractNum w:abstractNumId="{n}"><w:lvl w:ilvl="0"><w:start w:val="{v}"/><w:numFmt w:val="{f}"/>'
        f'<w:lvlText w:val="(%1)"/></w:lvl></w:abstractNum>' for n, f, v in nums) + "".join(
        f'<w:num w:numId="{n}"><w:abstractNumId w:val="{n}"/></w:num>' for n, _, _ in nums) + "</w:numbering>")
    footnotes = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:footnotes xmlns:w="{W}">'
                 f'<w:footnote w:id="1"><w:p>{_run("Placeholder drafting note.")}</w:p></w:footnote></w:footnotes>')
    comments = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:comments xmlns:w="{W}">' + "".join(
        f'<w:comment w:id="{i}" w:author="x"><w:p>{_run("Placeholder comment.")}</w:p></w:comment>'
        for i in range(1, rev[0] + 1)) + "</w:comments>")
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    ct = "application/vnd.openxmlformats-officedocument.wordprocessingml"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.'
                   'org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxml'
                   'formats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
                   f'<Override PartName="/word/document.xml" ContentType="{ct}.document.main+xml"/>'
                   f'<Override PartName="/word/numbering.xml" ContentType="{ct}.numbering+xml"/>'
                   f'<Override PartName="/word/footnotes.xml" ContentType="{ct}.footnotes+xml"/>'
                   f'<Override PartName="/word/comments.xml" ContentType="{ct}.comments+xml"/></Types>')
        z.writestr("_rels/.rels", '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http:'
                   '//schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="'
                   f'{rel}/officeDocument" Target="word/document.xml"/></Relationships>')
        z.writestr("word/_rels/document.xml.rels", '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   f'<Relationship Id="rId1" Type="{rel}/numbering" Target="numbering.xml"/>'
                   f'<Relationship Id="rId2" Type="{rel}/footnotes" Target="footnotes.xml"/>'
                   f'<Relationship Id="rId3" Type="{rel}/comments" Target="comments.xml"/></Relationships>')
        z.writestr("word/document.xml", doc)
        z.writestr("word/numbering.xml", numbering)
        z.writestr("word/footnotes.xml", footnotes)
        z.writestr("word/comments.xml", comments)
    return buf.getvalue()
