"""M10 gate: flags and the authorization ledger (docs/09-flags.md).

The plan names the American Passenger Rail Network Act; no such draft exists, and Espen supplied instead (2026-12-23)
H.R. 9036, the American High-Speed Rail Act (119th Congress, introduced). Checks:

1. **H.R. 9036's ledger equals a hand-read answer key.** Read from the bill and from 49 U.S.C. 26104 and 26106 at the
   pinned release point: three new authorizations in 26104, the MAP-21 pilot's new one, and the 2006-2013 and
   2009-2013 authorizations the bill replaces.
2. **The ledger on three enacted laws matches the amounts printed in the law text.** These are authorizations stated
   in full in each law's own text, read with `bill_ledger` (the laws are already in the Code, so a dry-run sees no
   change). The answer key was read by hand from each enrolled bill, every "authorized to be appropriated" in it
   included, so a mention that is not an authorization must stay out.
3. **Every flag carries an evidence quote and a bill location.**
4. **Removing a rule from the YAML removes its flags and nothing else.** Checked for every rule in the file.
5. **The referral guess ranks the committees H.R. 9036 was actually referred to first.** The bill's own referral is
   Transportation and Infrastructure, and Ways and Means. This is a heuristic, measured on one bill.

Run:  .venv/bin/python scripts/m10_gate.py      Writes var/m10_gate.md and var/m10/ (ledger.csv, ledger.json,
flags.json, the report folder).
"""
from __future__ import annotations

import copy
import json
import re
import sys
from collections import Counter

from ramseyer import config, flags
from ramseyer.analyze import analyze, read_draft, write_report
from ramseyer.data.http import Fetcher
from ramseyer.parse import parse_text

BILL = "https://www.govinfo.gov/content/pkg/BILLS-119hr9036ih/xml/BILLS-119hr9036ih.xml"
B = 10 ** 9
M = 10 ** 6
# (change, kind, amount, first FY, last FY, target ends with). Read from the bill (secs. 3 and 4) and from the pinned
# Code text of 49 U.S.C. 26104 and 26106(h).
HR9036 = sorted([
    ("new or changed", "each_year", 3 * B, 2027, 2031, "26104"),         # 26104(a), to carry out section 26101
    ("new or changed", "each_year", 3 * B, 2027, 2031, "26104"),         # 26104(b), section 26102
    ("new or changed", "each_year", 35 * B, 2027, 2031, "26104"),        # 26104(c), section 26106
    ("removed or replaced", "each_year", 30 * M, 2006, 2013, "26104"),   # old 26104(a)(1), section 26101
    ("removed or replaced", "each_year", 30 * M, 2006, 2013, "26104"),   # old 26104(a)(2), section 26102
    ("removed or replaced", "single_year", 150 * M, 2009, 2009, "26106"),  # old 26106(h)(1)-(5), struck by 2(f)(7)
    ("removed or replaced", "single_year", 300 * M, 2010, 2010, "26106"),
    ("removed or replaced", "single_year", 350 * M, 2011, 2011, "26106"),
    ("removed or replaced", "single_year", 350 * M, 2012, 2012, "26106"),
    ("removed or replaced", "single_year", 350 * M, 2013, 2013, "26106"),
    ("new", "each_year", 20 * M, 2027, 2031, "MAP-21 20005(b)"),          # sec. 4: MAP-21 sec. 20005(b)(5)
])
# Enacted laws: (kind, amount, first FY, last FY) for every authorization stated in full in the law's text.
ENACTED = {
    "119-101 21st Century ROAD to Housing Act (sec. 208(e)(1))": (
        "https://www.congress.gov/119/bills/hr6644/BILLS-119hr6644enr.xml",
        [("each_year", 200 * M, 2027, 2031)], 1000 * M),
    "119-75 Consolidated Appropriations Act, 2026 (div. F, sec. 7070(b)-(d))": (
        "https://www.congress.gov/119/bills/hr7148/BILLS-119hr7148enr.xml",
        [("no_year", 3_198_552_000, None, None), ("no_year", 174_440_000, None, None),
         ("no_year", 7_800_000_000, None, None)], 11_172_992_000),
    "118-40 Extension of Continuing Appropriations and Other Matters Act (div. B, sec. 101(b))": (
        "https://www.congress.gov/118/bills/hr7463/BILLS-118hr7463enr.xml",
        [("single_year", 1_170_000_000, 2024, 2024), ("single_year", 3_170_000_000, 2025, 2025),
         ("single_year", 2_170_000_000, 2026, 2026), ("ongoing", 1_236_000_000, 2027, None)], 6_510_000_000),
}
REFERRED = {"Transportation and Infrastructure", "Ways and Means"}


def norm_target(r) -> str:
    if "20005" in r.target or "Moving Ahead" in r.target:
        return "MAP-21 20005(b)"
    m = re.search(r"(\d{5})", r.target)
    return m.group(1) if m else r.target


def key(f: flags.Flag) -> tuple:
    return (f.rule_id, f.evidence, f.bill_loc)


def main() -> int:
    cfg = config.load()
    fetch = Fetcher(cfg)
    out = cfg.var / "m10"
    checks = []
    # 1. H.R. 9036.
    data = fetch.get(BILL).path.read_bytes()
    a = analyze("H.R. 9036 (introduced).xml", data)
    write_report(a, out / "report")
    f = a.findings
    for name in ("ledger.csv", "ledger.json", "flags.json"):
        (out / name).write_text((out / "report" / name).read_text())
    got = sorted((r.change if r.change != "new, not placed" else "new", r.kind, r.amount, r.fy_start, r.fy_end,
                  norm_target(r)) for r in f.ledger)
    unresolved = [r for r in f.ledger if r.status == "UNRESOLVED"]
    new_total = sum(r.total or 0 for r in f.ledger if r.change != "removed or replaced")
    checks.append(("H.R. 9036: the ledger equals the hand-read answer key", got == HR9036 and not unresolved,
                   f"{len(f.ledger)} rows, {len(HR9036)} expected; unresolved {len(unresolved)}; new authorizations "
                   f"total ${new_total:,} over FY2027-2031" + ("" if got == HR9036 else
                   f"; missing {[x for x in HR9036 if x not in got]}, extra {[x for x in got if x not in HR9036]}")))
    # 1b. Removed authorizations are marked expired or in effect. In H.R. 9036 all seven had expired (FY2013), so none
    # is flagged as taking money away.
    removed = [r for r in f.ledger if r.change == "removed or replaced"]
    live = [x for x in f.flags if x.rule_id == "removes-live-authorization"]
    checks.append(("H.R. 9036: every removed authorization is marked expired, and none is flagged as still in effect",
                   len(removed) == 7 and all(r.in_effect == "expired" for r in removed) and not live,
                   f"{sum(r.in_effect == 'expired' for r in removed)} of {len(removed)} removed rows expired (last year "
                   f"FY{max((r.fy_end or 0) for r in removed)}; current FY{f.ledger[0].as_of}); live-removal flags: "
                   f"{len(live)}"))
    # 2. Three enacted laws.
    for name, (url, want, bounded) in ENACTED.items():
        text, _ = read_draft("law.xml", fetch.get(url).path.read_bytes())
        rows = flags.bill_ledger(parse_text(text))
        have = sorted((r.kind, r.amount, r.fy_start, r.fy_end) for r in rows)
        total = sum(r.total or 0 for r in rows)
        same = sorted(have, key=str) == sorted(want, key=str)
        checks.append((f"Enacted law {name}: ledger matches the law text", same and total == bounded,
                       f"{len(rows)} rows ({len(want)} expected), bounded total ${total:,} (law: ${bounded:,})"))
    # 3. Evidence on every flag.
    bare = [x for x in f.flags if not x.evidence.strip() or not x.bill_loc and x.flag != "referral"]
    checks.append(("Every flag carries an evidence quote and a bill location", not bare and f.flags,
                   f"{len(f.flags)} flags: " + ", ".join(f"{k} {v}" for k, v in sorted(Counter(x.flag for x in f.flags)
                                                                                    .items())) +
                   f"; without a quote or location: {len(bare)}"))
    # 4. Removing a rule removes its flags and nothing else.
    rules = flags.load_rules()
    parsed = parse_text(read_draft("b.xml", data)[0])
    base = flags.find(parsed, parsed.instructions, a.run, a.act, rules=rules, amended=_amended(a))
    full = Counter(key(x) for x in base.flags)
    bad, tried = [], 0
    for section in ("rules", "cross_cutting", "referral"):
        for k, r in enumerate(rules.get(section) or []):
            tried += 1
            fewer = copy.deepcopy(rules)
            del fewer[section][k]
            after = Counter(key(x) for x in flags.find(parsed, parsed.instructions, a.run, a.act, rules=fewer,
                                                       amended=_amended(a)).flags)
            expect = Counter({kk: v for kk, v in full.items() if kk[0] != r["id"]})
            if after != expect:
                bad.append(r["id"])
    checks.append(("Removing any one rule removes its flags and nothing else", not bad,
                   f"{tried} rules tried one at a time; differing: {bad or 'none'}"))
    # 5. Referral.
    top = [r["house"] for r in f.referral[:2]]
    checks.append(("Referral guess (heuristic): the bill's actual committees rank first", set(top) == REFERRED,
                   "ranked: " + ", ".join(f"{r['house']} ({r['score']})" for r in f.referral) + "; referred to: "
                   f"{', '.join(sorted(REFERRED))}"))
    present = [c["name"] for c in f.cross_cutting if c["present"]]
    lines = ["# M10 gate: flags and the authorization ledger", "",
             "Bill: H.R. 9036, American High-Speed Rail Act (introduced, 119th Congress), at release point "
             f"{a.release_point}. Ledger: {len(f.ledger)} rows. Flags: {len(f.flags)}. Cross-cutting requirements "
             f"referenced in the bill's new text: {', '.join(present) or 'none'}; absent: "
             f"{', '.join(c['name'] for c in f.cross_cutting if not c['present'])}.", "",
             "| Check | Result | Detail |", "| --- | --- | --- |"] + [
             f"| {n} | {'PASS' if ok else 'FAIL'} | {d} |" for n, ok, d in checks] + [
             "", f"Rule cites still marked verify first: {len(f.unverified)}."]
    (cfg.var / "m10_gate.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))
    return 0 if all(ok for _, ok, _ in checks) else 1


def _amended(a) -> list[str]:
    from ramseyer.analyze import amended_sections
    return amended_sections(a.run)


if __name__ == "__main__":
    sys.exit(main())
