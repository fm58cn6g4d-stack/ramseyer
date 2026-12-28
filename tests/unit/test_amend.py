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


TOC_BILL = """<bill><legis-body>
<section id="s1"><enum>1.</enum><header>Short title; table of contents</header><toc>
<toc-entry idref="s1" level="section">Sec. 1. Short title; table of contents.</toc-entry>
<toc-entry idref="t1" level="title">Title I—Lorem</toc-entry>
<toc-entry idref="s101" level="section">Sec. 101. Ipsum.</toc-entry>
<toc-entry idref="t2" level="title">Title II—Dolor</toc-entry>
<toc-entry idref="s201" level="section">Sec. 201. Sit.</toc-entry></toc></section>
<title id="t1"><enum>I</enum><header>Lorem</header><section id="s101"><enum>101.</enum><header>Ipsum</header><text>Amet. Section 201 of this Act applies.</text></section></title>
<title id="t2"><enum>II</enum><header>Dolor</header><section id="s201"><enum>201.</enum><header>Sit</header><text>Elit.</text></section></title>
</legis-body></bill>"""


def test_conforming_warnings_after_a_strike():
    """Striking title II leaves its contents entries and a reference to section 201: both are warned about,
    neither is changed (H.R. 589, 115th)."""
    r = apply(etree.fromstring(TOC_BILL), eas(ins("Strike title II.")))
    assert r.steps[0].status == APPLIED
    msgs = [w["message"] for w in r.warnings]
    assert any("Title II—Dolor" in m for m in msgs) and any("Sec. 201. Sit." in m for m in msgs)
    assert any("Section 201 of this Act" in m for m in msgs)
    assert "Sec. 201. Sit." in render_root(r.root)          # the entry stays: the amendment does not say to change it


def test_numbering_warning_and_none_for_the_bill_as_it_was():
    r = apply(etree.fromstring(BILL), eas(ins("Strike section 2.")))
    assert [w["kind"] for w in r.warnings] == ["numbering"] and "section 2 expected" in r.warnings[0]["message"]
    r = apply(etree.fromstring(BILL), eas(ins("Strike section 3.")))
    assert r.warnings == []                                  # 1, 2: still in order


def test_no_warning_for_the_amendments_own_drafting():
    """A whole-bill replacement's own numbering is the Senate's drafting, not something left to conform."""
    r = apply(etree.fromstring(BILL), eas(ins("Strike all after the enacting clause and insert the following:"),
                                          blk("<legis-body><section><enum>1.</enum><header>A</header><text>B.</text>"
                                              "</section><section><enum>3.</enum><header>C</header><text>D.</text>"
                                              "</section></legis-body>")))
    assert r.warnings == [] and "ramseyer-inserted" not in etree.tostring(r.root, encoding=str)


def test_strike_whole_lines_and_insert():
    """"On page 2, strike lines 3 through 4 and insert": the struck lines are exactly subsection (b) (H.R. 4227)."""
    r, t = run(ins("On page 2, strike lines 3 through 4 and insert the following:"),
               blk("<subsection><enum>(b)</enum><header>Nova</header><text>Lex nova.</text></subsection>"),
               printed=PRINT)
    assert r.steps[0].status == APPLIED and "Lex nova." in t and "Adipiscing" not in t and "Do eiusmod" in t


def test_struck_lines_that_are_not_whole_provisions_are_not_placed():
    r, t = run(ins("On page 2, strike lines 2 through 3."), printed=PRINT)
    assert r.steps[0].status == AMBIGUOUS and "sit amet" in t


def test_strike_through_the_matter_following_a_line():
    bill = etree.fromstring("<bill><legis-body><section><enum>1.</enum><header>Lorem</header><subsection><enum>(a)</enum>"
                            "<text>Ipsum.</text></subsection><subsection><enum>(b)</enum><header>Clerical</header><text>"
                            "The table is amended by adding the following:</text><quoted-block><toc><toc-entry>Sec. 9. "
                            "Dolor.</toc-entry></toc></quoted-block></subsection></section></legis-body></bill>")
    p = printed_of({(1, 1): "SECTION 1. LOREM. (a) Ipsum.", (1, 2): "(b) CLERICAL.—The table is amended by",
                    (1, 3): "adding the following:"})
    r = apply(bill, eas(ins("On page 1, strike line 2 and all that follows through the end of the matter following "
                            "line 3 and insert the following:"),
                        blk("<subsection><enum>(b)</enum><header>New</header><text>Amet.</text></subsection>")), p)
    t = render_root(r.root)
    assert r.steps[0].status == APPLIED and "Dolor" not in t and "Amet." in t and t.count("(b)") == 1


def test_insert_after_a_line_by_the_numbering():
    """No paragraph ends at the line, but subsection (b) does, and the block inserts (c): it goes after (b)."""
    r, t = run(ins("On page 2, after line 4, insert the following:"),
               blk("<paragraph><enum>(c)</enum><header>Nova</header><text>Lex nova.</text></paragraph>"),
               printed=PRINT)
    assert r.steps[0].status == APPLIED and t.index("Lex nova.") < t.index("Do eiusmod")
    r, t = run(ins("On page 2, after line 4, insert the following:"),
               blk("<paragraph><enum>(e)</enum><text>Lex nova.</text></paragraph>"), printed=PRINT)
    assert r.steps[0].status == AMBIGUOUS                    # (e) does not follow (b)


def test_bare_anchor_word_and_capitals():
    r, t = run(ins("On page 2, line 1, insert <added-phrase>not</added-phrase> after shall."), printed=PRINT)
    assert r.steps[0].status == APPLIED and "shall not sit" in t
    r, t = run(ins("On page 2, line 3, strike <deleted-phrase>CONSECTETUR</deleted-phrase> and insert "
                   "<added-phrase>Elit</added-phrase>."), printed=PRINT)
    assert r.steps[0].status == APPLIED and "Elit" in t


def test_words_directly_in_the_body_are_rendered():
    """An appropriations Act's opening words sit in the body outside any provision; they are never dropped."""
    r, t = run(ins("Strike all after the enacting clause and insert the following:"),
               blk("<continuation-text>The following sums are lorem, namely:</continuation-text><title><enum>I</enum>"
                   "<header>Ipsum</header><section><enum>101.</enum><text>Dolor.</text></section></title>"))
    assert t.startswith("The following sums are lorem, namely:")


def test_matter_following_a_line_is_only_quoted_matter():
    """Review of #41: paragraph (2) runs on past line 5 with its own text, not quoted matter. "Through the end of the
    matter following line 5" must not strike lines 6 and 7."""
    bill = etree.fromstring("<bill><legis-body><section><enum>1.</enum><header>Lorem</header><paragraph><enum>(1)</enum>"
                            "<text>Ipsum dolor.</text></paragraph><paragraph><enum>(2)</enum><text>Sit amet consectetur "
                            "adipiscing elit sed do eiusmod tempor incididunt ut labore.</text></paragraph></section>"
                            "</legis-body></bill>")
    p = printed_of({(1, 1): "SECTION 1. LOREM.", (1, 3): "(1) Ipsum dolor.", (1, 4): "(2) Sit amet consectetur",
                    (1, 5): "adipiscing elit sed", (1, 6): "do eiusmod tempor", (1, 7): "incididunt ut labore."})
    r = apply(bill, eas(ins("On page 1, strike line 4 and all that follows through the end of the matter following "
                            "line 5 and insert the following:"),
                        blk("<paragraph><enum>(2)</enum><text>Nova.</text></paragraph>")), p)
    assert r.steps[0].status == AMBIGUOUS and "labore" in render_root(r.root)


# ---- third round -------------------------------------------------------------------------------------------------

REPORTED = """<bill><legis-body><section changed="deleted"><enum>1.</enum><text>Vetus.</text></section></legis-body>
<action><action-instruction>Strike out all after the enacting clause and insert the part printed in italic
</action-instruction></action>
<legis-body><section changed="added"><enum>1.</enum><text>Commissio.</text></section></legis-body></bill>"""


def test_in_lieu_of_the_matter_proposed_needs_the_reported_bill():
    """"In lieu of the matter proposed to be inserted" replaces a committee amendment's matter: the whole text only
    when the Senate-reported bill shows the committee struck all after the enacting clause."""
    parts = (ins("In lieu of the matter proposed to be inserted, insert the following:"),
             blk("<section><enum>1.</enum><header>New</header><text>Nova lex.</text></section>"))
    r = apply(etree.fromstring(BILL), eas(*parts))
    assert r.steps[0].status == NOT_READ and "reported" in r.steps[0].reason
    r = apply(etree.fromstring(BILL), eas(*parts), None, etree.fromstring(REPORTED))
    assert r.steps[0].status == APPLIED and render_root(r.root).strip() == "SEC. 1. NEW.\nNova lex."
    partial = REPORTED.replace('<section changed="deleted">', "<section>")      # the committee changed only part
    r = apply(etree.fromstring(BILL), eas(*parts), None, etree.fromstring(partial))
    assert r.steps[0].status == NOT_READ


def test_strike_section_of_the_bill():
    r, t = run(ins("Strike section 3 of the bill and insert the following:"),
               blk("<section><enum>3.</enum><header>Alia</header><text>Altera.</text></section>"))
    assert r.steps[0].status == APPLIED and "Altera." in t and "REPORT" not in t


def test_from_line_through_page_line_strike_all_with_a_head_left():
    """Struck lines that end with a provision's head, its sub-provisions staying: the block's last unit, the same
    provision, brings a new head and sub-provisions to put first."""
    bill = etree.fromstring("<bill><legis-body><section><enum>1.</enum><header>Lorem</header>"
                            "<subsection><enum>(a)</enum><header>Ipsum</header><text>Dolor sit.</text></subsection>"
                            "<subsection><enum>(b)</enum><header>Amet</header><text>In this section:</text>"
                            "<paragraph><enum>(1)</enum><header>Elit</header><text>Sed do.</text></paragraph>"
                            "</subsection></section></legis-body></bill>")
    p = printed_of({(1, 1): "SECTION 1. LOREM.", (1, 2): "(a) IPSUM.—Dolor sit.",
                    (2, 1): "(b) AMET.—In this section:", (2, 2): "(1) ELIT.—Sed do."})
    r = apply(bill, eas(ins("On page 1 from line 2 through page 2 line 1, strike all and insert:"),
                        blk("<subsection><enum>(a)</enum><header>Nova</header><text>Nova lex.</text></subsection>"
                            "<subsection><enum>(b)</enum><header>Amet</header><text>In this section:</text>"
                            "<paragraph><enum>(1)</enum><header>Prima</header><text>Primum.</text></paragraph>"
                            "</subsection>")), p)
    t = render_root(r.root)
    assert r.steps[0].status == APPLIED
    assert t.index("Nova lex.") < t.index("(1) Prima") < t.index("Sed do.") and "Dolor sit" not in t


def test_beginning_on_a_line_strike_words_that_run_on():
    r, t = run(ins("On page 2, beginning on line 3, strike <quote>for 2 years</quote>."), printed=PRINT)
    assert r.steps[0].status == APPLIED and "Adipiscing elit." in t
    r, t = run(ins("On page 2, beginning on line 1, strike <quote>for 2 years</quote>."), printed=PRINT)
    assert r.steps[0].status == NOT_FOUND                 # the words do not begin on line 1


def test_strike_everything_up_to_the_first_period():
    r, t = run(ins("On page 2, line 2, strike everything up to the first period."), printed=PRINT)
    assert r.steps[0].status == APPLIED and "within 20 percent" not in t and "The Secretary shall" in t


def test_first_period_not_read_through_a_heading():
    """Review of #42: lines that open with a number and heading leave "the first period" uncertain."""
    before = render_root(etree.fromstring(BILL))
    r, t = run(ins("On page 2, line 3 through line 4, strike everything up to the first period."), printed=PRINT)
    assert r.steps[0].status == AMBIGUOUS and t == before
    bill = etree.fromstring("<bill><legis-body><section><enum>1.</enum><header>Lorem</header><text>Ipsum dolor."
                            "</text></section><section><enum>3.</enum><header>Sit</header>"
                            "<text>Amet elit. Sed do.</text></section></legis-body></bill>")
    p = printed_of({(1, 1): "SEC. 1. LOREM. Ipsum dolor.", (1, 2): "SEC. 3. SIT. Amet elit. Sed do."})
    r = apply(bill, eas(ins("On page 1, line 2, strike everything up to the first period.")), p)
    assert r.steps[0].status == AMBIGUOUS and "<enum>3.</enum>" in etree.tostring(r.root).decode()
    bill = etree.fromstring("<bill><legis-body><section><enum>1.</enum><header>Lorem</header><text>Ipsum."
                            "</text><subsection><enum>(a)</enum><header>In general</header>"
                            "<text>The Secretary shall act. Then more.</text></subsection></section>"
                            "</legis-body></bill>")
    p = printed_of({(1, 1): "SEC. 1. LOREM. Ipsum.", (1, 2): "(a) IN GENERAL.—The Secretary shall act. Then more."})
    r = apply(bill, eas(ins("On page 1, line 2, strike everything up to the first period.")), p)
    assert r.steps[0].status == AMBIGUOUS and "IN GENERAL" in render_root(r.root).upper()


def test_first_period_strikes_a_whole_provision_from_its_number():
    """H.R. 1233 (113th): lines from a paragraph's number to the period ending it strike that paragraph."""
    bill = etree.fromstring("<bill><legis-body><section><enum>1.</enum><header>Lorem</header><text>Ipsum.</text>"
                            "<paragraph><enum>(1)</enum><header>Dolor</header><text>Sit amet.</text></paragraph>"
                            "<paragraph><enum>(2)</enum><header>Elit</header><text>Sed do eiusmod.</text></paragraph>"
                            "</section></legis-body></bill>")
    p = printed_of({(1, 1): "SEC. 1. LOREM. Ipsum. (1) DOLOR.—Sit amet.", (1, 2): "(2) ELIT.—Sed do eiusmod."})
    r = apply(bill, eas(ins("On page 1, line 2, strike everything up to the first period.")), p)
    t = render_root(r.root)
    assert r.steps[0].status == APPLIED and "Elit" not in t and "eiusmod" not in t and "Sit amet." in t


def test_correction_title_only_for_the_title_of_the_bill():
    """Review of #42: "the title" inside a section-based correction is a text correction, not the bill's title."""
    from ramseyer.billcompare.amend import apply_corrections
    cr = etree.fromstring("<resolution><resolution-body><section><text>In section 2, strike <quote>Ipsum</quote> and "
                          "insert <quote>Nova</quote> in the heading of the title.</text></section>"
                          "<section><text>Amend the title so as to read: Lorem.</text></section></resolution-body>"
                          "</resolution>")
    kinds = [s.status for s in apply_corrections(etree.fromstring(BILL), cr)]
    assert kinds == [NOT_READ, TITLE]                # a form not carried out, reported as such: not a TITLE


def test_line_numbers_name_the_bill_not_inserted_matter():
    """A later page-and-line instruction is placed by the bill's own words, not words an earlier one inserted."""
    r, t = run(ins("(1) In section 2, strike subsection (b) and insert the following:"),
               blk("<subsection><enum>(b)</enum><header>Sed</header><text>Do eiusmod tempor alia.</text></subsection>"),
               ins("(2) On page 2, line 5, strike <quote>tempor</quote> and insert <quote>nova</quote>."), printed=PRINT)
    assert [s.status for s in r.steps] == [APPLIED, APPLIED]
    assert "(c) Sed.—Do eiusmod nova." in t and "tempor alia." in t


def test_strike_all_after_the_first_word_keeps_it():
    bill = etree.fromstring("<resolution><resolution-body><section><enum/><text>That lorem ipsum, namely:</text>"
                            "</section></resolution-body></resolution>")
    r = apply(bill, eas(ins("Strike all after the first word, and insert:"),
                        blk("<list><list-item>dolor sit amet, namely:</list-item></list>")))
    assert r.steps[0].status == APPLIED
    assert [x for x in render_root(r.root).splitlines() if x.strip() and x != "SEC. ."] == ["That",
                                                                                          "dolor sit amet, namely:"]


def test_correction_resolution_carried_out():
    from ramseyer.billcompare.amend import apply_corrections
    conres = etree.fromstring(
        "<resolution><resolution-body><section><text>That in the enrollment of the bill H.R. 1, the Clerk of the "
        "House of Representatives shall make the following correction: In section 2, strike <quote>2 years</quote> "
        "each place such term appears and insert <quote>3 years</quote>.</text></section></resolution-body>"
        "</resolution>")
    root = etree.fromstring(BILL)
    st = apply_corrections(root, conres)
    assert [s.status for s in st] == [APPLIED] and "Adipiscing elit for 3 years." in render_root(root)
    page = etree.fromstring(etree.tostring(conres).replace(b"In section 2, strike", b"Page 2, line 3, strike"))
    st = apply_corrections(etree.fromstring(BILL), page)
    assert st[0].status == NOT_READ and "enrolled print" in st[0].reason
