"""M10: the authorization ledger and flags, on synthetic bill text (placeholder statutes)."""
import copy

import pytest

from ramseyer import flags
from ramseyer.parse import parse_text

AUTHS = [
    ("There is authorized to be appropriated to carry out section 101 $3,000,000,000 for each of fiscal years 2027 "
     "through 2031.", [("each_year", 3_000_000_000, 2027, 2031)]),
    ("There are authorized to be appropriated to the Secretary to carry out this section— (1) $150,000,000 for fiscal "
     "year 2009; and (2) $300,000,000 for fiscal year 2010.", [("single_year", 150_000_000, 2009, 2009),
                                                              ("single_year", 300_000_000, 2010, 2010)]),
    ("There are authorized to be appropriated to the Secretary— (1) $30,000,000 for carrying out section 101; and (2) "
     "$30,000,000 for carrying out section 102, for each of the fiscal years 2006 through 2013.",
     [("each_year", 30_000_000, 2006, 2013), ("each_year", 30_000_000, 2006, 2013)]),
    ("There are authorized to be appropriated such sums as may be necessary for each of fiscal years 2027 through 2029.",
     [("such_sums", None, 2027, 2029)]),
    ("There are authorized to be appropriated, without fiscal year limitation, $7,800,000,000 for payment.",
     [("no_year", 7_800_000_000, None, None)]),
    ("There are authorized to be appropriated— (i) $1,170,000,000 for fiscal year 2024; and (ii) $1,236,000,000 for "
     "fiscal year 2027 and each succeeding fiscal year.", [("single_year", 1_170_000_000, 2024, 2024),
                                                          ("ongoing", 1_236_000_000, 2027, None)]),
    ("There is authorized to be appropriated $5,000,000 to carry out this section.", [("unresolved", 5_000_000, None,
                                                                                         None)]),
    ("$2 million is authorized to be appropriated for fiscal year 2028.", [("single_year", 2_000_000, 2028, 2028)]),
    # Review of PR #35: forms that start like one year but are not.
    ("There is authorized to be appropriated $10,000,000 for fiscal year 2026 and each of the 4 succeeding fiscal "
     "years.", [("each_year", 10_000_000, 2026, 2030)]),
    ("There is authorized to be appropriated $10,000,000 for fiscal year 2026 and each of the four succeeding fiscal "
     "years.", [("each_year", 10_000_000, 2026, 2030)]),
    ("There is authorized to be appropriated $10,000,000 for fiscal year 2026 and each fiscal year thereafter.",
     [("ongoing", 10_000_000, 2026, None)]),
    ("There is authorized to be appropriated $10,000,000 for fiscal year 2026 and for each fiscal year thereafter.",
     [("ongoing", 10_000_000, 2026, None)]),
    ("There is authorized to be appropriated $10,000,000 for fiscal year 2026 and such other years as needed.",
     [("unresolved", 10_000_000, None, None)]),
    ("There is authorized to be appropriated $10,000,000 for fiscal year 2026 through 2030.",
     [("unresolved", 10_000_000, None, None)]),
    ("There are authorized to be appropriated such sums as may be necessary to carry out this section.",
     [("indefinite", None, None, None)]),    # Re-review of PR #35: a later amount never takes the earlier amount's year.
    ("There are authorized to be appropriated $5,000,000 for fiscal year 2026, $6,000,000 for fiscal year 2027, and "
     "such sums as may be necessary for each fiscal year thereafter.",
     [("single_year", 5_000_000, 2026, 2026), ("single_year", 6_000_000, 2027, 2027), ("unresolved", None, None, None)]),
    ("There are authorized to be appropriated $5,000,000 for fiscal year 2026, $6,000,000 for fiscal year 2027 to "
     "carry out subsection (b).", [("single_year", 5_000_000, 2026, 2026), ("single_year", 6_000_000, 2027, 2027)]),
    ("There is authorized to be appropriated $1,000,000 for fiscal year 2026, to remain available until expended.",
     [("single_year", 1_000_000, 2026, 2026)]),
    ("There are authorized to be appropriated for fiscal year 2026, $5,000,000; and for fiscal year 2027, $6,000,000.",
     [("single_year", 5_000_000, 2026, 2026), ("single_year", 6_000_000, 2027, 2027)]),
    ("There are authorized to be appropriated $5,000,000 for fiscal year 2026, $6,000,000 for fiscal year 2027 and "
     "each of the succeeding 4 fiscal years.", [("single_year", 5_000_000, 2026, 2026), ("unresolved", 6_000_000, None,
                                                                                         None)]),
]


@pytest.mark.parametrize("sentence,want", AUTHS)
def test_authorization_forms_are_read_or_reported_unresolved(sentence, want):
    got = [(r["kind"], r["amount"], r["fy_start"], r["fy_end"]) for r in flags.parse_authorization(sentence)]
    assert got == want


def test_unresolved_is_never_estimated():
    row = flags._rows("There is authorized to be appropriated $5,000,000 to carry out this section.", "new", "t",
                      "bill text", "sec1")[0]
    assert row.status == "UNRESOLVED" and row.total is None and row.reason


@pytest.mark.parametrize("text", [
    "No additional funds are authorized to be appropriated to carry out this Act.",
    "the total of the sums authorized to be appropriated for the programs for such fiscal year",
    "amounts authorized to be appropriated under paragraph (1) shall be adjusted for inflation.",
])
def test_mentions_of_authorized_amounts_are_not_authorizations(text):
    assert flags._clauses(text) == []


def test_an_ongoing_authorization_has_no_total_and_no_final_year_flag():
    row = flags._rows(AUTHS[5][0], "new", "t", "bill text", "sec1")[1]
    assert (row.kind, row.total, row.fy_end) == ("ongoing", None, None)


BILL = """SEC. 2. PLACEHOLDER PROGRAM.
(a) Establishment.—The Secretary shall establish a placeholder grant program to support placeholder activities.
(b) Report.—Not later than 180 days after the date of enactment of this Act, the Secretary shall submit to Congress a report on the program.
(c) Review.—Projects under this section shall comply with the National Environmental Policy Act of 1969 (42 U.S.C. 4321 et seq.).
(d) Authorization of appropriations.—There is authorized to be appropriated to carry out this section $10,000,000 for each of fiscal years 2027 through 2029.
SEC. 3. AMENDMENT.
Section 101 of title 49, United States Code, is amended by adding at the end the following:
“(e) Termination.—The authority under this section shall terminate on September 30, 2031.”.
"""


@pytest.fixture
def found():
    parsed = parse_text(BILL)
    return parsed, flags.find(parsed, parsed.instructions, amended=["/us/usc/t49/s24101"])


def test_flags_quote_their_evidence_and_location(found):
    _, f = found
    kinds = {x.flag for x in f.flags}
    assert {"new-program", "deadline", "report", "sunset", "cross-cutting", "referral"} <= kinds
    for x in f.flags:
        assert x.evidence.strip() and x.rule_id
        if x.flag != "referral":
            assert x.bill_loc
    deadline = next(x for x in f.flags if x.rule_id == "deadline-period")
    assert "Not later than 180 days" in deadline.evidence
    final = next(x for x in f.flags if x.rule_id == "authorization-final-year")
    assert "2029" in final.label and "$10,000,000" in final.evidence


def test_freestanding_authorizations_reach_the_ledger(found):
    _, f = found
    assert [(r.change, r.amount, r.fy_start, r.fy_end, r.total) for r in f.ledger] == [
        ("new", 10_000_000, 2027, 2029, 30_000_000)]


def test_cross_cutting_is_present_or_absent_only(found):
    _, f = found
    cc = {c["rule_id"]: c for c in f.cross_cutting}
    assert cc["nepa"]["present"] and "National Environmental Policy Act" in cc["nepa"]["evidence"]
    assert not cc["buy-america"]["present"] and cc["buy-america"]["evidence"] == ""


def test_referral_is_ranked_and_labelled_heuristic(found):
    _, f = found
    assert f.referral[0]["house"] == "Transportation and Infrastructure" and f.referral[0]["label"] == "heuristic"


def test_removing_a_rule_removes_its_flags_and_nothing_else(found):
    parsed, f = found
    rules = flags.load_rules()
    full = sorted((x.rule_id, x.evidence) for x in f.flags)
    for section in ("rules", "cross_cutting", "referral"):
        for k, r in enumerate(rules[section]):
            fewer = copy.deepcopy(rules)
            del fewer[section][k]
            after = sorted((x.rule_id, x.evidence) for x in flags.find(parsed, parsed.instructions, rules=fewer,
                                                                        amended=["/us/usc/t49/s24101"]).flags)
            assert after == [y for y in full if y[0] != r["id"]], r["id"]


def test_every_cite_in_the_rules_is_marked_verify_first():
    rules = flags.load_rules()
    for x in rules["cross_cutting"] + rules["referral"]:
        assert x.get("verify") == "first", x["id"]


@pytest.mark.parametrize("text", [
    "(a) In general.—There is authorized to be appropriated to carry out this section $1,000,000 for each of fiscal "
    "years 2026 through 2030; and (b) Limitation.—not more than $500,000 for fiscal year 2026 may be used for "
    "administrative expenses.",
    "(a) There is authorized to be appropriated to carry out this section $1,000,000 for each of fiscal years 2026 "
    "through 2030; and (c) The Secretary shall pay $500 for each claim.",
    "(a) Funding.—\n“(1) In general.—There is authorized to be appropriated to carry out this section $1,000,000 for "
    "each of fiscal years 2026 through 2030; and\n“(2) Limitation.—not more than $500,000 for fiscal year 2026 may "
    "be used.",
])
def test_a_clause_ends_with_its_unit(text):
    clauses = flags._clauses(text)
    assert clauses == ["There is authorized to be appropriated to carry out this section $1,000,000 for each of fiscal "
                       "years 2026 through 2030."]
    assert [(r["kind"], r["amount"]) for r in flags.parse_authorization(clauses[0])] == [("each_year", 1_000_000)]


def test_a_change_in_the_next_unit_leaves_the_authorization_alone():
    auth = ("(a) There is authorized to be appropriated to carry out this section $1,000,000 for each of fiscal years "
            "2026 through 2030; and ")
    assert flags._clauses(auth + "(b) The Secretary shall pay $500.") == \
        flags._clauses(auth + "(b) The Secretary shall pay $900 for each claim.")


def test_a_list_the_authorization_opens_stays_one_clause():
    text = ("(h) Authorization.—There are authorized to be appropriated to the Secretary to carry out this section— "
            "(1) $150,000,000 for fiscal year 2009; (2) $300,000,000 for fiscal year 2010; and (3) $350,000,000 for "
            "fiscal year 2011. (i) Other.—The Secretary shall pay $5 for each.")
    (c,) = flags._clauses(text)
    assert [r["amount"] for r in flags.parse_authorization(c)] == [150_000_000, 300_000_000, 350_000_000]


def test_a_sub_allocation_is_not_new_money():
    (r,) = flags.parse_authorization("Of the amounts authorized to be appropriated under section 101, $10,000,000 is "
                                     "authorized to be appropriated to carry out section 102 for fiscal year 2026.")
    assert r["kind"] == "unresolved" and "sub-allocation" in r["reason"]


def test_a_malformed_rule_is_reported_and_the_others_still_run(found):
    parsed, f = found
    rules = flags.load_rules()
    rules["rules"][0]["pattern"] = "(unclosed"
    g = flags.find(parsed, parsed.instructions, rules=rules, amended=["/us/usc/t49/s24101"])
    bad = [x for x in g.flags if x.flag == "rule-error"]
    assert len(bad) == 1 and bad[0].rule_id == rules["rules"][0]["id"] and "rules.yaml" in bad[0].evidence
    assert {x.rule_id for x in g.flags} - {bad[0].rule_id} == {x.rule_id for x in f.flags} - {bad[0].rule_id}


def test_fiscal_year_starts_in_october():
    import datetime
    assert flags.fiscal_year(datetime.date(2026, 9, 30)) == 2026
    assert flags.fiscal_year(datetime.date(2026, 10, 1)) == 2027


@pytest.mark.parametrize("sentence,want", [
    ("There are authorized to be appropriated $5,000,000 for each of fiscal years 2006 through 2013.", "expired"),
    ("There are authorized to be appropriated $5,000,000 for each of fiscal years 2024 through 2028.", "in effect"),
    ("There are authorized to be appropriated $5,000,000 for fiscal year 2027.", "in effect"),
    ("There are authorized to be appropriated $5,000,000 for fiscal year 2026.", "expired"),
    ("There are authorized to be appropriated $5,000,000 for fiscal year 2009 and each fiscal year thereafter.",
     "in effect"),
    ("There are authorized to be appropriated, without fiscal year limitation, $5,000,000.", "in effect"),
    ("There are authorized to be appropriated $5,000,000 to carry out this section.", "unknown"),
])
def test_removed_authorizations_are_marked_expired_or_in_effect(sentence, want):
    import datetime
    rows = flags._rows(sentence, "removed or replaced", "t", "Code", "sec1")
    fy = flags.fiscal_year(datetime.date(2026, 12, 23))
    assert [flags._standing(r, fy) for r in rows] == [want]


def test_only_a_live_removal_is_flagged(monkeypatch):
    import datetime
    day = datetime.date(2026, 12, 23)
    rows = (flags._rows("There are authorized to be appropriated $5,000,000 for each of fiscal years 2006 through "
                        "2013.", "removed or replaced", "t", "Code", "sec1") +
            flags._rows("There are authorized to be appropriated $7,000,000 for each of fiscal years 2025 through "
                        "2029.", "removed or replaced", "t", "Code", "sec2"))
    for r in rows:
        r.in_effect = flags._standing(r, flags.fiscal_year(day))
    monkeypatch.setattr(flags, "ledger", lambda *a, **k: rows)
    parsed = parse_text("SEC. 1. PLACEHOLDER.\nThe Secretary shall do a placeholder thing.\n")
    f = flags.find(parsed, parsed.instructions, today=day)
    live = [x for x in f.flags if x.rule_id == "removes-live-authorization"]
    assert [x.bill_loc for x in live] == ["sec2"] and live[0].severity == "review"
    assert "in effect" in live[0].label and "2025-2029" in live[0].label
