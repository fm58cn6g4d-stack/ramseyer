"""M13 bill-to-bill comparison: alignment, word redline, lossless rebuild. Statute-free synthetic text."""
from ramseyer.billcompare.compare import compare, normal_text, rebuild, rebuild_old, sections, word_ops, _apply

A = ("SEC. 1. SHORT TITLE.\nThis Act may be cited as the Lorem Act.\nSEC. 2. DEFINITIONS.\n(a) In general.—The term x "
     "means y.\nSEC. 3. GRANTS.\nThe Secretary shall make grants.\nSEC. 4. REPORT.\nNot later than 1 year, report.")
B = ("SEC. 1. SHORT TITLE.\nThis Act may be cited as the Lorem Ipsum Act.\nSEC. 2. REPORT.\nNot later than 1 year, "
     "report.\nSEC. 3. DEFINITIONS.\n(a) In general.—The term x means z.\n(b) Other.—New.\nSEC. 4. NEW THING.\nBrand "
     "new text here entirely.")


def kinds(c):
    return [(r.kind, r.old.number if r.old else None, r.new.number if r.new else None) for r in c.rows]


def test_rebuild_is_exact():
    c = compare(A, B)
    assert rebuild(c) == normal_text(B)
    assert rebuild_old(c) == normal_text(A)               # both ways (review of #40)


def test_every_section_once():
    c = compare(A, B)
    olds = [r.old.index for r in c.rows if r.old]
    news = [r.new.index for r in c.rows if r.new]
    assert sorted(olds) == list(range(len(sections(A))))
    assert sorted(news) == list(range(len(sections(B))))


def test_renumbered_and_dropped():
    k = kinds(compare(A, B))
    assert ("dropped", "SEC. 3", None) in k
    assert ("added", None, "SEC. 4") in k
    assert ("changed", "SEC. 2", "SEC. 3") in k            # definitions renumbered and changed


def test_pure_renumber_and_move():
    a = "SEC. 1. A.\nx\nSEC. 2. B.\ny\nSEC. 3. C.\nz\nSEC. 4. REPORT.\nreport text"
    b = "SEC. 1. A.\nx\nSEC. 2. REPORT.\nreport text\nSEC. 3. B.\ny\nSEC. 4. C.\nz"
    c = compare(a, b)
    assert kinds(c) == [("unchanged", "SEC. 1", "SEC. 1"), ("moved", "SEC. 4", "SEC. 2"),
                        ("renumbered", "SEC. 2", "SEC. 3"), ("renumbered", "SEC. 3", "SEC. 4")]
    assert rebuild(c) == normal_text(b)


def test_word_ops_rebuild_with_spacing():
    a, b = "  (a) the  term x means y;", "  (a) the term z means y and w;"
    assert _apply(a, word_ops(a, b)) == b


def test_toc_headings_do_not_split():
    t = ("SEC. 1. SHORT TITLE; TABLE OF CONTENTS.\n(a) Short title.—Lorem.\n(b) Contents.—\nSec. 1. Short title.\n"
         "TITLE I—Ipsum Matters\nSec. 101. Dolor.\nTITLE I—IPSUM MATTERS\nSEC. 101. DOLOR.\nSit amet.")
    s = sections(t)
    assert [x.head for x in s] == ["SEC. 1. SHORT TITLE; TABLE OF CONTENTS.", "TITLE I—IPSUM MATTERS",
                                   "SEC. 101. DOLOR."]
