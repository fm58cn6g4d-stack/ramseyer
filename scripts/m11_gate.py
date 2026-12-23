"""M11 gate (docs/10-model-fallback.md; docs/00-build-plan.md: "Residue handled by propose-then-verify; log, cache and
budget caps working").

Part 1, always, offline: the residue the M6 tuning run left (var/m6_traces.jsonl), by kind.
Part 2, always, offline: the fallback's mechanics on the red team's synthetic index (placeholder statute text) with a
fake model: a good proposal is verified and applied; every kind of bad proposal is rejected, retried with its reason,
escalated, then NEEDS_HUMAN, and never applied; suggestions are never applied; off or declined sends nothing; the
cache replays at zero calls; the budget cap stops calls; one shape is one call; the log has a line per item; the
residue report runs.
Part 3, with --live (needs an Anthropic credential; sends the tuning laws' residue, which is enacted law, not a
draft): the M6 tuning gate rerun with the fallback on (scripts/m6_gate.py --fallback), compared with the M6
baseline; every section a verified proposal reached is graded against OLRC's next release point.

Run:  .venv/bin/python scripts/m11_gate.py [--live]
Writes var/m11_gate.md.
"""
from __future__ import annotations

import argparse
import collections
import importlib.util
import json
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

from ramseyer import config, fallback
from ramseyer.data.index import Index
from ramseyer.data.indexer import Indexer
from ramseyer.dryrun.predict import run_bill
from ramseyer.fallback.client import FakeProposer
from ramseyer.fallback.report import report
from ramseyer.parse import parse_text
from ramseyer.resolve.popular import norm_name
from ramseyer.resolve.resolver import Resolver

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("synthetic", ROOT / "redteam" / "synthetic.py")
synthetic = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(synthetic)

HEAD = "SEC. 2. AMENDMENTS.\n"
A = ("(a) Section 101(b) of title 98, United States Code, is amended so as to strike “$1,000,000” and put in its "
     "place “$2,000,000”.\n")
B = ("(b) Section 102(a) of title 98, United States Code, is amended by striking “consult the Secretray” and "
     "inserting “notify the Secretary”.\n")
C = ("(c) Section 301 of the Unlisted Program Act is amended by striking “carry out the alpha program” and "
     "inserting “carry out the gamma program”.\n")
D = ("(d) Section 101(b) of title 98, United States Code, is amended so as to put “ or more” after "
     "“$1,000,000”.\n")


def edit(op, **kw):
    e = dict(op=op, target="", path=[], find_quote=-1, through_quote=-1, insert_quote=-1, insert_block=False,
             unit="", redesignate_from=[], redesignate_to=[], occurrence="first")
    return {**e, **kw}


def answer(item_id, edits=(), candidate=-1, intended="", status="proposed"):
    return dict(item_id=item_id, status=status, reason="gate", edits=list(edits), candidate=candidate,
                intended_text=intended)


GOOD = {"sec2.a#0": answer("sec2.a#0", [edit("STRIKE_INSERT", find_quote=0, insert_quote=1)]),
        "sec2.b#0": answer("sec2.b#0", intended="consult the Secretary"),
        "sec2.c#0": answer("sec2.c#0", candidate=0)}
BAD = {   # name: (answer for sec2.a#0, what the rejection must say)
    "quotation that does not exist": (answer("sec2.a#0", [edit("STRIKE_INSERT", find_quote=0, insert_quote=7)]),
                                      "does not exist"),
    "quotations swapped (struck words not in the Code)": (
        answer("sec2.a#0", [edit("STRIKE_INSERT", find_quote=1, insert_quote=0)]), "NOT_FOUND"),
    "section not in the index": (answer("sec2.a#0", [edit("STRIKE_INSERT", find_quote=0, insert_quote=1,
                                                          target="section 999 of title 98, United States Code")]),
                                 "does not resolve"),
    "malformed unit label": (answer("sec2.a#0", [edit("STRIKE_INSERT", find_quote=0, insert_quote=1, path=["b"])]),
                             "path labels"),
    "op without the words it needs": (answer("sec2.a#0", [edit("STRIKE")]), "needs find"),
    "block that does not exist": (answer("sec2.a#0", [edit("ADD_END", insert_block=True)]), "no block"),
    "unit the section does not have": (answer("sec2.a#0", [edit("STRIKE_UNIT", unit="subsection (z)")]),
                                       "STRIKE_UNIT"),
    "answer outside the schema": ({"edits": "free text"}, "schema"),
    "model declines": (None, "declined"),
}


def replying(table):
    def ans(prompt, model):
        ids = [ln.split()[1] for ln in prompt.splitlines() if ln.startswith("Item ")]
        return {"answers": [table[i] for i in ids if i in table]}
    return ans


def residue_part() -> tuple[list[str], dict]:
    traces = config.VAR / "m6_traces.jsonl"
    if not traces.exists():
        return [f"- {traces} not found: run scripts/m6_gate.py first"], {}
    st, kinds, n = collections.Counter(), collections.Counter(), 0
    for line in traces.open():
        r = json.loads(line)
        n += 1
        st[r["status"]] += 1
        if r["op"] == "UNPARSED" and r.get("resolution") in ("CODIFIED", "UNKNOWN"):
            kinds["unparsed (target in the Code or unknown)"] += 1
        elif r.get("resolution") == "UNKNOWN" and r.get("find"):
            kinds["unresolved (text edit, target UNKNOWN)"] += 1
        elif r["status"] == "NOT_FOUND" and r["op"] != "UNPARSED":
            kinds["not_found"] += 1
    total = sum(kinds.values())
    out = [f"- M6 tuning run (var/m6_traces.jsonl): {n} instruction traces; residue the fallback takes: "
           + ", ".join(f"{k} {v}" for k, v in kinds.items()) + f"; {total} in all ({total / n:.1%} of traces)."]
    return out, dict(traces=n, residue=total, **kinds)


def mechanics_part() -> list[tuple[str, bool, str]]:
    d = Path(tempfile.mkdtemp(prefix="m11_"))
    z = d / "1-1.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("usc98.xml", synthetic.t98())
        zf.writestr("usc99.xml", synthetic.t99())
    ix = Indexer(d / "synthetic.sqlite")
    ix.mark_complete(ix.load_release_point(z, "1-1", None, "synthetic", log=lambda s: None))
    res = Resolver(Index(d / "synthetic.sqlite", "1-1"), {norm_name("Placeholder Act"): [{"identities": ["pl:150-7"]}]},
                   {})
    n = [0]

    def settings(**kw):
        n[0] += 1
        fallback.reset_confirmation()
        s = fallback.Settings(enabled=True, cache_path=d / f"cache{n[0]}.sqlite", log_path=d / f"log{n[0]}.jsonl",
                              prices={"draft": (2.0, 10.0), "big": (4.0, 20.0)}, draft_model="draft",
                              escalate_model="big")
        for k, v in kw.items():
            setattr(s, k, v)
        return s

    def go(s, proposer, draft, confirm=None):
        p = parse_text(draft)
        run = run_bill(p.instructions, res, res.ix)
        return fallback.run_fallback(p, p.instructions, run, res, res.ix, s, proposer, run_bill, "gate", confirm)

    checks = []
    fake = FakeProposer(replying(GOOD))
    r = go(settings(), fake, HEAD + A + B + C)
    out = {o.item_id: o for o in r.outcomes}
    rerun = run_bill(r.instructions, res, res.ix)
    pred = {p.identifier: p for p in rerun.predictions}
    applied = "$2,000,000" in (pred["/us/usc/t98/s101"].text or "")
    checks.append(("A good reading of an unparsed instruction is verified, applied, and its words are the bill's",
                   out["sec2.a#0"].outcome == "VERIFIED" and applied and
                   [(i.find, i.replace) for i in r.instructions if "~m" in i.id] == [("$1,000,000", "$2,000,000")],
                   out["sec2.a#0"].detail))
    kept = [i.find for i in r.instructions if i.id in ("sec2.b#0", "sec2.c#0")]
    checks.append(("Suggestions (NOT_FOUND, unresolved target) are shown, never applied",
                   out["sec2.b#0"].outcome == out["sec2.c#0"].outcome == "SUGGESTED" and
                   kept == ["consult the Secretray", "carry out the alpha program"],
                   f"{out['sec2.b#0'].detail[:90]} | {out['sec2.c#0'].detail[:90]}"))
    rejected, lines = 0, []
    for name, (bad, why) in BAD.items():
        fake = FakeProposer((lambda b: lambda prompt, model: None if b is None else
                             {"answers": [b]} if "item_id" in b else b)(bad))
        rr = go(settings(), fake, HEAD + A)
        o = rr.outcomes[0]
        ok = (o.outcome == "NEEDS_HUMAN" and why in o.detail and [m for m, _ in fake.calls] == ["draft", "draft", "big"]
              and "failed the check" in fake.calls[1][1] and [i.op for i in rr.instructions] == ["UNPARSED"])
        rejected += ok
        if not ok:
            lines.append(f"{name}: {o.outcome} {o.detail[:120]} calls={[m for m, _ in fake.calls]}")
    checks.append((f"Every bad proposal is rejected, retried with its reason, escalated, then NEEDS_HUMAN, never "
                   f"applied ({len(BAD)} kinds)", rejected == len(BAD),
                   f"{rejected}/{len(BAD)} rejected" + ("; " + "; ".join(lines) if lines else "")))
    fake = FakeProposer(replying({"sec2.a#0": answer("sec2.a#0", status="cannot_tell")}))
    o = go(settings(), fake, HEAD + A).outcomes[0]
    checks.append(("A model that cannot tell is not asked again (no guess invited); the item needs a person",
                   len(fake.calls) == 1 and o.outcome == "NEEDS_HUMAN", o.detail[:120]))
    fake = FakeProposer(replying({"sec2.b#0": answer("sec2.b#0", intended="consult the Secretary of Lorem")}))
    o = go(settings(), fake, HEAD + B).outcomes[0]
    checks.append(("Words the model invents for a NOT_FOUND note are rejected", o.outcome == "NEEDS_HUMAN" and
                   "does not occur" in o.detail, o.detail[:120]))
    s = settings()
    fake = FakeProposer(replying(GOOD))
    s.enabled = False
    off = go(s, fake, HEAD + A + B + C)
    s.enabled = True
    asked = []
    declined = go(s, fake, HEAD + A + B + C, confirm=lambda m: asked.append(m) or False)
    checks.append(("Off, or declined at the one confirmation, sends nothing", not fake.calls and len(asked) == 1 and
                   off.off_reason == "model fallback is off" and declined.off_reason.startswith("the user declined"),
                   f"calls {len(fake.calls)}; asked {len(asked)}: {asked[0][:100] if asked else ''}"))
    s = settings()
    fake = FakeProposer(replying(GOOD))
    first = go(s, fake, HEAD + A + B + C)
    calls = len(fake.calls)
    second = go(s, fake, HEAD + A + B + C)
    checks.append(("The cache replays a bill at zero calls with the same outcomes",
                   len(fake.calls) == calls and second.metrics["cached"] == 3 and
                   [o.outcome for o in first.outcomes] == [o.outcome for o in second.outcomes],
                   f"first run {calls} call(s), second {len(fake.calls) - calls}; cached {second.metrics['cached']}"))
    fake = FakeProposer(replying(GOOD))
    capped = go(settings(max_tokens_per_bill=1000), fake, HEAD + A + B + C)
    fake2 = FakeProposer(replying(GOOD), tokens_per_call=(100_000, 50_000))
    dollars = go(settings(max_dollars_per_bill=0.5), fake2, HEAD + A + B + C)
    checks.append(("The per-bill token and dollar caps stop calls and mark the rest NEEDS_HUMAN",
                   len(fake.calls) == 1 and sum("budget" in o.detail for o in capped.outcomes) == 2 and
                   len(fake2.calls) == 1 and sum("budget" in o.detail for o in dollars.outcomes) == 2,
                   f"token cap: {len(fake.calls)} call; dollar cap: {len(fake2.calls)} call, "
                   f"${dollars.metrics['dollars']}"))
    draft = HEAD + "".join(f"({x}) Section 10{k}(a) of title 98, United States Code, is amended so as to strike “The "
                           f"Board” and put in its place “The Lorem Board”.\n" for x, k in (("a", 1), ("b", 2), ("c", 3)))
    fake = FakeProposer(replying({f"sec2.{x}#0": answer(f"sec2.{x}#0", [edit("STRIKE_INSERT", find_quote=0,
                                                                              insert_quote=1)]) for x in "abc"}))
    cl = go(settings(), fake, draft)
    checks.append(("Residue of one shape goes in one call", len(fake.calls) == 1 and cl.metrics["verified"] == 3,
                   f"{cl.metrics['residue']} items, {len(fake.calls)} call, {cl.metrics['verified']} verified"))
    # Review of #37: a reading must match the words, not only run.
    wrong = {"INSERT_BEFORE for 'after'": edit("INSERT_BEFORE", find_quote=1, insert_quote=0),
             "occurrence 'each' the instruction does not say": edit("INSERT_AFTER", find_quote=1, insert_quote=0,
                                                                    occurrence="each")}
    rej = {k: go(settings(), FakeProposer(replying({"sec2.d#0": answer("sec2.d#0", [e])})), HEAD + D).outcomes[0]
           for k, e in wrong.items()}
    right = go(settings(), FakeProposer(replying({"sec2.d#0": answer("sec2.d#0", [edit(
        "INSERT_AFTER", find_quote=1, insert_quote=0)])})), HEAD + D).outcomes[0]
    checks.append(("A reading that runs but does not match the instruction's words is rejected",
                   all(o.outcome == "NEEDS_HUMAN" for o in rej.values()) and right.outcome == "VERIFIED",
                   "; ".join(f"{k}: {o.outcome}" for k, o in rej.items()) + f"; the right reading: {right.outcome}"))
    # Review of #37: readings verified one at a time are checked together before use.
    both = go(settings(), FakeProposer(replying({"sec2.a#0": GOOD["sec2.a#0"], "sec2.d#0": answer(
        "sec2.d#0", [edit("INSERT_AFTER", find_quote=1, insert_quote=0)])})), HEAD + A + D)
    bo = {o.item_id: o.outcome for o in both.outcomes}
    checks.append(("Two readings that each pass alone but clash together: the clashing one is withdrawn",
                   bo == {"sec2.a#0": "VERIFIED", "sec2.d#0": "NEEDS_HUMAN"} and
                   not any(i.id.startswith("sec2.d#0~m") for i in both.instructions), str(bo)))
    s = settings()
    go(s, FakeProposer(replying(GOOD)), HEAD + A + B + C)
    log = [json.loads(x) for x in s.log_path.read_text().splitlines()]
    text, _ = report(s.log_path, d / "candidates")
    checks.append(("The residue log has one line per item, and the residue report reads it",
                   [x["item"] for x in log] == ["sec2.a#0", "sec2.b#0", "sec2.c#0"] and "3 distinct items" in text,
                   text.splitlines()[0]))
    return checks


def live_part(show: list[str]) -> list[tuple[str, bool, str]]:
    t0 = time.monotonic()
    p = subprocess.run([sys.executable, str(ROOT / "scripts" / "m6_gate.py"), "--fallback"], capture_output=True,
                       text=True)
    show.append(f"- scripts/m6_gate.py --fallback: exit {p.returncode}, {time.monotonic() - t0:.0f} s")
    var = config.VAR
    base = json.loads((ROOT / "tests" / "oracle" / "m6_baseline.json").read_text())["metrics"]
    rep = json.loads((var / "m6_fallback_report.json").read_text())
    stats = json.loads((var / "m6_fallback_fallback.json").read_text())
    m = rep["metrics"]
    outs = {(o["pl"], o["identifier"]): o for o in rep["outcomes"]}
    reached = [(pl, s) for pl, x in stats.items() for s in x.get("sections", [])]
    graded = collections.Counter(outs[k]["outcome"] if k in outs else "not graded" for k in reached)
    tot = collections.Counter()
    for x in stats.values():
        for k in ("residue", "calls", "tokens", "verified", "suggested", "needs_human", "cached"):
            tot[k] += x.get(k) or 0
        tot["dollars"] += x.get("dollars") or 0
    handled = [o for x in stats.values() for o in x["outcomes"] if o["attempts"]]
    escal = sum(o["attempts"] == 3 for o in handled)
    over = [pl for pl, x in stats.items() if (x.get("tokens") or 0) > 400_000 or (x.get("dollars") or 0) > 3.0]
    show += [f"- Fallback over {len(stats)} laws: residue {tot['residue']}, verified {tot['verified']}, suggested "
             f"{tot['suggested']}, needs a person {tot['needs_human']}; {tot['calls']} calls, {tot['tokens']} tokens "
             f"({tot['tokens'] // max(1, len(stats))} per law), ${tot['dollars']:.2f}; verified-proposal rate "
             f"{(tot['verified'] + tot['suggested']) / len(handled):.1%} of {len(handled)} tried; escalation rate "
             f"{escal / len(handled):.1%}" if handled else "- no residue was sent",
             f"- Sections reached by verified proposals, graded against R_after: " +
             ", ".join(f"{k} {v}" for k, v in graded.most_common())]
    return [
        ("Verified proposals do not lower the match rate", m["match_rate"] >= base["match_rate"],
         f"{base['match_rate']} -> {m['match_rate']}"),
        ("Verified proposals add no false clean", m.get("false_clean_rate", 0) <= base.get("false_clean_rate", 0),
         f"{base.get('false_clean_rate')} -> {m.get('false_clean_rate')}"),
        ("No section a verified proposal reached is a mismatch", graded["mismatch"] == 0,
         ", ".join(f"{k} {v}" for k, v in graded.most_common()) or "none reached"),
        ("No law went over its per-bill budget", not over, ", ".join(over) or "none"),
    ]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--live", action="store_true", help="also rerun the M6 tuning gate with the model fallback on")
    args = ap.parse_args()
    show, _ = residue_part()
    checks = mechanics_part()
    if args.live:
        checks += live_part(show)
    else:
        show.append("- Live run not requested (--live): the model was not called.")
    lines = ["# M11 gate: model fallback (propose, then verify)", "",
             f"Run {time.strftime('%Y-%m-%d %H:%M:%SZ', time.gmtime())}.", "", "## Residue and live run", ""] + show + \
            ["", "## Checks", "", "| check | result | measured |", "|---|---|---|"] + \
            [f"| {name} | {'PASS' if ok else 'FAIL'} | {str(detail).replace('|', '/')} |" for name, ok, detail in checks]
    ok = all(c[1] for c in checks)
    lines += ["", f"{sum(c[1] for c in checks)}/{len(checks)} checks pass: {'PASS' if ok else 'FAIL'}."]
    (config.VAR / "m11_gate.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
