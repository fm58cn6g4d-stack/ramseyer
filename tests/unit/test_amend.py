"""M13 amendment to bill: whole replacement, structural changes, page and line. Synthetic placeholder text."""
from lxml import etree

from ramseyer.billcompare.amend import APPLIED, AMBIGUOUS, NOT_FOUND, NOT_READ, TITLE, Printed, apply, _norm
from ramseyer.parse.xmltext import render_root

BILL = """<bill><legis-body>
<section><enum>1.</enum><header>Short title</header><text>This Act may be cited as the Lorem Act.</text></section>
<section><enum>2.</enum><header>Ipsum</header>
 <subsection><enum>(a)</enum><header>Dolor</header><text>The Secretary shall sit amet within 20 percent.</text></subsection>
 <subsection><enum>(b)</enum><header>Consectetur</header><text>Adipiscing elit for 2 years.</text></subsection>
 <subsection><enum>(c)</enum><header>Sed</header><text>Do eiusmod tempor.</text></subsection>
</section>
<section><enum>3.</enum><header>Report</header><text>Not later than 1 year, report.</text></section>
</legis-body></bill>"""


def eas(*parts: str) -> etree._Element:
    return etree.fromstring("<resolution><engrossed-amendment-body><amendment>" + "".join(parts)
                            + "</amendment></engrossed-amendment-body></resolution>")


def ins(text: str) -> str:
    return f"<amendment-instruction><text>{text}</text></amendment-instruction>"


def blk(xml: str) -> str:
    return f"<amendment-block>{xml}</amendment-block>"


def run(*parts, printed=None):
    r = apply(etree.fromstring(BILL), eas(*parts), printed)
    return r, render_root(r.root)


def test_whole_replacement():
    r, t = run(ins("Strike out all after the enacting clause and insert:"),
               blk("<legis-body><section><enum>1.</enum><header>New</header><text>Nova lex.</text></section>"
                   "</legis-body>"))
    assert r.steps[0].status == APPLIED and t.strip() == "SEC. 1. NEW.\nNova lex."


def test_strike_unit_and_section():
    r, t = run(ins("(1) Strike section 2(c)."), ins("(2) Strike section 3."))
    assert [s.status for s in r.steps] == [APPLIED, APPLIED]
    assert "Do eiusmod" not in t and "REPORT" not in t and "Adipiscing" in t


def test_strike_and_insert_subsection():
    r, t = run(ins("In section 2, strike subsection (b) and insert the following:"),
               blk("<subsection><enum>(b)</enum><header>Alia</header><text>Altera.</text></subsection>"))
    assert r.steps[0].status == APPLIED and "Altera." in t and "Adipiscing" not in t


def test_missing_target_not_found():
    r, t = run(ins("Strike section 9."))
    assert r.steps[0].status == NOT_FOUND and "section 9" in r.steps[0].reason
    assert t == render_root(etree.fromstring(BILL))           # nothing changed


def test_at_the_end():
    r, t = run(ins("At the end, add the following:"),
               blk("<section><enum>4.</enum><header>Finis</header><text>Ultima.</text></section>"))
    assert r.steps[0].status == APPLIED and t.rstrip().endswith("Ultima.")


def test_title_and_empty():
    r, _ = run(ins("Amend the title so as to read: Lorem."), blk("<section><enum>1.</enum></section>"))
    assert r.steps[0].status == TITLE
    r, _ = run("<amendment-instruction><text/></amendment-instruction>")
    assert r.steps[0].status == NOT_READ and r.steps[0].reason


def printed_of(lines: dict[tuple[int, int], str]) -> Printed:
    p = Printed()
    for (page, line), text in lines.items():
        for w in text.split():
            if _norm(w):
                p.words.append((_norm(w), page, line))
    return p


PRINT = printed_of({(2, 1): "SEC. 2. IPSUM. (a) DOLOR.—The Secretary shall", (2, 2): "sit amet within 20 percent.",
                    (2, 3): "(b) CONSECTETUR.—Adipiscing elit for 2", (2, 4): "years.",
                    (2, 5): "(c) SED.—Do eiusmod tempor."})


def test_page_line_replace():
    r, t = run(ins("On page 2, line 2, strike <deleted-phrase>20 percent</deleted-phrase> and insert "
                   "<added-phrase><quote>25 percent</quote></added-phrase>."), printed=PRINT)
    assert r.steps[0].status == APPLIED and "within 25 percent." in t


def test_page_line_wrong_line_not_found():
    r, t = run(ins("On page 2, line 5, strike <deleted-phrase>20 percent</deleted-phrase>."), printed=PRINT)
    assert r.steps[0].status == NOT_FOUND


def test_page_line_insert_after_and_needs_print():
    r, t = run(ins("On page 2, line 3, insert <quote>new</quote> after <quote>elit</quote>."), printed=PRINT)
    assert r.steps[0].status == APPLIED and "elit new for 2" in t
    r, _ = run(ins("On page 2, line 3, insert <quote>new</quote> after <quote>elit</quote>."))
    assert r.steps[0].status == NOT_READ and "PDF" in r.steps[0].reason


def test_page_line_whole_words_and_ambiguous():
    # "2" is a whole word once on lines 3-4 ("for 2 years"); the 2 of "20" on line 2 is not it.
    r, t = run(ins("On page 2, lines 2 through 4, strike <deleted-phrase>2</deleted-phrase> and insert "
                   "<added-phrase>3</added-phrase>."), printed=PRINT)
    assert r.steps[0].status == APPLIED and "for 3 years" in t and "20 percent" in t
    twice = etree.fromstring("<bill><legis-body><section><enum>1.</enum><text>Lorem 5 days and 5 days.</text>"
                             "</section></legis-body></bill>")
    p = printed_of({(1, 3): "SEC. 1. Lorem 5 days and 5 days."})
    r = apply(twice, eas(ins("On page 1, line 3, strike <deleted-phrase>5 days</deleted-phrase>.")), p)
    assert r.steps[0].status == AMBIGUOUS and "2 times" in r.steps[0].reason


def test_after_line_insert_block():
    r, t = run(ins("On page 2, after line 4, insert the following:"),
               blk("<subsection><enum>(d)</enum><header>Nova</header><text>Novum.</text></subsection>"), printed=PRINT)
    assert r.steps[0].status == APPLIED
    assert t.index("Novum.") < t.index("Do eiusmod")        # after (b), which ends on line 4


def test_scattered_matches_do_not_stretch_the_window():
    """Review of #40: a printed line whose words match scattered places must not reach another section."""
    bill = etree.fromstring("<bill><legis-body><section><enum>1.</enum><text>The secretary shall alpha.</text>"
                            "</section><section><enum>2.</enum><text>Other beta words.</text></section><section>"
                            "<enum>3.</enum><text>The delta clause.</text></section></legis-body></bill>")
    p = printed_of({(2, 4): "secretary zzz qqq delta"})
    r = apply(bill, eas(ins("On page 2, line 4, strike <deleted-phrase>beta</deleted-phrase> and insert "
                            "<added-phrase>gamma</added-phrase>.")), p)
    assert r.steps[0].status == NOT_FOUND and "beta" in render_root(r.root)


def test_quoted_unit_is_not_the_bills_own():
    """Review of #40: "In section 3, strike subsection (f)" must not delete a quoted Code (f) inside section 3."""
    bill = etree.fromstring("<bill><legis-body><section><enum>3.</enum><text>Section 9 of the Ipsum Act is amended "
                            "by adding at the end the following:</text><quoted-block><subsection><enum>(f)</enum>"
                            "<text>Quoted lorem.</text></subsection></quoted-block></section></legis-body></bill>")
    r = apply(bill, eas(ins("In section 3, strike subsection (f).")))
    assert r.steps[0].status == NOT_FOUND and "Quoted lorem." in render_root(r.root)
