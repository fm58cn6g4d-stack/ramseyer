"""M13 fourth round: page-and-line forms in standard wording, ranges, marks, markup, whole-provision forms, the empty
pair, the renderer's containers and the gate's slip rule. Synthetic placeholder text."""
import importlib.util
from pathlib import Path

from lxml import etree

from ramseyer.billcompare.amend import (APPLIED, EMPTY, NOT_FOUND, NOT_READ, _window, apply, body_of)
from ramseyer.parse.xmltext import render_root

from test_amend import BILL, PRINT, blk, eas, ins, printed_of, run

ROOT = Path(__file__).resolve().parents[2]


def gate():
    spec = importlib.util.spec_from_file_location("m13_gate", ROOT / "scripts" / "m13_gate.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


# ---- page and line, in standard wording -------------------------------------------------------------------------

def test_strike_a_line_and_insert_quoted_words():
    r, t = run(ins("On page 2, strike line 2 and insert <quote>sit amet always.</quote>"), printed=PRINT)
    assert r.steps[0].status == APPLIED and "The Secretary shall sit amet always." in t and "20 percent" not in t


def test_strike_a_line_and_insert_unquoted_words():
    r, t = run(ins("On page 2, strike line 2 and insert the following: sit amet always."), blk(""), printed=PRINT)
    assert r.steps[0].status == APPLIED and "sit amet always." in t and "20 percent" not in t


def test_strike_a_line_and_insert_a_continuation_block():
    r, t = run(ins("On page 2, strike line 2 and insert the following:"),
               blk("<continuation-text>sit amet always.</continuation-text>"), printed=PRINT)
    assert r.steps[0].status == APPLIED and "sit amet always." in t and "20 percent" not in t


def test_lines_written_with_a_dash_and_thru():
    r, t = run(ins("On page 2, lines 2-4, strike <quote>2</quote> and insert <quote>3</quote>."), printed=PRINT)
    assert r.steps[0].status == APPLIED and "for 3 years" in t
    r, t = run(ins("On page 2, lines 2 thru 4, strike <quote>2</quote> and insert <quote>3</quote>."), printed=PRINT)
    assert r.steps[0].status == APPLIED and "for 3 years" in t


def test_between_lines_is_after_the_first():
    r, t = run(ins("On page 2, between lines 4 and 5, insert the following:"),
               blk("<subsection><enum>(d)</enum><header>Nova</header><text>Novum.</text></subsection>"), printed=PRINT)
    assert r.steps[0].status == APPLIED and t.index("Novum.") < t.index("Do eiusmod")


def test_strike_words_and_all_that_follows_through_words_on_a_later_line():
    r, t = run(ins("On page 2, line 3, strike <quote>elit</quote> and all that follows through <quote>years</quote> "
                   "on line 4 and insert <quote>novum</quote>."), printed=PRINT)
    assert r.steps[0].status == APPLIED and "Adipiscing novum." in t


def test_strike_words_and_all_that_follows_to_the_end_period():
    r, t = run(ins("On page 2, beginning on line 3, strike <quote>elit</quote> and all that follows to the end period "
                   "and insert <quote>novum.</quote>"), printed=PRINT)
    assert r.steps[0].status == APPLIED and "Adipiscing novum." in t and "years" not in t


def test_strike_the_end_of_a_provision_and_the_whole_provisions_after_it():
    """H.R. 2056, 112th: from words in (b) through line 5, which is the whole of (c)."""
    r, t = run(ins("On page 2, line 3, strike <quote>for 2</quote> and all that follows through line 5 and insert "
                   "<quote>forever.</quote>"), printed=PRINT)
    assert r.steps[0].status == APPLIED and "Adipiscing elit forever." in t and "Do eiusmod" not in t
    assert "REPORT" in t                                  # section 3 is not on the lines


def test_a_range_into_part_of_another_provision_is_not_carried_out():
    p = printed_of({(2, 1): "SEC. 2. IPSUM. (a) DOLOR.—The Secretary shall", (2, 2): "sit amet within 20 percent.",
                    (2, 3): "(b) CONSECTETUR.—Adipiscing elit for 2", (2, 4): "years.", (2, 5): "(c) SED.—Do eiusmod",
                    (2, 6): "tempor."})
    r, t = run(ins("On page 2, line 3, strike <quote>for 2</quote> and all that follows through line 5 and insert "
                   "<quote>forever.</quote>"), printed=p)
    assert r.steps[0].status == NOT_READ and "Do eiusmod tempor." in t   # only part of (c): nothing changed


def test_marks_named_in_words():
    r, t = run(ins("On page 2, line 4, strike the period and insert <quote>, and more.</quote>"), printed=PRINT)
    assert r.steps[0].status == APPLIED and "for 2 years, and more." in t


def test_apostrophes_and_quotation_marks_match_either_way():
    bill = etree.fromstring("<bill><legis-body><section><enum>1.</enum><text>The Lorem\u2019s fund and the "
                            "<quote>Ipsum</quote> rule.</text></section></legis-body></bill>")
    p = printed_of({(1, 3): "SEC. 1. The Lorem\u2019s fund and the \u201cIpsum\u201d rule."})
    r = apply(bill, eas(ins("On page 1, line 3, strike <quote>Lorem's fund</quote> and insert <quote>Dolor fund"
                            "</quote>.")), p)
    assert r.steps[0].status == APPLIED and "The Dolor fund" in render_root(r.root)


def test_words_replaced_across_inline_markup():
    """H.R. 2944, 112th: the struck words run across two quotations within one provision."""
    bill = etree.fromstring("<bill><legis-body><section><enum>1.</enum><text>Within <quote>27 years</quote> or "
                            "<quote>27-year period</quote>, respectively.</text></section></legis-body></bill>")
    p = printed_of({(1, 3): "SEC. 1. Within \u201c27 years\u201d or \u201c27-year period\u201d, respectively."})
    r = apply(bill, eas(ins("On page 1, line 3, strike <quote>\u201c27 years\u201d or \u201c27-year period\u201d"
                            "</quote> and insert <quote>\u201c26 years\u201d or \u201c26-year period\u201d</quote>.")), p)
    t = render_root(r.root)
    assert r.steps[0].status == APPLIED and "26 years" in t and "26-year period" in t and "27" not in t


def test_numbers_set_as_one_printed_word_belong_to_the_window():
    """H.R. 5715, 110th: the print sets "(B)(i)" as one word; the bill has "(B)" and "(i)"."""
    bill = etree.fromstring("<bill><legis-body><section><enum>1.</enum><text>Lorem.</text><subsection><enum>(a)"
                            "</enum><paragraph><enum>(1)</enum><subparagraph><enum>(B)</enum><clause><enum>(i)</enum>"
                            "<text>Extenuating ipsum dolor.</text></clause></subparagraph></paragraph></subsection>"
                            "</section></legis-body></bill>")
    p = printed_of({(1, 3): "SEC. 1. Lorem. (a)(1)", (1, 4): "(B)(i) Extenuating ipsum dolor."})
    win, why, flat, *_ = _window(body_of(bill), p, 1, (4, 4))
    assert why is None and flat[win[0]:win[1]].split()[0] == "(B)"


# ---- whole provisions ---------------------------------------------------------------------------------------------

def test_in_section_strike_words_and_insert():
    r, t = run(ins("In section 2, strike <quote>20 percent</quote> and insert <quote>30 percent</quote>."))
    assert r.steps[0].status == APPLIED and "within 30 percent." in t


def test_strike_a_provision_and_all_that_follows_and_insert():
    r, t = run(ins("Strike section 2(b) and all that follows and insert the following:"),
               blk("<subsection><enum>(b)</enum><header>Nova</header><text>Lex nova.</text></subsection>"))
    assert r.steps[0].status == APPLIED
    assert "Lex nova." in t and "Adipiscing" not in t and "Do eiusmod" not in t and "REPORT" not in t
    assert "sit amet" in t and t.index("sit amet") < t.index("Lex nova.")


def test_strike_a_title_and_its_contents_entries():
    """H.R. 6523, 111th: "Strike title XVII and corresponding table of contents"."""
    bill = etree.fromstring(
        "<bill><legis-body><section id='s1'><enum>1.</enum><header>Contents</header><toc>"
        "<toc-entry idref='t1' level='title'>Title I—Lorem</toc-entry><toc-entry idref='s101' level='section'>"
        "Sec. 101. Ipsum.</toc-entry><toc-entry idref='t2' level='title'>Title II—Dolor</toc-entry>"
        "<toc-entry idref='s201' level='section'>Sec. 201. Amet.</toc-entry></toc></section>"
        "<title id='t1'><enum>I</enum><header>Lorem</header><section id='s101'><enum>101.</enum><header>Ipsum"
        "</header><text>Prima.</text></section></title><title id='t2'><enum>II</enum><header>Dolor</header>"
        "<section id='s201'><enum>201.</enum><header>Amet</header><text>Secunda.</text></section></title>"
        "</legis-body></bill>")
    r = apply(bill, eas(ins("Strike title II and corresponding table of contents on page 18.")))
    t = render_root(r.root)
    assert r.steps[0].status == APPLIED and "Secunda." not in t and "Amet" not in t and "Prima." in t
    r = apply(bill, eas(ins("Strike title III and corresponding table of contents.")))
    assert r.steps[0].status == NOT_FOUND


# ---- the empty pair ------------------------------------------------------------------------------------------------

def test_an_empty_pair_before_a_numbered_list_is_nothing_to_do():
    r, t = run("<amendment-instruction><text/></amendment-instruction>", "<amendment-block/>",
               "<amendment-instruction><enum>(1)</enum><text>Strike section 3.</text></amendment-instruction>")
    assert [s.status for s in r.steps] == [EMPTY, APPLIED] and r.all_applied and "REPORT" not in t


def test_an_empty_instruction_anywhere_else_is_not_read():
    r, _ = run("<amendment-instruction><text/></amendment-instruction>", "<amendment-block/>",
               ins("Strike section 3."))
    assert r.steps[0].status == NOT_READ and not r.all_applied
    r, _ = run("<amendment-instruction><text/></amendment-instruction>",
               blk("<section><enum>9.</enum><text>Words.</text></section>"),
               "<amendment-instruction><enum>(1)</enum><text>Strike section 3.</text></amendment-instruction>")
    assert r.steps[0].status == NOT_READ                  # its block is not empty: words may be lost
    r, _ = run("<amendment-instruction><text/></amendment-instruction>", "<amendment-block/>")
    assert r.steps[0].status == NOT_READ and not r.all_applied


# ---- the renderer and the gate -------------------------------------------------------------------------------------

def test_words_in_a_container_that_is_not_a_provision_are_rendered():
    """H.R. 3081, 111th: a short title in an <appropriations-small>."""
    bill = etree.fromstring(
        "<bill><legis-body><appropriations-major><header>Lorem Department</header></appropriations-major>"
        "<section><enum>1.</enum><text>Ipsum.</text><appropriations-small><header>Amet account</header><text>For "
        "dolor, $5.</text></appropriations-small></section><appropriations-small><text>This Act may be cited as the "
        "<quote><short-title>Dolor Act</short-title></quote>.</text></appropriations-small></legis-body></bill>")
    t = render_root(bill, containers=True)
    assert "Lorem Department" in t and "This Act may be cited as the" in t and "Dolor Act" in t
    assert "Amet account" in t and "For dolor, $5." in t       # inside a section too (H.J. Res. 76, 113th)
    assert t.index("Ipsum.") < t.index("Amet account")
    # The parser's reading is unchanged until it can take such headings as boundaries.
    assert "Amet account" not in render_root(bill) and "Ipsum." in render_root(bill)


def test_a_slip_in_the_house_text_is_letters_only():
    g = gate()
    lines = ["(b) Report.—Not later the 180 days.", "(b) Report.—Not later than 180 days.", "Amounts of $100 are available.",
             "Amounts of $200 are available.", "(c) Report.—Not later than 180 weeks."]
    sp = {g.squash(x)[0]: x for x in lines}
    q = {x: g.squash(x)[0] for x in lines}
    house = {q[lines[0]], q[lines[2]]}
    assert g.typo_fix([q[lines[1]]], [q[lines[0]]], house, set(), sp)
    # a number is never a slip; nor two places; nor a line the amendment inserts
    assert not g.typo_fix([q[lines[3]]], [q[lines[2]]], house, set(), sp)
    assert not g.typo_fix([q[lines[4]]], [q[lines[0]]], house, set(), sp)
    assert not g.typo_fix([q[lines[1]]], [q[lines[0]]], house, {q[lines[0]]}, sp)


def test_a_word_that_changes_meaning_is_never_a_slip():
    # Review of #43: a whole word added or removed, or a word such as "or" or "no" changed, is a difference.
    g = gate()
    for ours, enrolled in [("Lorem shall not approve the plan.", "Lorem shall approve the plan."),
                           ("Used for lorem or ipsum.", "Used for lorem and ipsum."),
                           ("No funds shall be used.", "Any funds shall be used."),
                           ("Lorem is ineligible.", "Lorem is eligible."),
                           ("An increase in ipsum.", "A decrease in ipsum."),
                           ("The term includes dolor.", "The term excludes dolor.")]:
        o, e = g.squash(ours)[0], g.squash(enrolled)[0]
        assert not g.typo_fix([e], [o], {o}, set(), {o: ours, e: enrolled}), ours
    for ours, enrolled in [("the House of Representative", "the House of Representatives"),
                           ("Not later the 180 days", "Not later than 180 days")]:
        o, e = g.squash(ours)[0], g.squash(enrolled)[0]
        assert g.typo_fix([e], [o], {o}, set(), {o: ours, e: enrolled}), ours


def test_unquoted_inserted_words_are_kept_as_written():
    # Review of #43: the instruction is rewritten into a standard wording, but the words it inserts are not.
    from ramseyer.billcompare.amend import Step, _canon
    form = "On page 3, line 4, after «0», insert: for fiscal years 2019-2020 thru 2022 , as amended"
    st = Step(1, form, [("q", "lorem")], None, form=form)
    assert _canon(st) == "On page 3, line 4, insert «1» after «0»"
    assert st.phrases[1][1] == "for fiscal years 2019-2020 thru 2022 , as amended"


def test_a_table_with_no_words_is_named_only_in_the_comparison_reading():
    bill = etree.fromstring("<bill><legis-body><section><enum>1.</enum><text>Lorem.</text><table><tgroup><tbody><row>"
                            "<entry/></row></tbody></tgroup></table></section></legis-body></bill>")
    assert "no text" not in render_root(bill) and "no text" in render_root(bill, containers=True)


def test_an_answer_key_exception_holds_only_for_the_difference_decided_on():
    # H.R. 725 (111th), decided by Espen: pinned to the exact difference, so any change to either side lapses it.
    g = gate()
    ex = g.EXCEPTIONS["111hr725"]
    assert ex["decided"].endswith("by Espen") and len(ex["fingerprint"]) == 64
    assert g.fingerprint(["Lorem."], ["Ipsum."]) != g.fingerprint(["Lorem."], ["Ipsum!"])
    assert g.fingerprint(["a", "b"], ["c"]) != g.fingerprint(["a"], ["b", "c"])
