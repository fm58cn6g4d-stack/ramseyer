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


# Word numbering in the "auto" form: one five-level list definition, as a drafting template would have it.
LEVELS = [("lowerLetter", "(%1)"), ("decimal", "(%2)"), ("upperLetter", "(%3)"), ("lowerRoman", "(%4)"),
          ("upperRoman", "(%5)")]


def _formats(label: str) -> list[int]:
    """The list levels whose format can print `label` ("i" can be a letter or a roman numeral)."""
    out = []
    if label.isdigit():
        out.append(1)
    if _letter_n(label) is not None:
        out.append(0 if label.islower() else 2)
    if _roman_n(label) is not None:
        out.append(3 if label.islower() else 4)
    return out


def _value(label: str, level: int) -> int:
    fmt = LEVELS[level][0]
    return int(label) if fmt == "decimal" else _letter_n(label) if "Letter" in fmt else _roman_n(label)


def build_docx(text: str, variant: str = "plain") -> bytes:
    return build_docx_rejected(text, variant)[0]


def build_docx_rejected(text: str, variant: str = "plain") -> tuple[bytes, str]:
    """The .docx, and the text it must read as with tracked changes rejected (the text before the changes)."""
    if variant not in ("plain", "tabbed", "auto", "hazards"):
        raise ValueError(variant)
    paras, rejected = [], []
    nums: list[tuple[int, dict[int, int]]] = []            # numId -> {level: startOverride}
    counts: dict[int, int] = {}                             # the list definition's counters, as Word keeps them
    current = [0]
    used: set[int] = set()                                  # numIds whose override has taken effect
    rev = [0]

    def rid() -> int:
        rev[0] += 1
        return rev[0]

    def new_list(overrides: dict[int, int]) -> int:
        nums.append((len(nums) + 1, overrides))
        current[0] = len(nums)
        return current[0]

    def after_reset(nid: int) -> dict[int, int]:
        """The counters as Word has them at numId `nid`'s next paragraph: its override applies at its first use."""
        sim = dict(counts)
        if nid and nid not in used:
            for lv, v in nums[nid - 1][1].items():
                sim[lv] = v - 1
        return sim

    for k, line in enumerate(text.splitlines()):
        if not line.strip():
            continue
        m = ENUM.match(line)
        if variant == "tabbed" and m:
            paras.append(f"<w:p>{_run(m.group(0)[:-1])}<w:r><w:tab/></w:r>{_run(line[m.end():])}</w:p>")
            rejected.append(line)
            continue
        if variant == "auto":
            if line.startswith(("SEC. ", "TITLE ", "Subtitle ", "DIVISION ")):
                new_list({lv: 1 for lv in range(len(LEVELS))})   # each section restarts the list at every level
            if m and (levels := _formats(m.group(1))):
                # Use Word's own counting where it prints the label; restart the list at that level only where it
                # cannot (a skipped or repeated number).
                # Word's next number at a level: one past its count (the level's start, 1, before first use).
                sim = after_reset(current[0])
                follows = [lv for lv in levels if current[0] and sim.get(lv, 0) + 1 == _value(m.group(1), lv)]
                level = follows[0] if follows else levels[0]
                if not follows:
                    new_list({level: _value(m.group(1), level)})
                    sim = after_reset(current[0])
                counts.clear()
                counts.update(sim)
                used.add(current[0])
                counts[level] = _value(m.group(1), level)
                for deeper in [d for d in counts if d > level]:
                    del counts[deeper]
                ppr = f'<w:pPr><w:numPr><w:ilvl w:val="{level}"/><w:numId w:val="{current[0]}"/></w:numPr></w:pPr>'
                paras.append(f"<w:p>{ppr}{_run(line[m.end():])}</w:p>")
                rejected.append(line)
                continue
        if variant != "hazards":
            paras.append(f"<w:p>{_run(line)}</w:p>")
            rejected.append(line)
            continue
        # Hazards. GPO-style quotes (the parser's normalizer reads ``…'' as “…”).
        line = line.replace("\u201c", "``").replace("\u201d", "''")
        words = line.split(" ")
        runs = []
        before = line
        if len(words) > 8 and k % 4 == 0:
            # A soft line break where a space was: one instruction split over two lines in Word.
            half = len(words) // 2
            runs.append(_run(" ".join(words[:half])) + "<w:r><w:br/></w:r>" + _run(" ".join(words[half:])))
        elif len(words) > 3 and k % 4 == 1:
            # Tracked changes: a deleted word that accepting removes, and a word shown as a tracked insertion.
            first, second, rest = words[0], words[1], " ".join(words[2:])
            runs.append(_run(first + " "))
            runs.append(f'<w:del w:id="{rid()}" w:author="x" w:date="2026-01-01T00:00:00Z"><w:r>'
                        f'<w:delText xml:space="preserve">OBSOLETEWORD </w:delText></w:r></w:del>')
            runs.append(f'<w:ins w:id="{rid()}" w:author="x" w:date="2026-01-01T00:00:00Z">{_run(second + " ")}</w:ins>')
            runs.append(_run(rest))
            before = f"{first} OBSOLETEWORD {rest}"
        elif len(words) > 3 and k % 4 == 2:
            # A non-breaking space for the first space, and a comment anchored on the line.
            cid = rid()
            runs.append(f'<w:commentRangeStart w:id="{cid}"/>' + _run(words[0] + "\u00a0" + " ".join(words[1:])) +
                        f'<w:commentRangeEnd w:id="{cid}"/><w:r><w:commentReference w:id="{cid}"/></w:r>')
        elif len(words) > 5 and k % 4 == 3:
            # A paragraph break deleted as a tracked change: accepting joins the two halves back into one line;
            # rejecting leaves them as two paragraphs.
            half = len(words) // 2
            paras.append(f'<w:p><w:pPr><w:rPr><w:del w:id="{rid()}" w:author="x" w:date="2026-01-01T00:00:00Z"/>'
                         f'</w:rPr></w:pPr>{_run(" ".join(words[:half]) + " ")}</w:p>')
            runs.append(_run(" ".join(words[half:])))
            rejected.append(" ".join(words[:half]))
            before = " ".join(words[half:])
        else:
            runs.append(_run(line))
        if line.startswith(("SEC. ", "TITLE ", "Subtitle ", "DIVISION ")):
            runs.append('<w:r><w:footnoteReference w:id="1"/></w:r>')
        paras.append(f"<w:p>{''.join(runs)}</w:p>")
        rejected.append(before)

    doc = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document xmlns:w="{W}"><w:body>'
           f"{''.join(paras)}<w:sectPr/></w:body></w:document>")
    lvls = "".join(f'<w:lvl w:ilvl="{i}"><w:start w:val="1"/><w:numFmt w:val="{f}"/><w:lvlText w:val="{t}"/></w:lvl>'
                   for i, (f, t) in enumerate(LEVELS))
    numbering = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:numbering xmlns:w="{W}">'
                 f'<w:abstractNum w:abstractNumId="0">{lvls}</w:abstractNum>' + "".join(
                     f'<w:num w:numId="{n}"><w:abstractNumId w:val="0"/>' + "".join(
                         f'<w:lvlOverride w:ilvl="{lv}"><w:startOverride w:val="{v}"/></w:lvlOverride>'
                         for lv, v in sorted(ov.items())) + "</w:num>" for n, ov in nums) + "</w:numbering>")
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
    norm = "\n".join(" ".join(x.replace("\u00a0", " ").split()) for x in rejected if x.strip()) + "\n"
    return buf.getvalue(), norm
