"""M8: run the pipeline on one draft and write its report: parse, resolve against the pinned release point, dry-run,
and render the comparative print (HTML in both styles, and Word). Used by `ramseyer analyze` and the local app.
Drafts never leave the machine."""
from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass
from pathlib import Path

from ramseyer import config
from ramseyer.comparative import html as print_html
from ramseyer.comparative import word as print_word


@dataclass
class Analysis:
    title: str
    release_point: str
    input_hash: str
    generated: str
    version: str
    counts: dict[str, int]          # status -> instructions
    committee_html: str
    working_html: str
    docx: bytes
    instructions: list[dict]        # one row per instruction: id, status, target, source, detail
    run: object = None              # the dry-run itself (BillRun), for callers that read the print's marks
    act: object = None              # instructions on Act text outside the Code, run on HOLC's compilations (ActBill)
    draft: dict | None = None       # how a Word draft was read: tracked changes accepted or rejected, and counts (M7)
    ripple_html: str = ""           # the ripple graph of the Code sections the draft changes (M9)
    findings: object = None         # the authorization ledger and flags (M10), ramseyer.flags.Findings
    fallback: object = None         # the model fallback's outcomes (M11), ramseyer.fallback.FallbackResult
    decisions_applied: dict | None = None    # review decisions applied, by instruction id (M12)
    decisions_ignored: list | None = None    # review decisions not applied, with the reason (M12)
    parsed: object = None           # the parse (ParsedBill), for ir.json
    timings: dict | None = None     # seconds per stage, for run.log


def draft_text(name: str, data: bytes, changes: str = "accept") -> str:
    return read_draft(name, data, changes)[0]


def read_draft(name: str, data: bytes, changes: str = "accept", containers: bool = False) -> tuple[str, dict | None]:
    """A draft's text, and for a Word draft how it was read: published bill XML (.xml) is rendered to text; Word
    (.docx) is read with tracked changes accepted (the default) or rejected, and their counts reported (M7); .txt and
    .md are read as they are. `containers` renders XML containers that are not provisions too (bill comparison:
    `xmltext.render_root`)."""
    if name.lower().endswith(".docx"):
        from ramseyer.parse.docx import read_docx
        try:
            d = read_docx(data, changes)
        except (KeyError, ValueError, OSError) as e:
            raise ValueError(f"could not read the Word file: {e}") from e
        except Exception as e:                       # zipfile.BadZipFile, lxml errors: a damaged or non-Word file
            raise ValueError(f"could not read the Word file ({type(e).__name__})") from e
        return d.text, {"tracked_changes": d.changes, **d.report}
    if name.lower().endswith(".xml"):
        import tempfile

        from ramseyer.parse.xmltext import render
        with tempfile.NamedTemporaryFile(suffix=".xml") as fh:
            fh.write(data)
            fh.flush()
            return render(Path(fh.name), containers), None
    if name.lower().endswith((".txt", ".md")):
        return data.decode("utf-8", errors="replace"), None
    raise ValueError("ramseyer reads Word (.docx), .txt, .md and bill .xml drafts (save an older .doc as .docx)")


_resolver = None


def resolver():
    """The resolver against the pinned release point, built once per process (the app reuses it)."""
    global _resolver
    if _resolver is None:
        from ramseyer.data.http import Fetcher
        from ramseyer.data.index import Index
        from ramseyer.resolve import popular
        from ramseyer.resolve.actcode import classification_map
        from ramseyer.resolve.resolver import Resolver, classification_rows
        cfg = config.load()
        f = Fetcher(cfg)
        _resolver = Resolver(Index(cfg.index_path, cfg.release_pin), popular.load(),
                             classification_map(classification_rows(f, cfg.olrc_base)))
    return _resolver


CLEAN_STATUSES = {"CLEAN", "NOT_APPLICABLE"}
REVIEW_STATUSES = {"WARN", "AMBIGUOUS", "ALREADY_EXECUTED", "STALE_BASELINE"}


def bucket(row: dict) -> str:
    """Clean, review or broken (docs/11-packaging.md, summary.html). A model's reading always needs review; a reading
    the reviewer accepted is clean; one they rejected is broken (it is not in the print)."""
    if row.get("review") == "rejected":
        return "broken"
    st = row["status"].removeprefix("ACT:")
    model_read = (row.get("model") or {}).get("outcome") in ("VERIFIED", "SUGGESTED")
    if st in REVIEW_STATUSES or (model_read and st in CLEAN_STATUSES):
        return "clean" if row.get("review") == "accepted" else "review"
    return "clean" if st in CLEAN_STATUSES else "broken"


def source_sha(text: str) -> str:
    return hashlib.sha256(text.strip().encode()).hexdigest()[:16]


def analyze(name: str, data: bytes, changes: str = "accept", model: bool | None = None, confirm=None,
            proposer=None, decisions: dict | None = None) -> Analysis:
    """`model`: None follows ramseyer.toml [models] enabled (off unless set); False never calls a model; True turns
    the fallback on. A model is called only for residue and only after `confirm` (asked once per session) says
    yes; drafts are unpublished.

    `decisions` (decisions.json, M12): instruction id -> {"decision": "accept"|"reject", "source_sha", "note"}. Only
    an item that needs review takes a decision, and only while its instruction's text is unchanged (`source_sha`);
    any other decision is reported, never applied. A rejected instruction is left out of the print and listed with
    the reason; an accepted one counts as clean."""
    from importlib.metadata import PackageNotFoundError, version

    from ramseyer.dryrun.predict import run_bill
    from ramseyer.parse import parse_text
    t0 = time.time()
    timings: dict[str, float] = {}
    text, draft = read_draft(name, data, changes)
    r = resolver()
    parsed = parse_text(text)
    instructions = parsed.instructions
    timings["parse"] = round(time.time() - t0, 2)
    run = run_bill(instructions, r, r.ix)
    timings["dry_run"] = round(time.time() - t0 - timings["parse"], 2)
    fb = None
    if model is not False:
        from ramseyer import fallback
        settings = fallback.load_settings()
        if model:
            settings.enabled = True
        if settings.enabled and proposer is None:
            proposer = fallback.default_proposer()
        fb = fallback.run_fallback(parsed, instructions, run, r, r.ix, settings, proposer, run_bill,
                                   bill_hash=hashlib.sha256(data).hexdigest(), confirm=confirm)
        if any(o.outcome == "VERIFIED" for o in fb.outcomes):
            instructions = fb.instructions
            run = run_bill(instructions, r, r.ix)
            fallback.mark(run, fb)
    first = _rows(instructions, run, fb)
    applied, ignored = _check_decisions(decisions or {}, first)
    rejected = {k for k, d in applied.items() if d["decision"] == "reject"}
    rejected_rows = []
    if rejected:
        keep = []
        for ins in instructions:
            if ins.id not in rejected:
                keep.append(ins)
        # Rejecting a model's reading brings back the instruction as drafted, still unread (M11).
        back = {i.split("~m")[0] for i in rejected if "~m" in i}
        restored = [i for i in parsed.instructions if i.id in back]
        keep = [i for i in keep if not ("~m" in i.id and i.id.split("~m")[0] in back)]
        order = {i.id: k for k, i in enumerate(parsed.instructions)}
        keep = sorted(keep + restored, key=lambda i: (order.get(i.id.split("~m")[0], 1e9), i.id))
        rejected_rows = [dict(r, status="REJECTED", was=r["status"], review="rejected",
                              review_note=applied[r["id"]].get("note") or "",
                              detail=f"rejected in review{': ' + applied[r['id']].get('note') if applied[r['id']].get('note') else ''}; "
                                     f"the tool read it as {r['status']}: {r['detail']}"
                                     + (f"; this was a model's reading, so the instruction as drafted is back as "
                                        f"{r['id'].split('~m')[0]}" if "~m" in r["id"] else ""))
                         for r in first if r["id"] in rejected]
        instructions = keep
        run = run_bill(instructions, r, r.ix)
        if fb is not None:
            fallback.mark(run, fb)
    try:
        ver = version("ramseyer")
    except PackageNotFoundError:
        ver = "dev"
    # A Word draft's print says which reading it shows: tracked changes accepted or rejected (review of #29).
    shown = Path(name).name + (f" (tracked changes {draft['tracked_changes']}ed)" if draft else "")
    meta = dict(title=shown, release_point=r.ix.release_point, input_hash=hashlib.sha256(data).hexdigest(),
                generated=time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()), version=ver)
    rows = _rows(instructions, run, fb)
    status = {row["id"]: row["status"] for row in rows}
    for row in rows:
        d = applied.get(row["id"])
        if d and d["decision"] == "accept":
            row["review"] = "accepted"
            if d.get("note"):
                row["review_note"] = d["note"]
    act = act_side(instructions, status, r)
    if act is not None:
        act.notes.update(note_places(run, act))
    rows += rejected_rows
    unplaced = place(rows, run, act)
    for row in rows:
        row["bucket"] = bucket(row)
        row["source_sha"] = source_sha(row["source_full"])
    counts: dict[str, int] = {}
    for row in rows:
        counts[row["status"]] = counts.get(row["status"], 0) + 1
    extra = dict(act=act, unplaced=unplaced)
    ripple = ripple_page(run, r.ix, meta)
    from ramseyer import flags as flagmod
    by_id = {i.id: i for i in instructions}
    findings = flagmod.find(parsed, instructions, run, act,
                            [by_id[row["id"]] for row in rows if row.get("placed") == "none" and row["id"] in by_id],
                            cite=_cite, amended=amended_sections(run))
    for row in rows:
        row.pop("source_full", None)
    return Analysis(counts=counts, instructions=rows, run=run, act=act, draft=draft, ripple_html=ripple,
                    findings=findings, fallback=fb, decisions_applied=applied, decisions_ignored=ignored,
                    parsed=parsed, timings=dict(timings, total=round(time.time() - t0, 2)),
                    committee_html=print_html.report(run, style="committee", **meta, **extra),
                    working_html=print_html.report(run, style="working", **meta, **extra),
                    docx=print_word.document(run, style="committee", **meta, **extra), **meta)


def _rows(instructions, run, fb) -> list[dict]:
    """One row per instruction: its worst status over every section it reached, and the model's note if any."""
    status: dict[str, str] = {}
    for tr in run.traces:
        if tr.result is not None:
            prev = status.get(tr.instruction.id)
            status[tr.instruction.id] = tr.result.status if prev in (None, "CLEAN") else prev
    rows = [{"id": i.id, "status": status.get(i.id, "UNPARSED" if i.op == "UNPARSED" else "NOT_EXECUTED"),
             "target": i.target.cite_raw, "source": i.source_text.strip()[:400], "source_full": i.source_text,
             "detail": next((tr.result.detail for tr in run.traces if tr.instruction.id == i.id and tr.result), "")
             or i.reason or ""} for i in instructions]
    cands: dict[str, list[str]] = {}
    for tr in run.traces:
        if tr.resolution is not None and tr.resolution.candidates:
            cands.setdefault(tr.instruction.id, [c for c in tr.resolution.candidates[:6]])
    for row in rows:
        if row["id"] in cands:
            row["candidates"] = cands[row["id"]]
    if fb is not None:
        notes = {o.item_id: o for o in fb.outcomes}
        for row in rows:
            o = notes.get(row["id"]) or notes.get(row["id"].split("~m")[0])
            if o is not None:
                row["model"] = {"outcome": o.outcome, "detail": o.detail, "model": o.model}
    return rows


def _check_decisions(decisions: dict, rows: list[dict]) -> tuple[dict, list[dict]]:
    """(decisions to apply by instruction id, decisions not applied with the reason). Never guessed: a decision
    applies only to the same instruction, unchanged, that needs review."""
    by_id = {r["id"]: r for r in rows}
    applied, ignored = {}, []
    for iid, d in decisions.items():
        row = by_id.get(iid)
        why = None
        if not isinstance(d, dict) or d.get("decision") not in ("accept", "reject"):
            why = "not an accept or reject decision"
        elif row is None:
            why = "no such instruction in this draft"
        elif not d.get("source_sha"):
            # Ids are positional: without the text's fingerprint a revised draft could get another item's decision.
            why = "no source_sha, so it cannot be checked against the instruction's text"
        elif d["source_sha"] != source_sha(row["source_full"]):
            why = "the instruction's text has changed since the decision"
        elif bucket(row) != "review":
            why = f"the instruction does not need review (it is {row['status']})"
        if why:
            ignored.append({"id": iid, "decision": d.get("decision") if isinstance(d, dict) else None,
                            "reason": why})
        else:
            applied[iid] = d
    return applied, ignored


def load_decisions(path: Path) -> dict:
    """decisions.json -> instruction id -> decision. Accepts the file the app or summary.html writes."""
    raw = json.loads(path.read_text())
    return raw.get("decisions", raw) if isinstance(raw, dict) else {}


def note_places(run, act) -> dict[str, str]:
    """Act-side sections the Code sets out as a statutory note: section -> the note's place(s), "; "-separated."""
    # Only a note the Code index confirms (it has a note_id); a NOTE read from the drafted parenthetical alone is
    # unverified and stays with the other Act text (review of #28).
    note_of = {tr.instruction.id: tr.resolution.cite for tr in run.traces
               if tr.resolution is not None and tr.resolution.outcome == "NOTE" and tr.resolution.cite
               and tr.resolution.note_id is not None}
    places: dict[str, list[str]] = {}
    for tr in act.traces:
        if tr.section and tr.instruction.id in note_of and note_of[tr.instruction.id] not in places.get(tr.section, []):
            places.setdefault(tr.section, []).append(note_of[tr.instruction.id])
    # Every note place named for a section is kept: two different ones are both shown, never one picked.
    return {s: "; ".join(p) for s, p in places.items()}


def place(rows: list[dict], run, act) -> list[tuple[str, str, str]]:
    """Give each instruction row its place in the print and return the ones placed nowhere.

    `row["placed"]` is "code" (shown in a Code section), "act" (in the part "Act text not in the Code") or "none"
    (listed under "Instructions not placed", with its reason). An instruction the Code side could not execute and the
    Act side ran keeps that fact in its status: "ACT:<status>", checked against HOLC's compilation of the Act (its
    currency in the detail), not against the pinned release point and without the Code side's checks (review of
    #25). Every row gets exactly one place, so none is dropped."""
    code = {tr.instruction.id for tr in run.traces if tr.section and tr.result is not None}
    act_status: dict[str, str] = {}
    act_cur: dict[str, str] = {}
    act_why: dict[str, list[str]] = {}
    if act is not None:
        for tr in act.traces:
            if tr.result is None:
                continue
            prev = act_status.get(tr.instruction.id)
            act_status[tr.instruction.id] = tr.result.status if prev in (None, "CLEAN") else prev
            act_cur[tr.instruction.id] = "; ".join(act.currency.get(tr.section, [])) or "currency unknown"
            if tr.result.detail and tr.result.status != "CLEAN":
                act_why.setdefault(tr.instruction.id, []).append(tr.result.detail)
    reasons = {u.instruction_id: u.reason for u in (act.unplaced if act is not None else [])}
    unplaced = []
    for row in rows:
        if row["status"] in ("NOT_EXECUTED", "UNPARSED") and row["id"] in act_status:
            row["status"] = "ACT:" + act_status[row["id"]]
            row["detail"] = f"on HOLC's compiled text of the Act (not in the Code), compilation {act_cur[row['id']]}"
            if act_why.get(row["id"]):
                # The Act side's own reason, kept in the instruction list too (review of #26).
                row["detail"] += "; " + "; ".join(act_why[row["id"]])
            row["placed"] = "act"
        elif row["id"] in code:
            row["placed"] = "code"
        else:
            row["placed"] = "none"
            row["detail"] = reasons.get(row["id"], row["detail"])
            unplaced.append((row["status"], row["source"], row["detail"]))
    return unplaced


def _cite(ident: str) -> str:
    from ramseyer.ripple import _cite as c
    return c(ident)


def amended_sections(run) -> list[str]:
    """The Code sections the dry-run changed."""
    from lxml import etree

    def changed(w) -> bool:
        return w.removed or w.original is None or w.el is None or etree.tostring(w.el) != etree.tostring(w.original)
    return [ident for ident, w in run.working.items() if ident.startswith("/us/usc/") and changed(w)]


def ripple_page(run, ix, meta: dict) -> str:
    """The ripple graph (M9) of the Code sections the dry-run changed, with its redesignations."""
    from ramseyer import ripple
    from ramseyer.ripple_html import render
    amended = amended_sections(run)
    moves = []
    for tr in run.traces:
        ins = tr.instruction
        if ins.op == "REDESIGNATE" and tr.section and tr.result is not None and \
                tr.result.status in ("CLEAN", "WARN") and ins.redesignate:
            base = "".join(p for p in ins.target.path if p.startswith("("))
            moves += [(tr.section, base + old, base + new) for old, new in ins.redesignate]
    if not amended:
        return ""
    g = ripple.build(ix, amended, hops=2, redesignations=moves, generated=meta["generated"])
    return render(g, title=f"Ripple graph: {meta['title']}")


def act_side(instructions, status: dict, r):
    """The instructions the Code side could not execute that name an Act, run on HOLC's compiled text of that Act
    (M8a), or None when the compilations are not loaded (var/comps/comps.sqlite)."""
    from ramseyer.data.index import Index
    from ramseyer.dryrun.actside import run_bill_on_acts
    from ramseyer.resolve.cites import parse_parenthetical
    db = config.load().var / "comps" / "comps.sqlite"
    if not db.exists():
        return None
    from ramseyer.dryrun.actside import structural
    # The parser leaves Act-level structure ("redesignating sections 301 and 302 as sections 201 and 202") unparsed;
    # the Act side reads those itself.
    todo = [i for i in instructions if status.get(i.id, "NOT_EXECUTED") in ("NOT_EXECUTED", "UNPARSED")
            and (i.target.act or i.target.public_law) and (i.op != "UNPARSED" or structural(i.source_text))]
    if not todo:
        return None
    return run_bill_on_acts(todo, lambda i: r._identities(i.target, parse_parenthetical(i.target.usc_parenthetical))[0],
                            Index(db, "comps"))


def write_report(a: Analysis, out: Path) -> list[Path]:
    """The report folder (docs/11-packaging.md): comparative prints, Word file, instruction list and run record."""
    out.mkdir(parents=True, exist_ok=True)
    files = {"comparative.html": a.committee_html, "comparative-working.html": a.working_html}
    if a.ripple_html:
        files["ripple.html"] = a.ripple_html
    if a.findings is not None:
        import csv
        import io
        f = a.findings
        files["ledger.json"] = json.dumps([r.as_dict() for r in f.ledger], indent=1, ensure_ascii=False)
        files["flags.json"] = json.dumps(f.as_dict(), indent=1, ensure_ascii=False)
        buf = io.StringIO()
        cols = ["change", "status", "amount", "kind", "fy_start", "fy_end", "total", "program", "target", "source",
                "bill_loc", "sentence", "reason", "in_effect", "as_of"]
        w = csv.DictWriter(buf, fieldnames=cols)
        w.writeheader()
        for r in f.ledger:
            w.writerow({k: v for k, v in r.as_dict().items() if k in cols})
        files["ledger.csv"] = buf.getvalue()
    for name, body in files.items():
        (out / name).write_text(body, encoding="utf-8")
    from ramseyer import summary
    files["summary.html"] = summary.page(a)
    files["run.log"] = run_log(a)
    if a.parsed is not None:
        ir = json.loads(a.parsed.model_dump_json())
        ir["release_point"] = a.release_point
        ir["input_hash"] = a.input_hash
        ir["statuses"] = {r["id"]: {k: r.get(k) for k in ("status", "bucket", "placed", "review", "detail")}
                          for r in a.instructions}
        files["ir.json"] = json.dumps(ir, indent=1, ensure_ascii=False)
    if a.decisions_applied or a.decisions_ignored:
        files["decisions-applied.json"] = json.dumps({"applied": a.decisions_applied, "ignored":
                                                      a.decisions_ignored}, indent=1, ensure_ascii=False)
    for name, body in files.items():
        if name in ("summary.html", "run.log", "ir.json", "decisions-applied.json"):
            (out / name).write_text(body, encoding="utf-8")
    (out / "comparative.docx").write_bytes(a.docx)
    (out / "instructions.json").write_text(json.dumps(a.instructions, indent=1, ensure_ascii=False))
    (out / "run.json").write_text(json.dumps({"title": a.title, "release_point": a.release_point,
                                              "input_hash": a.input_hash, "generated": a.generated,
                                              "counts": a.counts, "buckets": buckets(a), "draft": a.draft,
                                              "version": a.version, "release_source": config.load().pin_source,
                                              "model_fallback": a.fallback.metrics if a.fallback else None,
                                              "model_fallback_off": a.fallback.off_reason if a.fallback else None},
                                             indent=1))
    return sorted(out.iterdir())


def buckets(a: Analysis) -> dict[str, int]:
    out = {"clean": 0, "review": 0, "broken": 0}
    for r in a.instructions:
        out[r.get("bucket", bucket(r))] += 1
    return out


def run_log(a: Analysis) -> str:
    """run.log (docs/11-packaging.md): versions, timings, model calls and costs, so any run can be reproduced."""
    import platform
    import sys
    lines = [f"ramseyer {a.version}", f"python {sys.version.split()[0]} on {platform.platform()}",
             f"generated {a.generated}", f"draft {a.title}", f"input sha256 {a.input_hash}",
             f"release point {a.release_point} ({config.load().pin_source})"]
    if a.draft:
        lines.append(f"word draft: tracked changes {a.draft.get('tracked_changes')}ed")
    lines.append("timings (s): " + ", ".join(f"{k} {v}" for k, v in (a.timings or {}).items()))
    b = buckets(a)
    lines.append(f"instructions {len(a.instructions)}: clean {b['clean']}, needs review {b['review']}, "
                 f"broken {b['broken']}")
    lines.append("statuses: " + ", ".join(f"{k} {v}" for k, v in sorted(a.counts.items())))
    fb = a.fallback
    if fb is None:
        lines.append("model fallback: not run (--no-model)")
    elif fb.off_reason:
        lines.append(f"model fallback: no model called ({fb.off_reason})")
    else:
        m = fb.metrics
        lines.append(f"model fallback: {m.get('calls', 0)} call(s), {m.get('tokens', 0)} tokens, "
                     f"${m.get('dollars', 0)}; verified {m.get('verified', 0)}, suggested {m.get('suggested', 0)}, "
                     f"needs a person {m.get('needs_human', 0)}, from cache {m.get('cached', 0)}")
    if a.decisions_applied or a.decisions_ignored:
        lines.append(f"review decisions: {len(a.decisions_applied or {})} applied, "
                     f"{len(a.decisions_ignored or [])} not applied")
        for d in a.decisions_ignored or []:
            lines.append(f"  not applied: {d['id']} ({d.get('decision')}): {d['reason']}")
    return "\n".join(lines) + "\n"


def analyze_path(path: str, out: str | None = None, decisions: str | None = None, limit: int = 50) -> dict:
    """Run the pipeline on a draft file on this machine and write its report folder (the MCP `analyze_draft` tool).
    No model is called. Returns the buckets, the items that need review or are broken (with source text and the
    reason), and where the report folder is."""
    p = Path(path).expanduser()
    if not p.is_file():
        return {"error": "not_found", "message": f"no such file: {p}"}
    try:
        a = analyze(p.name, p.read_bytes(), model=False,
                    decisions=load_decisions(Path(decisions).expanduser()) if decisions else None)
    except ValueError as e:
        return {"error": "unreadable", "message": str(e)}
    folder = Path(out).expanduser() if out else config.load().var / "reports" / a.input_hash[:15]
    files = write_report(a, folder)
    keep = ("id", "status", "target", "source", "detail", "candidates", "review")
    pick = lambda b: [{k: r[k] for k in keep if k in r} for r in a.instructions if r.get("bucket") == b][:limit]
    return {"release_point": a.release_point, "input_hash": a.input_hash, "buckets": buckets(a), "counts": a.counts,
            "needs_review": pick("review"), "broken": pick("broken"), "report_folder": str(folder),
            "files": [f.name for f in files], "summary": str(folder / "summary.html"),
            "decisions_not_applied": a.decisions_ignored or []}
