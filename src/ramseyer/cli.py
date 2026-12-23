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


@app.command()
def sync(force: bool = typer.Option(False, help="Rebuild the release point even if already indexed."),
         release: str = typer.Option(None, help="Release point to index (default: the pin in ramseyer.toml; "
                                               "'current' for OLRC's newest).")) -> None:
    """Fetch an OLRC release point and index every title: the pinned one by default, from OLRC's archive of prior
    release points when it is no longer current."""
    cfg = config.load()
    f = Fetcher(cfg)
    page_url = urljoin(cfg.olrc_base, "download.html")
    rp = olrc.parse_release_point(f.get(page_url, refresh=True).text(), page_url)
    want = rp.label if release == "current" else (release or cfg.release_pin)
    if rp.label != want:
        prior_url = urljoin(cfg.olrc_base, "priorreleasepoints.html")
        page = olrc.prior_page(f.get(prior_url, refresh=True).text(), prior_url, want)
        if page is None:
            raise typer.Exit(f"release point {want} is neither current ({rp.label}) nor listed among OLRC's prior "
                             "release points")
        rp = olrc.parse_release_point(f.get(page).text(), page)
        if rp.label != want:
            raise typer.Exit(f"OLRC's page for {want} describes {rp.label}; nothing indexed")
        typer.echo(f"note: OLRC is now past {want}; indexing it from the prior release points")
    if rp.label != cfg.release_pin:
        typer.echo(f"note: ramseyer.toml pins {cfg.release_pin}; indexing {rp.label}. Update the pin to use it.")
    typer.echo(f"release point {rp.label} ({rp.date}); downloading {rp.xml_all}")
    zip_resp = f.get(rp.xml_all)
    if zip_resp.status != 200:
        raise typer.Exit(f"download failed: HTTP {zip_resp.status}")
    ix = Indexer(cfg.index_path)
    if force:
        row = ix.db.execute("SELECT id FROM release_points WHERE label=?", (rp.label,)).fetchone()
        if row:
            ix.drop_release_point(row[0])
    rp_id = ix.load_release_point(zip_resp.path, rp.label, rp.date, rp.xml_all, rp.currency, log=typer.echo)
    xhtml_url = rp.xml_all.replace("/xml_uscAll@", "/htm_uscAll@")
    x_resp = f.get(xhtml_url)
    if x_resp.status != 200:
        raise typer.Exit(f"XHTML edition download failed: HTTP {x_resp.status}")
    counts = ix.cross_check_xhtml(rp_id, x_resp.path)
    typer.echo("XHTML cross-check: " + ", ".join(f"{k} {v:,}" for k, v in counts.items()))
    ix.mark_complete(rp_id)
    prior = ix.db.execute("SELECT id, label FROM release_points WHERE complete=1 ORDER BY id DESC").fetchall()
    for old_id, label in prior[1 + cfg.keep_prior:]:
        typer.echo(f"dropping release point {label} (keep_prior={cfg.keep_prior})")
        ix.drop_release_point(old_id)
    typer.echo(f"indexed {rp.label} into {cfg.index_path}")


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
                                            "ramseyer.toml [models] enabled, which is off.")) -> None:
    """Analyze a draft and write its report folder: the comparative print (HTML and Word) and the instruction list.
    Drafts stay local unless the model fallback is on and you confirm sending the unreadable instructions."""
    from pathlib import Path

    from ramseyer.analyze import analyze as run, write_report
    path = Path(draft)
    a = run(path.name, path.read_bytes(), changes, model=model, confirm=lambda msg: typer.confirm(msg, default=False))
    if a.draft:
        typer.echo(_draft_line(a.draft))
    for f in write_report(a, Path(out)):
        typer.echo(f"  {f}")
    typer.echo(", ".join(f"{v} {k}" for k, v in sorted(a.counts.items())) + f" (release point {a.release_point})")
    if a.fallback is not None and a.fallback.items:
        m = a.fallback.metrics
        typer.echo(f"model fallback: {m['residue']} residue item(s); " + (a.fallback.off_reason or
                   f"{m['verified']} verified, {m['suggested']} suggested, {m['needs_human']} need a person; "
                   f"{m['calls']} call(s), {m['tokens']} tokens, ${m['dollars']}"))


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
