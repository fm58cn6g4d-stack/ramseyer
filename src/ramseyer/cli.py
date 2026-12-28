"""ramseyer command line."""
from __future__ import annotations

from urllib.parse import urljoin

import json

import typer

from ramseyer import config
from ramseyer.data import olrc
from ramseyer.data.http import Fetcher
from ramseyer.data.indexer import Indexer

app = typer.Typer(no_args_is_help=True, add_completion=False)


@app.callback()
def main() -> None:
    """Map draft bills onto the U.S. Code."""
    config.use_local_pin()          # the user's own commands follow the copy of the Code this machine updated to


@app.command()
def sync(force: bool = typer.Option(False, help="Rebuild the release point even if already indexed."),
         release: str = typer.Option(None, help="Release point to index (default: the one this machine uses; "
                                               "'current' for OLRC's newest)."),
         update_pin: bool = typer.Option(False, help="Use the release point indexed from now on (var/local.toml).")
         ) -> None:
    """Fetch an OLRC release point and index every title: the pinned one by default, from OLRC's archive of prior
    release points when it is no longer current. `--release current --update-pin` keeps this machine current
    (what the app's Update button and a weekly scheduled run do)."""
    from ramseyer.update import SyncError, sync_release
    try:
        sync_release(release, force, update_pin, log=typer.echo)
    except SyncError as e:
        raise typer.Exit(str(e))


@app.command()
def parse(draft: str = typer.Argument(..., help="Path to a Word (.docx), .txt or .md draft, or published bill XML (.xml)."),
          out: str = typer.Option(None, help="Write the IR JSON here (default: print a summary)."),
          changes: str = typer.Option("accept", help="Word tracked changes: accept (default) or reject.")) -> None:
    """Parse a draft into amendatory instructions (IR). Drafts stay local; nothing is sent anywhere."""
    from pathlib import Path

    from ramseyer.analyze import read_draft
    from ramseyer.parse import parse_text
    path = Path(draft)
    text, report = read_draft(path.name, path.read_bytes(), changes)
    if report:
        typer.echo(_draft_line(report))
    result = parse_text(text)
    if out:
        Path(out).write_text(result.model_dump_json(indent=1))
    unparsed = [i for i in result.instructions if i.op == "UNPARSED"]
    typer.echo(f"{len(result.instructions)} instructions, {len(unparsed)} UNPARSED, coverage {result.coverage:.3f}")
    for i in unparsed:
        typer.echo(f"  UNPARSED {i.bill_loc}: {i.reason}")


@app.command()
def resolve(phrase: str = typer.Argument(..., help="A target as drafted, e.g. 'Section 317U(b) of the Public Health "
                                                   "Service Act (42 U.S.C. 247b-23)'")) -> None:
    """Resolve one drafted target to its Code location (or say exactly why not)."""
    from ramseyer.data.index import Index
    from ramseyer.parse.grammar import Ctx, apply_head, lift_quotes
    from ramseyer.statute import StatuteService
    cfg = config.load()
    ctx = Ctx()
    head, quotes, _ = lift_quotes(phrase)
    apply_head(head, ctx, quotes)
    svc = StatuteService()
    res = svc.resolver(Index(cfg.index_path, cfg.release_pin)).resolve(ctx.target_out())
    typer.echo(json.dumps({"target": ctx.target_out().model_dump(exclude_defaults=True), **res.model_dump()},
                          indent=2, ensure_ascii=False))


@app.command("serve-mcp")
def serve_mcp() -> None:
    """Start the statute MCP server on stdio."""
    from ramseyer.mcp_server.server import main as serve
    serve()


@app.command()
def statute(tool: str = typer.Argument(..., help="resolve_cite, get_section, cited_by, search, ..."),
            args: list[str] = typer.Argument(None, help="key=value pairs, e.g. citation='4 USC 1'")) -> None:
    """Run a statute-server tool from the command line and print its JSON result."""
    from ramseyer.statute import TOOLS, StatuteService, call
    if tool not in TOOLS:
        raise typer.BadParameter(f"tool must be one of {', '.join(TOOLS)}")
    kwargs = {}
    for a in args or []:
        k, _, v = a.partition("=")
        kwargs[k] = {"true": True, "false": False}.get(v.lower(), int(v) if v.isdigit() else v)
    typer.echo(json.dumps(call(StatuteService(), tool, **kwargs), indent=2, ensure_ascii=False))




@app.command()
def analyze(draft: str = typer.Argument(..., help="Path to a Word (.docx), .txt or .md draft, or published bill XML (.xml)."),
            out: str = typer.Option("report", help="Report folder to write."),
            changes: str = typer.Option("accept", help="Word tracked changes: accept (default) or reject."),
            model: bool = typer.Option(None, "--model/--no-model",
                                       help="Model fallback for instructions the code cannot read (M11). Default: "
                                            "ramseyer.toml [models] enabled, which is off."),
            decisions: str = typer.Option(None, help="Apply your review decisions (decisions.json, written by "
                                                     "summary.html or the app).")) -> None:
    """Analyze a draft and write its report folder: summary.html (Clean, Needs review, Broken), the comparative
    print (HTML and Word), the ripple graph, the ledger and flags, ir.json and run.log. Drafts stay local unless
    the model fallback is on and you confirm sending the unreadable instructions."""
    from pathlib import Path

    from ramseyer.analyze import analyze as run, buckets, load_decisions, write_report
    path = Path(draft)
    dec = load_decisions(Path(decisions)) if decisions else None
    a = run(path.name, path.read_bytes(), changes, model=model, confirm=lambda msg: typer.confirm(msg, default=False),
            decisions=dec)
    if a.draft:
        typer.echo(_draft_line(a.draft))
    for f in write_report(a, Path(out)):
        typer.echo(f"  {f}")
    typer.echo(", ".join(f"{v} {k}" for k, v in sorted(a.counts.items())) + f" (release point {a.release_point})")
    b = buckets(a)
    typer.echo(f"clean {b['clean']}, needs review {b['review']}, broken {b['broken']}; open "
               f"{Path(out) / 'summary.html'}")
    if dec is not None:
        typer.echo(f"review decisions: {len(a.decisions_applied)} applied, {len(a.decisions_ignored)} not applied"
                   + "".join(f"\n  not applied: {d['id']}: {d['reason']}" for d in a.decisions_ignored))
    if a.fallback is not None and a.fallback.items:
        m = a.fallback.metrics
        typer.echo(f"model fallback: {m['residue']} residue item(s); " + (a.fallback.off_reason or
                   f"{m['verified']} verified, {m['suggested']} suggested, {m['needs_human']} need a person; "
                   f"{m['calls']} call(s), {m['tokens']} tokens, ${m['dollars']}"))


@app.command("compare")
def compare_cmd(old: str = typer.Argument(..., help="The earlier version (.xml, .docx, .txt or .md)."),
                new: str = typer.Argument(..., help="The later version."),
                out: str = typer.Option("compare-report", help="Report folder to write."),
                effect: bool = typer.Option(False, "--effect", help="Also compare each version's effect on current law "
                                                                    "(needs the local Code index; slower).")) -> None:
    """Compare two versions of a bill (M13): sections aligned, including renumbered and moved ones, with a word
    redline in each changed section, and added and dropped sections listed. Writes compare.html, compare.json and
    run.log."""
    from pathlib import Path

    from ramseyer.billcompare.report import compare_files, write
    a, b = Path(old), Path(new)
    try:
        cmp, meta = compare_files(a.name, a.read_bytes(), b.name, b.read_bytes())
    except ValueError as e:
        typer.echo(str(e), err=True)
        raise typer.Exit(1)
    files = write(cmp, meta, Path(out))
    if effect:
        import json as _json

        from ramseyer.billcompare.effect import effect as run_effect, effect_html
        e = run_effect(a.name, a.read_bytes(), b.name, b.read_bytes())
        (Path(out) / "effect.json").write_text(_json.dumps(e, indent=1, ensure_ascii=False))
        page = Path(out) / "compare.html"
        page.write_text(page.read_text().replace('<div class="counts">', effect_html(e) + '<div class="counts">', 1))
        files.append(Path(out) / "effect.json")
        typer.echo("effect: " + ", ".join(f"{v} {k}" for k, v in sorted(e["counts"].items())))
    for f in files:
        typer.echo(f"  {f}")
    typer.echo("sections: " + ", ".join(f"{v} {k}" for k, v in sorted(cmp.counts().items())))


@app.command("amend")
def amend_cmd(bill: str = typer.Argument(..., help="The bill as passed (published bill XML)."),
              amendment: str = typer.Argument(..., help="The amendment to it (published bill XML)."),
              printed: str = typer.Option(None, "--print", help="The bill's printed PDF, for page-and-line amendments."),
              reported: str = typer.Option(None, "--reported", help="The Senate-reported bill (XML), for \"in lieu of the "
                                           "matter proposed to be inserted\"."),
              out: str = typer.Option("amend-report", help="Report folder to write.")) -> None:
    """Apply an amendment to the bill it amends (M13): each instruction is applied, or reported as not found,
    ambiguous or not read with its reason. Writes amend.html (instructions and a redline of the bill as amended),
    amended.txt, amend.json and run.log."""
    from pathlib import Path

    from ramseyer.billcompare.report import amend_files, write_amend
    try:
        res, cmp, after, meta = amend_files(bill, Path(bill).read_bytes(), amendment, Path(amendment).read_bytes(),
                                            Path(printed).read_bytes() if printed else None,
                                            Path(reported).read_bytes() if reported else None)
    except ValueError as e:
        typer.echo(str(e), err=True)
        raise typer.Exit(1)
    for f in write_amend(res, cmp, after, meta, Path(out)):
        typer.echo(f"  {f}")
    typer.echo("instructions: " + ", ".join(f"{v} {k}" for k, v in sorted(res.counts().items())))
    if meta["needs_print"] and not printed:
        typer.echo("some instructions name pages and lines: pass the bill's PDF with --print", err=True)


residue = typer.Typer(no_args_is_help=True, help="The model fallback's residue log (M11).")
app.add_typer(residue, name="residue")


@residue.command("report")
def residue_report(min_count: int = typer.Option(3, help="Items of one shape before it is a rule candidate."),
                   min_verified: float = typer.Option(0.9, help="Share of its proposals verified.")) -> None:
    """Residue shapes by frequency; writes grammar-rule fixture drafts to var/residue/candidates/."""
    from ramseyer import fallback
    from ramseyer.fallback.report import report
    s = fallback.load_settings()
    text, _ = report(s.log_path, config.VAR / "residue" / "candidates", min_count, min_verified)
    typer.echo(text)


def _draft_line(r: dict) -> str:
    """How a Word draft was read, in one line."""
    return (f"Word draft: tracked changes {r['tracked_changes']}ed ({r['insertions']} insertions, {r['deletions']} "
            f"deletions, {r['moves']} moves); {r['comments']} comments and {r['footnotes']} footnotes not read as "
            f"draft text; {r['auto_numbered']} paragraphs numbered by Word"
            + (f"; {r['skipped_blocks']} embedded documents NOT read" if r.get("skipped_blocks") else ""))


@app.command("app")
def app_cmd(port: int = typer.Option(0, help="Port on 127.0.0.1 (0: any free port)."),
            no_browser: bool = typer.Option(False, help="Do not open the browser.")) -> None:
    """Start the local app: a page in your web browser that runs on this computer only."""
    from ramseyer.app import serve
    serve(port, open_browser=not no_browser)


if __name__ == "__main__":
    app()
