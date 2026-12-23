"""M9: the ripple graph on a synthetic index (structure only; placeholder text)."""
import sqlite3
from pathlib import Path

from ramseyer import ripple
from ramseyer.data.index import Index
from ramseyer.ripple_html import render

SCHEMA = Path(ripple.__file__).parent / "data" / "schema.sql"


def make_index(tmp_path) -> Index:
    """Title 99: chapter 1 holds sections 1 (defines "covered entity" for the chapter), 2 and 3; section 4 sits in
    another title. Refs: 2 -> 1(a); 3 -> 1(b); 1 -> 4; 1 -> 1 (its own unit); 4 -> 3 (for hop 2)."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    path = tmp_path / "ix.sqlite"
    if path.exists():
        return Index(path, "1-1")
    db = sqlite3.connect(path)
    db.executescript(SCHEMA.read_text())
    db.execute("INSERT INTO release_points VALUES (1, '1-1', NULL, 'x', 'x', 'now', 1)")
    rows = [  # id, title, parent, section_id, kind, identifier, path, text
        (1, "99", None, None, "title", "/us/usc/t99", "", "Title 99"),
        (2, "99", 1, None, "chapter", "/us/usc/t99/ch1", "ch1", "Chapter 1"),
        (10, "99", 2, 10, "section", "/us/usc/t99/s1", "", "In this chapter, the term covered entity means a placeholder."),
        (11, "99", 10, 10, "subsection", "/us/usc/t99/s1/a", "(a)", "First placeholder."),
        (12, "99", 10, 10, "subsection", "/us/usc/t99/s1/b", "(b)", "Second placeholder."),
        (20, "99", 2, 20, "section", "/us/usc/t99/s2", "", "A covered entity shall comply with section 1(a) of this title."),
        (30, "99", 2, 30, "section", "/us/usc/t99/s3", "", "As provided in section 1(b) of this title."),
        (40, "98", None, 40, "section", "/us/usc/t98/s4", "", "Placeholder text citing section 3 of title 99."),
    ]
    for k, (i, t, par, sec, kind, ident, p, text) in enumerate(rows):
        db.execute("INSERT INTO nodes (id, rp, title, parent_id, section_id, kind, identifier, num, heading, path, "
                   "status, text_plain, ord) VALUES (?,1,?,?,?,?,?,?,?,?, 'current', ?, ?)",
                   (i, t, par, sec, kind, ident, None, f"Heading {i}", p, text, k))
        db.execute("INSERT INTO node_ident VALUES (1, ?, ?)", (ident, i))
    for src, dst, anchor in [(20, 11, "section 1(a) of this title"), (30, 12, "section 1(b) of this title"),
                             (10, 40, None), (11, 12, None), (40, 30, "section 3 of title 99")]:
        db.execute("INSERT INTO refs (rp, src_id, dst_id, dst_raw, kind, context, anchor_text, reason) "
                   "VALUES (1, ?, ?, 'x', 'usc', 'text', ?, 'resolved')", (src, dst, anchor))
    db.execute("INSERT INTO refs (rp, src_id, dst_id, dst_raw, kind, context, anchor_text, reason) "
               "VALUES (1, 30, 10, 'x', 'usc', 'note', NULL, 'resolved')")              # a note: not an edge by default
    db.execute("INSERT INTO definitions (section_id, term, scope_kind, scope_id, reason, evidence) VALUES "
               "(10, 'covered entity', 'chapter', 2, 'resolved', 'the term covered entity means')")
    db.execute("INSERT INTO fts_nodes(rowid, heading, text_plain) SELECT id, heading, text_plain FROM nodes "
               "WHERE kind='section'")
    db.commit()
    return Index(path, "1-1")


def test_formal_edges_follow_the_refs_table_and_skip_notes_and_self_refs(tmp_path):
    g = ripple.build(make_index(tmp_path), ["/us/usc/t99/s1"])
    formal = {(e.src, e.dst, e.type) for e in g.edges if e.label == ripple.FORMAL}
    assert formal == {(20, 10, "cited_by"), (30, 10, "cited_by"), (10, 40, "cites")}
    assert g.self_refs == 1                                             # 1(a) -> 1(b) is inside the section
    assert next(e for e in g.edges if e.src == 10 and e.dst == 40).cross_title
    assert next(e for e in g.edges if e.src == 20).detail.startswith("A covered entity shall comply")


def test_definition_use_is_possible_and_scoped(tmp_path):
    g = ripple.build(make_index(tmp_path), ["/us/usc/t99/s1"])
    defs = [e for e in g.edges if e.type == "definition"]
    assert [(e.src, e.dst) for e in defs] == [(10, 20)]                  # section 4 (another title) is out of scope
    assert defs[0].label == ripple.POSSIBLE and "covered entity" in defs[0].detail
    used = ripple.build(make_index(tmp_path), ["/us/usc/t99/s2"])
    assert any(e.type == "definition" and (e.src, e.dst) == (20, 10) for e in used.edges)


def test_a_redesignation_that_breaks_an_inbound_reference_is_a_warning(tmp_path):
    g = ripple.build(make_index(tmp_path), ["/us/usc/t99/s1"], redesignations=[("/us/usc/t99/s1", "(a)", "(c)")])
    warn = [e for e in g.edges if e.type == "redesignation"]
    assert [(e.src, e.dst, e.label) for e in warn] == [(20, 10, ripple.WARNING)]
    assert "redesignates (a) as (c)" in warn[0].detail


def test_two_hops_reach_the_neighbors_neighbors_and_the_cap_hides_without_dropping(tmp_path):
    ix = make_index(tmp_path)
    assert 40 in {n.id for n in ripple.build(ix, ["/us/usc/t99/s3"]).nodes}
    two = ripple.build(ix, ["/us/usc/t99/s2"], hops=2)
    assert {n.id: n.hop for n in two.nodes}[30] == 2                     # 2 -> 1 (hop 1) <- 3 (hop 2)
    capped = ripple.build(ix, ["/us/usc/t99/s1"], cap=2)
    assert len(capped.nodes) == 4 and sum(n.hidden for n in capped.nodes) == 2
    assert not any(n.hidden for n in capped.nodes if n.kind == "amended")


def test_an_unknown_section_is_reported_and_the_page_renders(tmp_path):
    g = ripple.build(make_index(tmp_path), ["/us/usc/t99/s1", "/us/usc/t99/s404"])
    assert len(g.unresolved) == 1 and "s404" in g.unresolved[0]
    page = render(g)
    assert "release point 1-1" in page and "Possible" in page and "cytoscape" in page.lower()
    assert "</script" not in page.split('id="ripple-data">')[1].split("</script>")[0]


def test_page_data_cannot_open_a_comment_or_close_a_script(tmp_path):
    g = ripple.build(make_index(tmp_path), ["/us/usc/t99/s1"])
    g.notes.append("<!--<script>alert(1)</script>")
    blob = render(g).split('id="ripple-data">')[1].split("</script>")[0]
    assert "<" not in blob


def test_a_redesignation_matches_paths_exactly_not_ignoring_case(tmp_path):
    ix = make_index(tmp_path)
    upper = ripple.build(ix, ["/us/usc/t99/s1"], redesignations=[("/us/usc/t99/s1", "(A)", "(C)")])
    assert not [e for e in upper.edges if e.type == "redesignation"]
