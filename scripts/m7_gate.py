"""M7 gate: Word drafts read as the same instructions as the bill's own text.

Espen chose (2026-12-22) to measure M7 on public bills, since real Word drafts are not available: each bill's text
(rendered from its published XML) is written into .docx files with the hazards real drafts carry (ramseyer.parse.
docx_build: typed numbering with tabs, Word's automatic numbering, tracked changes, comments, footnotes, soft line
breaks, GPO quotes, non-breaking spaces). The Word reader must give the parser text that yields exactly the same
instructions as the original, field by field, and with tracked changes rejected it must not (the deleted words come
back). This is weaker than real drafts and is recorded as such.

Run:  .venv/bin/python scripts/m7_gate.py      Writes var/m7_gate.md. Downloads stay under var/.
"""
from __future__ import annotations

import sys

from ramseyer import config
from ramseyer.data.http import Fetcher
from ramseyer.parse import parse_text
from ramseyer.parse.docx import read_docx
from ramseyer.parse.docx_build import build_docx, build_docx_rejected

# Reported House bills from the M8 committee-report samples, plus introduced bills of other shapes; fixed so that the
# gate is reproducible.
BILLS = ["119hr1048rh", "119hr7688rh", "119hr976rh", "119hr2853rh", "119hr3482rh", "119hr7128rh", "119hr1156rh",
         "119hr1642rh", "119hr22ih", "119hr3838rh", "119hr6498rh", "119hr2483rh", "119hr3633rh", "119hr27ih",
         "119hr4275rh"]   # every one carries instructions (review of #29: two bills with none were replaced)
VARIANTS = ["plain", "tabbed", "auto", "hazards"]
# The same files re-saved by an independent writer (LibreOffice), so the reader meets XML it did not shape itself:
# runs split differently, its own numbering definitions, tracked changes and comments as LibreOffice writes them.
RESAVED = ["auto", "hazards"]


def resave(data: bytes) -> bytes | None:
    """The .docx as LibreOffice re-saves it, or None when LibreOffice is not installed."""
    import shutil
    import subprocess
    import tempfile
    from pathlib import Path
    exe = shutil.which("soffice")
    if not exe:
        return None
    with tempfile.TemporaryDirectory() as d:
        src, out = Path(d) / "in" / "draft.docx", Path(d) / "out"
        src.parent.mkdir()
        src.write_bytes(data)
        subprocess.run([exe, "--headless", f"-env:UserInstallation=file://{d}/profile", "--convert-to",
                        "docx:MS Word 2007 XML", "--outdir", str(out), str(src)], check=True, capture_output=True,
                       timeout=600)
        return (out / "draft.docx").read_bytes()


def signature(ins) -> tuple:
    return (ins.bill_loc, ins.op, ins.target.model_dump_json(), ins.find, ins.replace, ins.through, ins.new_text,
            ins.unit, str(ins.redesignate), ins.occurrence)


def main() -> int:
    from ramseyer.parse.xmltext import render
    import tempfile
    from pathlib import Path
    cfg = config.load()
    f = Fetcher(cfg)
    rows, fails = [], 0
    auto = {"numbered": 0, "lists": 0}
    for bill in BILLS:
        url = f"https://www.govinfo.gov/content/pkg/BILLS-{bill}/xml/BILLS-{bill}.xml"
        r = f.get(url)
        if r.status != 200 or not r.path.read_bytes().lstrip().startswith(b"<?xml"):
            rows.append(f"| {bill} | download failed (HTTP {r.status}) | | | | |")
            fails += 1
            continue
        with tempfile.NamedTemporaryFile(suffix=".xml") as fh:
            fh.write(r.path.read_bytes())
            fh.flush()
            text = render(Path(fh.name))
        ref = [signature(i) for i in parse_text(text).instructions]
        cells = []
        for v in VARIANTS:
            got = read_docx(build_docx(text, v))
            sig = [signature(i) for i in parse_text(got.text).instructions]
            same = sig == ref
            if not same:
                fails += 1
                first = next((k for k, (a, b) in enumerate(zip(ref, sig)) if a != b), min(len(ref), len(sig)))
                print(f"{bill} {v}: differs at instruction {first} ({len(ref)} vs {len(sig)})", file=sys.stderr)
            if v == "auto":
                import io
                import zipfile
                lists = zipfile.ZipFile(io.BytesIO(build_docx(text, v))).read("word/numbering.xml").count(b"<w:num ")
                auto["numbered"] += got.report["auto_numbered"]
                auto["lists"] += lists
            extra = f" ({got.report['auto_numbered']} numbered, {lists} lists)" if v == "auto" else \
                f" ({got.report['insertions']}+{got.report['deletions']} changes)" if v == "hazards" else ""
            cells.append(("same" if same else "**differs**") + extra)
        for v in RESAVED:
            data = resave(build_docx(text, v))
            if data is None:
                cells.append("not run (no LibreOffice)")
                continue
            got = read_docx(data)
            sig = [signature(i) for i in parse_text(got.text).instructions]
            same = sig == ref
            if not same:
                fails += 1
                first = next((k for k, (a, b) in enumerate(zip(ref, sig)) if a != b), min(len(ref), len(sig)))
                print(f"{bill} resaved {v}: differs at instruction {first} ({len(ref)} vs {len(sig)})", file=sys.stderr)
            cells.append("same" if same else "**differs**")
        # With changes rejected, the whole text must read as it was before the changes (review of #29): deleted words
        # back, inserted words gone, deleted paragraph breaks still there. Checked on the LibreOffice re-save too.
        data, before = build_docx_rejected(text, "hazards")
        reject_ok = read_docx(data, "reject").text == before
        resaved = resave(data)
        if resaved is not None:
            reject_ok = reject_ok and read_docx(resaved, "reject").text == before
        if not reject_ok:
            fails += 1
        rows.append(f"| {bill} | {len(ref)} | " + " | ".join(cells) + f" | {'yes' if reject_ok else '**no**'} |")
    lines = ["# M7 gate: Word drafts (public bills with draft hazards)", "",
             f"Bills: {len(BILLS)}. Each variant must give exactly the instructions of the bill's own text.", "",
             "| Bill | Instructions | Plain | Typed numbering + tab | Word numbering | Hazards (changes accepted) | "
             "Word numbering, re-saved by LibreOffice | Hazards, re-saved by LibreOffice | "
             "Rejecting changes gives the text before them |", "| --- | --- | --- | --- | --- | --- | --- | --- | --- |"] + rows + [
             "", f"Word numbering: {auto['numbered']:,} numbered paragraphs in {auto['lists']:,} lists. Each section starts a "
             "list; a list restarts only where Word's counting cannot print the bill's label (a skipped or repeated "
             "number), so the rest are counted by Word's own rules.",
             "", f"Result: {'PASS' if fails == 0 else f'FAIL ({fails} failures)'}"]
    (cfg.var / "m7_gate.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))
    return 0 if fails == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
