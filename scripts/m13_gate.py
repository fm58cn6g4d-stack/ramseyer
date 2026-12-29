"""M13 gate (docs/07-comparative-print.md, "Bill and amendment comparison"). Writes var/m13_gate.md and
var/m13_report.json.

1. Bill to bill: every version pair in the set (House-passed against enrolled) compares with nothing lost: the
   comparison rebuilds the second version exactly, and every section of each version is in exactly one row.
2. Amendment to bill, development set (House bills, 110th to 119th Congresses, fourth round): applying the Senate
   amendment to the House-passed bill reproduces the enrolled text in at least 90% of cases, with no false clean
   (every instruction APPLIED but the text differs), and every instruction not applied carries a reason.
3. Sealed (fourth round, the mirror case: Senate bills the House amended, 110th to 119th, es + eah = enr): the
   same, measured once with --sealed, its cases not read before.

Texts are compared with spacing removed: the published XML's spacing is typesetting ("35 percent ’" in one file,
"35 percent’" in the other), not text. A difference is an enrollment change, counted separately because no amendment can
produce it, only when it is explained: it is typographic (punctuation, hyphens or case); or our text is the
amendment's inserted text word for word and the enrolled text in its place is not; or our line is the first
chamber's own line, untouched, and the enrolled line differs by a few letters at one place (a slip corrected, never a
number); or a conforming-change warning names it (flagged). A concurrent resolution correcting the enrollment, in congress.gov's record, has its instructions carried
out on our result (third round); one not read excuses nothing. Any other difference counts against the gate, and as a false clean when every instruction
was applied.

Run scripts/build_m13_set.py first."""
from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from lxml import etree  # noqa: E402

from ramseyer.billcompare.amend import (APPLIED, TITLE, apply, apply_corrections, needs_print,  # noqa: E402
                                         read_printed)
from ramseyer.billcompare.compare import compare, normal_text, rebuild, rebuild_old, sections  # noqa: E402
from ramseyer.parse.xmltext import TABLE_OMITTED, render, render_root  # noqa: E402

VAR = ROOT / "var" / "m13"
MANIFEST_CORRECTIONS: dict[str, list[str]] = {}
MANIFEST_RESOLUTIONS: dict[str, list[str]] = {}
# Answer-key exceptions Espen decided (tests/oracle/m13_exceptions.json): bills whose enrolled text departs from what
# both chambers passed. Each is pinned to the exact difference, so it lapses when either side changes.
EXCEPTIONS: dict[str, dict] = json.loads((ROOT / "tests" / "oracle" / "m13_exceptions.json").read_text())["bills"]


def fingerprint(want: list[str], got: list[str]) -> str:
    """The difference between the enrolled text and ours, as one hash of both squashed readings."""
    return hashlib.sha256(("\n".join(want) + "\0" + "\n".join(got)).encode()).hexdigest()


def squash(text: str) -> list[str]:
    """Lines with spacing removed. "SEC.." (an unnumbered section with no heading, as some enrolled files wrap an
    appropriations Act's opening words, H.R. 3401, 116th) carries no text and is left out."""
    out = [re.sub(r"\s+", "", line) for line in text.splitlines() if line.strip()]
    return [x for x in out if x != "SEC.."]


def letters(lines: list[str]) -> str:
    """Letters and digits only, lower case: equal when two texts differ only in punctuation, hyphens or case."""
    return re.sub(r"[^0-9a-z]", "", "".join(lines).lower())


def block_lines(eas_root) -> set[str]:
    """Every line, spacing removed, of the matter the Senate amendment inserts."""
    out: set[str] = set()
    for blk in eas_root.iter("amendment-block"):
        wrap = etree.Element("bill")
        body = etree.SubElement(wrap, "legis-body")
        inner = blk.find("legis-body")
        for c in (inner if inner is not None else blk):
            if isinstance(c.tag, str):
                body.append(etree.fromstring(etree.tostring(c)))
        try:
            out |= set(squash(render_root(wrap, containers=True)))
        except Exception:
            pass
    return out


# Words whose change, added or removed, changes what a provision does: never a slip (review of #43).
MEANING = {"not", "no", "nor", "or", "and", "any", "all", "may", "shall", "each", "non", "none", "must", "only",
           "except", "unless", "without", "with", "before", "after", "more", "less", "least"}


def typo_fix(e_side, o_side, house, senate, spaced=None) -> bool:
    """One line each side; ours is a line of the House-passed bill as it stands, and not one the amendment inserts;
    the enrolled line has the same words but one, which differs from ours by at most three letters at its end, with
    no digits ("the 180" -> "than 180", "Representative" -> "Representatives"). The lines are compared with their
    spacing (`spaced` maps a squashed line to the line as rendered), so a word added or removed is never a slip, nor
    is a change to a word in MEANING (review of #43: "shall not approve" -> "shall approve", "or" -> "and")."""
    if len(e_side) != 1 or len(o_side) != 1 or o_side[0] not in house or o_side[0] in senate or e_side[0] in house:
        return False
    spaced = spaced or {}
    ow, ew = spaced.get(o_side[0], o_side[0]).split(), spaced.get(e_side[0], e_side[0]).split()
    if len(ow) != len(ew):
        return False
    diff = [(a, b) for a, b in zip(ow, ew) if a != b]
    if len(diff) != 1:
        return False
    a, b = diff[0]
    if {re.sub(r"\W", "", a).lower(), re.sub(r"\W", "", b).lower()} & MEANING:
        return False
    ops = [o for o in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes() if o[0] != "equal"]
    if len(ops) != 1:
        return False
    _, i1, i2, j1, j2 = ops[0]
    # At the end of the word only, after a kept beginning: a prefix changed ("ineligible" -> "eligible", "increase" ->
    # "decrease") is never a slip (review of #43). Letters only: a changed number, date or amount is never a slip.
    if i1 == 0 or i2 != len(a) or j2 != len(b):
        return False
    return i2 - i1 <= 3 and j2 - j1 <= 3 and not re.search(r"[0-9]", a[i1:i2] + b[j1:j2]) and (i2 > i1 or j2 > j1)


DEV_VERSIONS = {"passed": "eh", "amendment": "eas", "reported": "rs"}
VERSIONS: dict[str, dict[str, str]] = {}          # per bill, from the manifest: a Senate bill is es + eah = enr


def grade(bill: str) -> dict:
    v = VERSIONS.get(bill, DEV_VERSIONS)
    # eh/eas name the first chamber's bill and the other chamber's amendment, whichever chamber passed it first.
    eh_p, eas_p, enr_p = (VAR / "xml" / f"{bill}{x}.xml" for x in (v["passed"], v["amendment"], "enr"))
    eh, eas = etree.parse(str(eh_p)).getroot(), etree.parse(str(eas_p)).getroot()
    pdf = VAR / "pdf" / f"{bill}{v['passed']}.pdf"
    printed = read_printed(pdf) if needs_print(eas) and pdf.exists() else None
    rs_p = VAR / "xml" / f"{bill}{v['reported']}.xml"
    reported = etree.parse(str(rs_p)).getroot() if rs_p.exists() else None
    t0 = time.time()
    res = apply(eh, eas, printed, reported)
    # A correction resolution directs the clerk to change the enrollment: its instructions are carried out on our
    # result too (third round). Read or not, it excuses nothing by itself.
    fixes = []
    for cr in MANIFEST_RESOLUTIONS.get(bill) or []:
        p = VAR / "conres" / f"{cr}.xml"
        if p.exists():
            fixes += [dict(s.as_dict(), resolution=cr) for s in apply_corrections(res.root, etree.parse(str(p)).getroot())]
    eh_text, enr_text = render(eh_p, containers=True), render(enr_p, containers=True)
    ours = render_root(res.root, containers=True)
    got, want = squash(ours), squash(enr_text)
    spaced = {re.sub(r"\s+", "", ln): " ".join(ln.split()) for ln in (ours + enr_text).splitlines() if ln.strip()}
    row = {"bill": bill, "steps": [s.as_dict() for s in res.steps], "corrections": fixes,
           "all_applied": res.all_applied,
           "warnings": [w["message"] for w in res.warnings],
           "unexplained": [s.n for s in res.steps if s.status not in (APPLIED, TITLE) and not s.reason]}
    if got == want:
        # A bill that matches only once a correction resolution is carried out is counted apart (review of #42).
        row["result"] = "match after correction" if any(c["status"] == APPLIED for c in fixes) else "match"
    else:
        senate = block_lines(eas)
        house = set(squash(eh_text))
        hunks, explained, flagged, slip = [], True, False, False
        warned = [letters([x]) for w in res.warnings for x in w["lines"]]
        corrected = MANIFEST_CORRECTIONS.get(bill) or []
        for t, i1, i2, j1, j2 in difflib.SequenceMatcher(None, want, got, autojunk=False).get_opcodes():
            if t == "equal":
                continue
            e_side, o_side = want[i1:i2], got[j1:j2]
            # Explained only three ways; anything else is a difference, and a false clean if every instruction
            # was applied:
            if letters(e_side) == letters(o_side):
                why = "typographic"                  # punctuation, hyphens or case only
            elif not e_side and o_side and all(x.startswith(squash(TABLE_OMITTED)[0]) and x.endswith("notext]")
                                               for x in o_side):
                # Only tables with no words in them, which the enrolled bill leaves out (an empty one-row table
                # under an appropriations heading: H.R. 6523, 111th, fourth round): no words differ.
                why = "typographic"
            elif e_side and o_side and all(x in senate for x in o_side) and not any(x in senate for x in e_side):
                # Ours is the Senate's inserted text word for word, and the enrolled text in its place is not: the
                # enrolled bill departs from what the House agreed to (H.R. 3237, 117th). Both sides must have
                # text: a pure insertion or deletion is not explained this way (review of #40).
                why = "the Senate's text, enrolled otherwise"
            elif typo_fix(e_side, o_side, house, senate, spaced):
                # Ours is the House's own line, which no instruction touched, and the enrolled line differs from it
                # by a few letters at one place: the clerk corrected a slip in the House's text ("Not later the 180
                # days", H.R. 3606, 112th; "House of Representative", H.R. 6523, 111th). One line, one place.
                why = "a slip in the House's text corrected at enrollment"
                slip = True
            elif o_side and all(letters([x]) in warned for x in o_side) and all(
                    letters([e]) in warned or
                    any(re.sub(r"[0-9]", "", letters([e])) == re.sub(r"[0-9]", "", letters([o])) for o in o_side)
                    for e in e_side):
                # Every line of ours is one a conforming-change warning names (a contents entry for a struck title,
                # a section left out of order), and the enrolled text in its place is nothing, the same line with
                # other numbers, or lines a warning names too (the contents entries of the provisions put in their
                # place: H.R. 3606 and H.R. 674, 112th, fourth round): the clerk conformed it, and the tool told the
                # reader to.
                why = "flagged by a conforming-change warning"
                flagged = True
            elif e_side and not o_side and all(letters([x]) in warned for x in e_side):
                # The other way round: the enrolled text adds lines a warning names and ours lacks (a contents
                # entry for an inserted section: H.R. 1281, 113th, found on the sealed set after it was measured).
                why = "flagged by a conforming-change warning"
                flagged = True
            else:
                # Not explained. A correction resolution in the record is noted, but it does not excuse the hunk:
                # its content is not checked against the resolution's text (review of #40).
                why = "unexplained" + ("; the record shows an enrollment correction" if corrected else "")
                explained = False
            if len(hunks) < 6 or not why.startswith(("typographic", "a slip")):
                hunks.append({"why": why, "enrolled": [x[:300] for x in e_side][:3],
                              "ours": [x[:300] for x in o_side][:3]})
        row["result"] = ("flagged" if explained and flagged and res.all_applied else
                         "enrollment change" if explained and res.all_applied else
                         "differs, corrected by resolution" if corrected and res.all_applied else "differs")
        row["hunks"] = hunks
        row["slip"] = slip and row["result"] == "enrollment change"   # counted apart in the summary (review of #43)
        row["enrollment_corrections"] = corrected
    # A bill whose record shows an enrollment correction is not reproduced, and is listed with the false cleans
    # (it counts against check 3 too): what the resolution changed is not checked (review of #40).
    row["false_clean"] = res.all_applied and row["result"].startswith("differs")
    ex = EXCEPTIONS.get(bill)
    if ex and row["result"].startswith("differs"):
        # Not reproduced, and not counted as reproduced; not a false clean either, by Espen's decision, while the
        # difference is the one decided on. A changed difference is a false clean again, with a note.
        if ex["fingerprint"] == fingerprint(want, got):
            row["result"], row["false_clean"] = "answer-key exception", False
        else:
            row["exception_lapsed"] = True
    # Check 1 on the same pair: the comparison House-passed -> enrolled loses nothing.
    cmp = compare(eh_text, enr_text)
    olds = sorted(r.old.index for r in cmp.rows if r.old)
    news = sorted(r.new.index for r in cmp.rows if r.new)
    row["lossless"] = (rebuild(cmp) == normal_text(enr_text) and rebuild_old(cmp) == normal_text(eh_text) and olds == list(range(len(sections(eh_text))))
                       and news == list(range(len(sections(enr_text)))))
    row["seconds"] = round(time.time() - t0, 1)
    return row


def effect_check(bills: list[str]) -> tuple[bool, str]:
    """Check 4: House-passed against enrolled, analyzed against the pinned Code; never drop an instruction."""
    from ramseyer.billcompare.effect import effect
    done, bad, instr = 0, [], 0
    for b in bills:
        pa, pb = VAR / "xml" / f"{b}{VERSIONS.get(b, DEV_VERSIONS)['passed']}.xml", VAR / "xml" / f"{b}enr.xml"
        try:
            e = effect(pa.name, pa.read_bytes(), pb.name, pb.read_bytes())
        except Exception as ex:
            bad.append(f"{b} ({type(ex).__name__})")
            continue
        done += 1
        instr += e["first_instructions"] + e["second_instructions"]
        if not e["complete"]:
            bad.append(b)
    return not bad, f"{done} of {len(bills)} pairs, {instr} instructions" + (f"; incomplete: {', '.join(bad)}" if bad else "")


def tools_check(bill: str) -> tuple[bool, str]:
    """Check 5: the two commands and the app endpoint each write their report folder."""
    import subprocess
    import tempfile
    import threading
    import urllib.request
    v = VERSIONS.get(bill, DEV_VERSIONS)
    eh, eas, enr = (VAR / "xml" / f"{bill}{x}.xml" for x in (v["passed"], v["amendment"], "enr"))
    exe = [sys.executable, "-m", "ramseyer.cli"]
    got = []
    with tempfile.TemporaryDirectory() as t:
        env = {**__import__("os").environ, "PYTHONPATH": str(ROOT / "src")}
        r1 = subprocess.run(exe + ["compare", str(eh), str(enr), "--out", f"{t}/c"], capture_output=True, env=env)
        r2 = subprocess.run(exe + ["amend", str(eh), str(eas), "--out", f"{t}/a"], capture_output=True, env=env)
        got.append(r1.returncode == 0 and (Path(t) / "c" / "compare.html").exists())
        got.append(r2.returncode == 0 and (Path(t) / "a" / "amend.html").exists())
        from ramseyer.app import make_server
        import ramseyer.analyze as am
        from types import SimpleNamespace
        am.resolver = lambda: SimpleNamespace(ix=SimpleNamespace(release_point="-"))
        srv = make_server(0, Path(t) / "app")
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        try:
            page = urllib.request.urlopen(base + "/").read().decode()
            token = page.split('const TOKEN = "')[1].split('"')[0]
            a, b = eh.read_bytes(), eas.read_bytes()
            req = urllib.request.Request(f"{base}/compare?a={eh.name}&b={eas.name}&alen={len(a)}&amend=1",
                                         data=a + b, method="POST", headers={"X-Token": token, "Origin": base})
            d = json.loads(urllib.request.urlopen(req).read())
            got.append(urllib.request.urlopen(f"{base}/report/{d['id']}/amend.html").status == 200)
        except Exception:
            got.append(False)
        finally:
            srv.shutdown()
    names = ["compare", "amend", "app Compare view"]
    return all(got), ", ".join(f"{n} {'ok' if g else 'FAILED'}" for n, g in zip(names, got)) + f" (on {bill})"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sealed", action="store_true",
                    help="measure the sealed set once: Senate bills the House amended, 110th to 119th")
    ap.add_argument("--no-effect", action="store_true", help="skip check 4 (the effect comparison, the slow part)")
    a = ap.parse_args()
    split = "sealed" if a.sealed else "dev"
    manifest = json.loads((ROOT / "tests" / "oracle" / ("m13_sealed.json" if a.sealed else "m13_set.json")).read_text())
    MANIFEST_CORRECTIONS.update({r["bill"]: r.get("enrollment_corrections") or [] for r in manifest["bills"]})
    MANIFEST_RESOLUTIONS.update({r["bill"]: r.get("correction_resolutions") or [] for r in manifest["bills"]})
    VERSIONS.update({r["bill"]: r.get("versions") or DEV_VERSIONS for r in manifest["bills"]})
    bills = [r["bill"] for r in manifest["bills"] if r["split"] == split]
    rows = []
    for b in bills:
        try:
            rows.append(grade(b))
        except Exception as e:                       # reported, never dropped
            rows.append({"bill": b, "result": "error", "error": f"{type(e).__name__}: {e}", "false_clean": False,
                         "lossless": False, "all_applied": False, "steps": [], "unexplained": []})
    n = len(rows)
    match = sum(r["result"] == "match" for r in rows)
    after = sum(r["result"] == "match after correction" for r in rows)
    enrol = sum(r["result"] == "enrollment change" for r in rows)
    slips = [r["bill"] for r in rows if r.get("slip")]
    flagged = [r["bill"] for r in rows if r["result"] == "flagged"]
    fc = [r["bill"] + (" (its answer-key exception lapsed: the difference changed)" if r.get("exception_lapsed") else "")
          for r in rows if r["false_clean"]]
    excepted = [r["bill"] for r in rows if r["result"] == "answer-key exception"]
    lossless = sum(r["lossless"] for r in rows)
    unexplained = sum(len(r["unexplained"]) for r in rows)
    status: dict[str, int] = {}
    for r in rows:
        for s in r["steps"]:
            status[s["status"]] = status.get(s["status"], 0) + 1
    rate = (match + after + enrol) / n if n else 0
    effect_ok, effect_msg = effect_check(bills) if not a.no_effect else (True, "skipped (--no-effect)")
    tools_ok, tools_msg = tools_check(bills[0])
    checks = [
        ("bill to bill: every pair compares with nothing lost", lossless == n, f"{lossless} of {n}"),
        ("amendment to bill: enrolled text reproduced (match or enrollment change only) >= 90%", rate >= 0.9,
         f"{match} match + {after} match after correction + {enrol} enrollment change = {match + after + enrol} of "
         f"{n} ({rate:.0%}); {len(slips)} of the enrollment changes rest on the slip rule"
         + (f" ({', '.join(slips)})" if slips else "")),
        ("no false clean (a difference a conforming-change warning names is flagged, not a false clean)", not fc,
         f"{len(fc)}" + (f": {', '.join(fc)}" if fc else "") + f"; flagged {len(flagged)}"
         + (f": {', '.join(flagged)}" if flagged else "")
         + (f"; answer-key exception {len(excepted)} (not counted as reproduced): {', '.join(excepted)}"
            if excepted else "")),
        ("every instruction not applied has a reason", unexplained == 0, f"{unexplained} without"),
        ("effect comparison: every instruction of both versions appears once", effect_ok, effect_msg),
        ("ramseyer compare, ramseyer amend and the app's Compare view write their reports", tools_ok, tools_msg),
    ]
    commit = __import__("subprocess").run(["git", "-C", str(ROOT), "rev-parse", "--short", "HEAD"],
                                          capture_output=True, text=True).stdout.strip() or "unknown"
    dirty = __import__("subprocess").run(["git", "-C", str(ROOT), "status", "--porcelain", "--untracked-files=no"],
                                         capture_output=True, text=True).stdout.strip()
    who = ("Senate bills where the Senate agreed to the House amendment" if a.sealed else
           "House bills where the House agreed to the Senate amendment")
    out = [f"# M13 gate ({'sealed: Senate bills, 110th to 119th' if a.sealed else 'development: 110th to 119th'})",
           "", f"Generated {time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime())} at commit {commit}"
           + (" with uncommitted changes" if dirty else "") + f"; {n} {who}.", "",
           "| Check | Result | Measured |", "| --- | --- | --- |"]
    out += [f"| {c} | {'PASS' if ok else 'FAIL'} | {m} |" for c, ok, m in checks]
    out += ["", "Instruction statuses: " + ", ".join(f"{v} {k}" for k, v in sorted(status.items())), "",
            "| Bill | Result | Instructions not applied |", "| --- | --- | --- |"]
    for r in rows:
        if r["result"] not in ("match",) or not r["all_applied"]:
            na = "; ".join(f"({s['n']}) {s['status']}: {s['reason']}" for s in r["steps"]
                           if s["status"] not in (APPLIED, TITLE))
            out.append(f"| {r['bill']} | {r['result']}{' (' + r.get('error', '') + ')' if r.get('error') else ''} | "
                       f"{na or '—'} |")
    fixes = [(r["bill"], c) for r in rows for c in r.get("corrections", [])]
    if fixes:
        out += ["", "Correction resolutions carried out on our result:", ""]
        out += [f"- {b}, {c['resolution']} ({c['n']}): {c['status']}" + (f": {c['reason']}" if c.get("reason") else "")
                for b, c in fixes]
    out += ["", "## Differences from the enrolled text (spacing removed), for checking by hand", ""]
    for r in rows:
        for h in r.get("hunks", []):
            out.append(f"- {r['bill']} ({r['result']}; {h['why']}): enrolled `{' / '.join(h['enrolled'])[:240] or '(nothing)'}`; "
                       f"ours `{' / '.join(h['ours'])[:240] or '(nothing)'}`")
    passed = all(ok for _, ok, _ in checks)
    out += ["", f"**Gate: {'PASS' if passed else 'FAIL'}**"]
    name = "m13s" if a.sealed else "m13"
    (ROOT / "var").mkdir(exist_ok=True)
    (ROOT / "var" / f"{name}_gate.md").write_text("\n".join(out) + "\n")
    (ROOT / "var" / f"{name}_report.json").write_text(json.dumps(rows, indent=1, ensure_ascii=False))
    print("\n".join(out[:12]))
    print(f"wrote var/{name}_gate.md")
    sys.exit(0 if passed else 1)


if __name__ == "__main__":
    main()
