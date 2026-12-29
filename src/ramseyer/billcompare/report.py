"""M13: report folders for `ramseyer compare` (and, later, `ramseyer amend`): the page, the rows as JSON, and a
run log with the tool version and both inputs' hashes, so a comparison can be repeated."""
from __future__ import annotations

import hashlib
import json
import platform
import re
import time
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from ramseyer.billcompare import html as html_page
from ramseyer.billcompare.compare import Comparison, compare, normal_text, rebuild, rebuild_old


def _version() -> str:
    try:
        return version("ramseyer")
    except PackageNotFoundError:
        return "dev"


def read(name: str, data: bytes) -> str:
    from ramseyer.analyze import read_draft
    return read_draft(name, data, containers=True)[0]      # every word of both versions (M13 fourth round)


def compare_files(old_name: str, old: bytes, new_name: str, new: bytes) -> tuple[Comparison, dict]:
    t0 = time.time()
    cmp = compare(read(old_name, old), read(new_name, new), Path(old_name).name, Path(new_name).name)
    meta = {"old": Path(old_name).name, "new": Path(new_name).name, "old_hash": hashlib.sha256(old).hexdigest(),
            "new_hash": hashlib.sha256(new).hexdigest(), "version": _version(),
            "generated": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()), "seconds": round(time.time() - t0, 2)}
    # The comparison must rebuild the second version exactly; if it ever does not, say so rather than show it.
    meta["lossless"] = (rebuild(cmp) == normal_text(cmp.new_text)
                        and rebuild_old(cmp) == normal_text(cmp.old_text))
    if not meta["lossless"]:
        raise ValueError("the comparison does not rebuild the second version exactly; not written (a bug: please "
                         "report it with both files)")
    return cmp, meta


def write(cmp: Comparison, meta: dict, folder: Path) -> list[Path]:
    folder.mkdir(parents=True, exist_ok=True)
    files = {
        "compare.html": html_page.page(cmp, meta),
        "compare.json": json.dumps({**meta, "counts": cmp.counts(), "rows": [r.as_dict() for r in cmp.rows]},
                                   indent=1, ensure_ascii=False),
        "run.log": "\n".join([f"ramseyer {meta['version']}",
                              f"python {platform.python_version()} on {platform.platform()}",
                              f"generated {meta['generated']}",
                              f"old {meta['old']} sha256 {meta['old_hash']}",
                              f"new {meta['new']} sha256 {meta['new_hash']}",
                              f"seconds {meta['seconds']}", f"rebuilds the new version exactly: {meta['lossless']}",
                              "sections: " + ", ".join(f"{v} {k}" for k, v in sorted(cmp.counts().items()))]) + "\n",
    }
    out = []
    for name, body in files.items():
        (folder / name).write_text(body)
        out.append(folder / name)
    return out


def amend_files(bill_name: str, bill: bytes, amend_name: str, amendment: bytes, pdf: bytes | None = None,
                reported: bytes | None = None):
    """An amendment (bill XML) applied to a bill (bill XML), with the printed bill's PDF for page-and-line
    amendments and the Senate-reported bill for "in lieu of the matter proposed to be inserted". Returns the result,
    the bill-to-amended comparison and the run facts."""
    import tempfile

    from lxml import etree

    from ramseyer.billcompare.amend import apply, needs_print, read_printed
    from ramseyer.parse.xmltext import render_root
    if not (bill_name.lower().endswith(".xml") and amend_name.lower().endswith(".xml")):
        raise ValueError("ramseyer amend reads published bill XML for both the bill and the amendment")
    t0 = time.time()
    try:
        b_root, a_root = etree.fromstring(bill), etree.fromstring(amendment)
    except etree.XMLSyntaxError as e:
        raise ValueError(f"could not read the XML: {e}") from e
    printed = None
    if pdf is not None:
        with tempfile.NamedTemporaryFile(suffix=".pdf") as fh:
            fh.write(pdf)
            fh.flush()
            printed = read_printed(Path(fh.name))
    try:
        r_root = etree.fromstring(reported) if reported is not None else None
    except etree.XMLSyntaxError as e:
        raise ValueError(f"could not read the reported bill's XML: {e}") from e
    res = apply(b_root, a_root, printed, r_root)
    before, after = render_root(b_root, bill_name, True), render_root(res.root, bill_name, True)
    cmp = compare(before, after, Path(bill_name).name, Path(bill_name).name + " as amended")
    meta = {"bill": Path(bill_name).name, "amendment": Path(amend_name).name,
            "bill_hash": hashlib.sha256(bill).hexdigest(), "amendment_hash": hashlib.sha256(amendment).hexdigest(),
            "print_hash": hashlib.sha256(pdf).hexdigest() if pdf else None,
            "needs_print": needs_print(a_root), "version": _version(),
            "generated": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()), "seconds": round(time.time() - t0, 2),
            "old_hash": hashlib.sha256(bill).hexdigest(), "new_hash": hashlib.sha256(amendment).hexdigest()}
    return res, cmp, after, meta


def write_amend(res, cmp, after: str, meta: dict, folder: Path) -> list[Path]:
    import html as h
    folder.mkdir(parents=True, exist_ok=True)
    rows = "".join(
        f"<tr><td>{s.n}</td><td class='st {s.status.lower()}'>{s.status.replace('_', ' ').lower()}</td>"
        f"<td>{h.escape(s.text) or '<i>(no text)</i>'}</td><td>{h.escape(s.reason)}</td></tr>" for s in res.steps)
    counts = ", ".join(f"{v} {k.replace('_', ' ').lower()}" for k, v in sorted(res.counts().items()))
    table = (f"<h2 style='font:600 1.1rem system-ui'>Amendment instructions: {h.escape(counts)}</h2>"
             "<table style='border-collapse:collapse;font:.92rem system-ui' border=1 cellpadding=6><tr><th>#</th>"
             f"<th>Status</th><th>Instruction</th><th>Reason</th></tr>{rows}</table>"
             + ("" if res.all_applied else "<p><b>Not every instruction was carried out.</b> The text below leaves "
                "the bill as it was wherever an instruction was not applied.</p>")
             + ("" if not res.warnings else
                f"<h2 style='font:600 1.1rem system-ui'>Conforming changes to check ({len(res.warnings)})</h2>"
                "<p>The amendment left these, and they are not changed here, because its text does not say how. "
                "An enrolling clerk usually conforms them.</p><ul>"
                + "".join(f"<li>{h.escape(w['message'])}</li>" for w in res.warnings) + "</ul>"))
    page = html_page.page(cmp, meta).replace("<div class=\"counts\">", table + "<div class=\"counts\">", 1)
    page = re.sub(r"<h1>.*?</h1>", f"<h1>{h.escape(meta['bill'])} with {h.escape(meta['amendment'])} applied</h1>",
                  page, count=1, flags=re.S)
    files = {"amend.html": page, "amended.txt": after,
             "amend.json": json.dumps({**meta, "instructions": [s.as_dict() for s in res.steps],
                                       "conforming_warnings": [{"kind": w["kind"], "message": w["message"]}
                                                               for w in res.warnings],
                                       "sections": cmp.counts()}, indent=1, ensure_ascii=False),
             "run.log": "\n".join([f"ramseyer {meta['version']}", f"python {platform.python_version()}",
                                   f"generated {meta['generated']}", f"bill {meta['bill']} sha256 {meta['bill_hash']}",
                                   f"amendment {meta['amendment']} sha256 {meta['amendment_hash']}",
                                   f"print sha256 {meta['print_hash']}", f"instructions: {counts}",
                                   f"conforming-change warnings: {len(res.warnings)}"]) + "\n"}
    out = []
    for name, body in files.items():
        (folder / name).write_text(body)
        out.append(folder / name)
    return out
