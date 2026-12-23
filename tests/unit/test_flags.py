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
