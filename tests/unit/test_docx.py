"""M7: Word drafts. One test per hazard the plan names (docs/04-draft-parser.md, "Word-specific hazards"): manual
numbering typed as text, Word's own numbering, smart and GPO quotes, tracked changes, comments, footnotes, tables inside
quoted text and soft line breaks. Statute text here is synthetic placeholder text."""
import io
import zipfile

import pytest

from ramseyer.parse import parse_text
from ramseyer.parse.docx import read_docx
from ramseyer.parse.docx_build import build_docx

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def doc(body: str, numbering: str = "", styles: str = "") -> bytes:
    """A minimal .docx around `body` (w:p and w:tbl elements)."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("[Content_Types].xml", '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
        z.writestr("word/document.xml", f'<w:document xmlns:w="{W}"><w:body>{body}</w:body></w:document>')
        if numbering:
            z.writestr("word/numbering.xml", f'<w:numbering xmlns:w="{W}">{numbering}</w:numbering>')
        if styles:
            z.writestr("word/styles.xml", f'<w:styles xmlns:w="{W}">{styles}</w:styles>')
    return buf.getvalue()


def p(*runs: str, ppr: str = "") -> str:
    return f"<w:p>{ppr}{''.join(runs)}</w:p>"


def r(text: str) -> str:
    return f'<w:r><w:t xml:space="preserve">{text}</w:t></w:r>'


AMEND = "Section 2(a) of the Placeholder Act (Public Law 99–1) is amended by striking “alpha” and inserting “beta”."


def test_manual_numbering_typed_as_text_with_a_tab():
    out = read_docx(doc(p(r("SEC. 2. AMENDMENT.")) + p(r("(a)"), "<w:r><w:tab/></w:r>", r("In general.—" + AMEND))))
    assert out.text.splitlines()[1] == "(a) In general.—" + AMEND


def test_word_numbering_is_written_out_and_counts_like_word():
    """One list over three levels: (a), (1), (A); a new (b) restarts the levels below it."""
    numbering = ('<w:abstractNum w:abstractNumId="0">'
                 '<w:lvl w:ilvl="0"><w:start w:val="1"/><w:numFmt w:val="lowerLetter"/><w:lvlText w:val="(%1)"/></w:lvl>'
                 '<w:lvl w:ilvl="1"><w:start w:val="1"/><w:numFmt w:val="decimal"/><w:lvlText w:val="(%2)"/></w:lvl>'
                 '<w:lvl w:ilvl="2"><w:start w:val="1"/><w:numFmt w:val="upperLetter"/><w:lvlText w:val="(%3)"/></w:lvl>'
                 '</w:abstractNum><w:num w:numId="7"><w:abstractNumId w:val="0"/></w:num>')

    def item(level, text):
        return p(r(text), ppr=f'<w:pPr><w:numPr><w:ilvl w:val="{level}"/><w:numId w:val="7"/></w:numPr></w:pPr>')
    out = read_docx(doc(item(0, "First.") + item(1, "One.") + item(1, "Two.") + item(2, "Big A.") + item(0, "Second.")
                        + item(1, "One again."), numbering))
    assert out.text.splitlines() == ["(a) First.", "(1) One.", "(2) Two.", "(A) Big A.", "(b) Second.", "(1) One again."]
    assert out.report["auto_numbered"] == 6


def test_numbering_carried_by_a_paragraph_style():
    numbering = ('<w:abstractNum w:abstractNumId="0"><w:lvl w:ilvl="0"><w:start w:val="3"/><w:numFmt w:val="lowerRoman"/>'
                 '<w:lvlText w:val="(%1)"/></w:lvl></w:abstractNum><w:num w:numId="2"><w:abstractNumId w:val="0"/></w:num>')
    styles = ('<w:style w:type="paragraph" w:styleId="Clause"><w:pPr><w:numPr><w:numId w:val="2"/></w:numPr></w:pPr>'
              '</w:style>')
    out = read_docx(doc(p(r("Placeholder clause."), ppr='<w:pPr><w:pStyle w:val="Clause"/></w:pPr>'), numbering, styles))
    assert out.text.strip() == "(iii) Placeholder clause."


def test_smart_and_gpo_quotes_read_the_same():
    smart = parse_text("SEC. 2. AMENDMENT.\n" + AMEND + "\n").instructions
    gpo = read_docx(doc(p(r("SEC. 2. AMENDMENT.")) + p(r(AMEND.replace("“", "``").replace("”", "''")))))
    straight = parse_text(gpo.text).instructions
    assert [(i.op, i.find, i.replace) for i in straight] == [(i.op, i.find, i.replace) for i in smart] == \
        [("STRIKE_INSERT", "alpha", "beta")]


@pytest.mark.parametrize("mode,expected", [("accept", "kept new words"), ("reject", "kept old words")])
def test_tracked_changes_accept_by_default_or_reject(mode, expected):
    body = p(r("kept "), '<w:del w:id="1" w:author="x"><w:r><w:delText xml:space="preserve">old </w:delText></w:r></w:del>',
             '<w:ins w:id="2" w:author="x">' + r("new ") + "</w:ins>", r("words"))
    out = read_docx(doc(body), mode)
    assert out.text.strip() == expected
    assert (out.report["insertions"], out.report["deletions"]) == (1, 1)
    assert read_docx(doc(body)).changes == "accept"


def test_a_moved_passage_is_read_once_at_its_new_place():
    body = (p('<w:moveFrom w:id="1" w:author="x">' + r("moved words ") + "</w:moveFrom>", r("stay."))
            + p(r("Here are "), '<w:moveTo w:id="2" w:author="x">' + r("moved words") + "</w:moveTo>", r(".")))
    assert read_docx(doc(body)).text.splitlines() == ["stay.", "Here are moved words."]
    assert read_docx(doc(body), "reject").text.splitlines() == ["moved words stay.", "Here are ."]


def test_comments_and_footnotes_are_not_draft_text():
    body = p('<w:commentRangeStart w:id="0"/>', r("SEC. 2. AMENDMENT."), '<w:commentRangeEnd w:id="0"/>',
             '<w:r><w:commentReference w:id="0"/></w:r>', '<w:r><w:footnoteReference w:id="1"/></w:r>')
    out = read_docx(doc(body))
    assert out.text.strip() == "SEC. 2. AMENDMENT."
    assert (out.report["comments"], out.report["footnotes"]) == (1, 1)


def test_a_soft_line_break_does_not_split_an_instruction():
    half = AMEND.index(" is amended")
    body = p(r("SEC. 2. AMENDMENT.")) + p(r(AMEND[:half]), "<w:r><w:br/></w:r>", r(AMEND[half + 1:]))
    out = read_docx(doc(body))
    assert out.text.splitlines()[1] == AMEND and out.report["soft_breaks"] == 1
    assert [i.op for i in parse_text(out.text).instructions] == ["STRIKE_INSERT"]


def test_a_table_inside_quoted_text_is_read_cell_by_cell_in_order():
    cell = '<w:tc><w:p><w:r><w:t>{}</w:t></w:r></w:p></w:tc>'
    tbl = f"<w:tbl><w:tr>{cell.format('“Column one')}{cell.format('Column two')}</w:tr>" \
          f"<w:tr>{cell.format('Row value')}{cell.format('Other value”.')}</w:tr></w:tbl>"
    out = read_docx(doc(p(r("by adding at the end the following:")) + tbl))
    assert out.text.splitlines() == ["by adding at the end the following:", "“Column one", "Column two", "Row value",
                                     "Other value”."]
    assert out.report["tables"] == 1


def test_non_breaking_spaces_and_hyphens_read_as_plain_characters():
    out = read_docx(doc(p(r("Section\u00a02 of title\u00a042"), "<w:r><w:noBreakHyphen/></w:r>", r("A"))))
    assert out.text.strip() == "Section 2 of title 42-A"


@pytest.mark.parametrize("variant", ["plain", "tabbed", "auto", "hazards"])
def test_built_drafts_read_back_as_the_same_instructions(variant):
    text = ("SEC. 2. AMENDMENTS.\n(a) First.—" + AMEND + "\n(b) Second.—Section 3 of the Placeholder Act (Public Law "
            "99–1) is amended by striking “gamma delta” and inserting “epsilon”.\n")
    want = [(i.bill_loc, i.op, i.find, i.replace) for i in parse_text(text).instructions]
    got = [(i.bill_loc, i.op, i.find, i.replace) for i in parse_text(read_docx(build_docx(text, variant)).text).instructions]
    assert got == want and len(want) == 2


def test_bad_change_mode_is_refused():
    with pytest.raises(ValueError):
        read_docx(doc(p(r("x"))), "report")
