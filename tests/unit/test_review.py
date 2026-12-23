"""M12: the report folder's three buckets and the review loop (decisions.json), on the synthetic index."""
import importlib.util
import json
import zipfile
from pathlib import Path

import pytest

import ramseyer.analyze as an
from ramseyer.data.index import Index
from ramseyer.data.indexer import Indexer
from ramseyer.resolve.resolver import Resolver

_spec = importlib.util.spec_from_file_location("synthetic", Path(__file__).parents[2] / "redteam" / "synthetic.py")
synthetic = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(synthetic)

HEAD = "SEC. 2. AMENDMENTS.\n"
WARN = ("(a) Section 101(c) of title 98, United States Code, is amended by adding at the end the following:\n"
        "“(4) keep a log.”.\n")
CLEAN = ("(b) Section 101(a) of title 98, United States Code, is amended by striking “The Board” and inserting "
         "“The Lorem Board”.\n")
BROKEN = "(c) Section 101(b) of title 98, United States Code, is amended by striking “no such words”.\n"
DRAFT = (HEAD + WARN + CLEAN + BROKEN).encode()


@pytest.fixture(autouse=True)
def synthetic_index(tmp_path_factory, monkeypatch):
    d = tmp_path_factory.mktemp("review")
    z = d / "1-1.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("usc98.xml", synthetic.t98())
    ix = Indexer(d / "s.sqlite")
    ix.mark_complete(ix.load_release_point(z, "1-1", None, "s", log=lambda s: None))
    monkeypatch.setattr(an, "_resolver", Resolver(Index(d / "s.sqlite", "1-1"), {}, {}))


def rows(a):
    return {r["id"]: r for r in a.instructions}


def test_every_instruction_is_in_one_bucket():
    a = an.analyze("d.txt", DRAFT, model=False)
    assert {i: r["bucket"] for i, r in rows(a).items()} == {"sec2.a#0": "review", "sec2.b#0": "clean",
                                                            "sec2.c#0": "broken"}
    assert an.buckets(a) == {"clean": 1, "review": 1, "broken": 1}


def test_reject_leaves_the_instruction_out_and_lists_it():
    a = an.analyze("d.txt", DRAFT, model=False)
    sha = rows(a)["sec2.a#0"]["source_sha"]
    b = an.analyze("d.txt", DRAFT, model=False,
                   decisions={"sec2.a#0": {"decision": "reject", "source_sha": sha, "note": "not meant"}})
    r = rows(b)["sec2.a#0"]
    assert r["status"] == "REJECTED" and r["bucket"] == "broken" and r["placed"] == "none"
    assert "not meant" in r["detail"] and "WARN" in r["detail"]
    # The rejected edit is not in the print; the other instructions still are.
    assert "keep a log" not in b.committee_html and "Lorem Board" in b.committee_html
    assert "rejected in review" in b.committee_html


def test_accept_counts_as_clean():
    a = an.analyze("d.txt", DRAFT, model=False)
    sha = rows(a)["sec2.a#0"]["source_sha"]
    b = an.analyze("d.txt", DRAFT, model=False, decisions={"sec2.a#0": {"decision": "accept", "source_sha": sha}})
    assert rows(b)["sec2.a#0"]["bucket"] == "clean" and rows(b)["sec2.a#0"]["status"] == "WARN"
    assert an.buckets(b) == {"clean": 2, "review": 0, "broken": 1}


@pytest.mark.parametrize("iid, d, why", [
    ("sec2.a#0", {"decision": "accept", "source_sha": "changed"}, "text has changed"),
    ("sec2.a#0", {"decision": "reject"}, "no source_sha"),             # ids are positional (review of #39)
    ("sec2.c#0", {"decision": "accept", "source_sha": "SHA"}, "does not need review"),   # broken: cannot be accepted
    ("sec2.b#0", {"decision": "reject", "source_sha": "SHA"}, "does not need review"),
    ("sec9.z#0", {"decision": "accept", "source_sha": "x"}, "no such instruction"),
    ("sec2.a#0", {"decision": "maybe"}, "not an accept or reject"),
])
def test_a_decision_that_does_not_fit_is_reported_never_applied(iid, d, why):
    if d.get("source_sha") == "SHA":
        d = dict(d, source_sha=rows(an.analyze("d.txt", DRAFT, model=False))[iid]["source_sha"])
    b = an.analyze("d.txt", DRAFT, model=False, decisions={iid: d})
    assert not b.decisions_applied and why in b.decisions_ignored[0]["reason"]
    assert an.buckets(b) == {"clean": 1, "review": 1, "broken": 1}


def test_the_report_folder_has_every_file(tmp_path):
    a = an.analyze("d.txt", DRAFT, model=False)
    names = {p.name for p in an.write_report(a, tmp_path)}
    assert {"summary.html", "comparative.html", "comparative.docx", "ripple.html", "ledger.csv", "flags.json",
            "ir.json", "run.log"} <= names
    page = (tmp_path / "summary.html").read_text()
    assert "Needs review (1)" in page and "Broken (1)" in page and "1-1" in page and a.input_hash[:16] in page
    assert "data-id='sec2.a#0'" in page and "no such words" in page
    ir = json.loads((tmp_path / "ir.json").read_text())
    assert ir["statuses"]["sec2.c#0"]["bucket"] == "broken" and len(ir["instructions"]) == 3
    log = (tmp_path / "run.log").read_text()
    assert "release point 1-1" in log and a.input_hash in log and "clean 1, needs review 1, broken 1" in log


def test_decisions_file_round_trip(tmp_path):
    a = an.analyze("d.txt", DRAFT, model=False)
    f = tmp_path / "decisions.json"
    f.write_text(json.dumps({"input_hash": a.input_hash, "decisions": {
        "sec2.a#0": {"decision": "reject", "source_sha": rows(a)["sec2.a#0"]["source_sha"], "note": ""}}}))
    b = an.analyze("d.txt", DRAFT, model=False, decisions=an.load_decisions(f))
    assert rows(b)["sec2.a#0"]["status"] == "REJECTED"


def test_analyze_draft_tool_reports_buckets_and_folder(tmp_path):
    p = tmp_path / "d.txt"
    p.write_bytes(DRAFT)
    r = an.analyze_path(str(p), str(tmp_path / "out"))
    assert r["buckets"] == {"clean": 1, "review": 1, "broken": 1} and "summary.html" in r["files"]
    assert r["broken"][0]["id"] == "sec2.c#0" and "no such words" in r["broken"][0]["source"]
    assert an.analyze_path(str(tmp_path / "missing.txt"))["error"] == "not_found"


def test_the_summary_shows_a_decision_in_force_as_chosen(tmp_path):
    a = an.analyze("d.txt", DRAFT, model=False)
    sha = rows(a)["sec2.a#0"]["source_sha"]
    b = an.analyze("d.txt", DRAFT, model=False,
                   decisions={"sec2.a#0": {"decision": "reject", "source_sha": sha, "note": "typo"}})
    an.write_report(b, tmp_path)
    page = (tmp_path / "summary.html").read_text()
    assert "value='reject' checked" in page and "data-now='reject'" in page and "value='typo'" in page
