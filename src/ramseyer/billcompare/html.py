"""M13: the bill-to-bill comparison as a self-contained page (compare.html): struck words in red with a line
through, inserted words in green and underlined, as in the working redline. Unchanged sections are folded away.
Every section of both versions is listed."""
from __future__ import annotations

import html

from ramseyer.billcompare.compare import Comparison

STYLE = """
:root { --ink:#1b1b1b; --muted:#5b5b5b; --line:#d8d8d8; --del:#a1260d; --ins:#1d6b3a; --soft:#f4f6f9; }
@media (prefers-color-scheme: dark) { :root { --ink:#e8e8e8; --muted:#a8a8a8; --line:#3a3a3a; --del:#ff9a85;
  --ins:#7fd19b; --soft:#1f2329; } body { background:#151515; } }
body { font: 16px/1.5 Georgia, serif; color: var(--ink); margin: 0; }
main { max-width: 62rem; margin: 0 auto; padding: 1.25rem 1rem 3rem; }
h1 { font: 600 1.35rem system-ui, sans-serif; margin: 0 0 .25rem; }
.muted { color: var(--muted); font: .9rem system-ui, sans-serif; }
.counts { display: flex; flex-wrap: wrap; gap: .5rem 1.25rem; font: .95rem system-ui, sans-serif; margin: .75rem 0; }
.sec { border-top: 1px solid var(--line); padding: .6rem 0; }
.tag { font: 600 .75rem system-ui, sans-serif; text-transform: uppercase; letter-spacing: .04em; color: var(--muted); }
.tag.added { color: var(--ins); } .tag.dropped { color: var(--del); }
.l { margin: .15rem 0; white-space: pre-wrap; }
del, .drop { color: var(--del); text-decoration: line-through; }
ins, .add { color: var(--ins); text-decoration: underline; }
details > summary { cursor: pointer; font: .95rem system-ui, sans-serif; color: var(--muted); }
"""

LABEL = {"unchanged": "unchanged", "renumbered": "renumbered, text unchanged", "moved": "moved, text unchanged",
         "changed": "changed", "added": "added", "dropped": "dropped"}


def _e(s) -> str:
    return html.escape(str(s or ""))


def _line(x: dict) -> str:
    if x["op"] == "same":
        return f"<div class='l'>{_e(x['old'])}</div>"
    if x["op"] == "add":
        return f"<div class='l add'>{_e(x['new'])}</div>"
    if x["op"] == "drop":
        return f"<div class='l drop'>{_e(x['old'])}</div>"
    parts = "".join(_e(t) if op == "=" else f"<del>{_e(t)}</del>" if op == "-" else f"<ins>{_e(t)}</ins>"
                    for op, t in x["words"])
    return f"<div class='l'>{parts}</div>"


def page(cmp: Comparison, meta: dict) -> str:
    counts = cmp.counts()
    head = " · ".join(f"{counts[k]} {LABEL[k]}" for k in LABEL if counts.get(k))
    body = []
    quiet: list[str] = []

    def flush():
        if quiet:
            body.append(f"<details><summary>{len(quiet)} unchanged section{'s' if len(quiet) != 1 else ''}"
                        f"</summary>{''.join(quiet)}</details>")
            quiet.clear()
    for r in cmp.rows:
        title = r.new.head if r.new else r.old.head
        was = ""
        if r.old and r.new and r.old.number != r.new.number:
            was = f" <span class='muted'>(was {_e(r.old.number)})</span>"
        elif r.old and r.new and r.moved:
            was = " <span class='muted'>(moved)</span>"
        block = (f"<div class='sec'><span class='tag {r.kind}'>{LABEL[r.kind]}</span>{was}"
                 + "".join(_line(x) for x in r.lines) + "</div>")
        if r.kind == "unchanged":
            quiet.append(block)
        else:
            flush()
            body.append(block)
    flush()
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{_e(cmp.new_name)} compared with
{_e(cmp.old_name)}</title><style>{STYLE}</style></head><body><main>
<h1>{_e(cmp.new_name)} compared with {_e(cmp.old_name)}</h1>
<div class="muted">Struck: in {_e(cmp.old_name)} only. Underlined: in {_e(cmp.new_name)} only. Input sha256
{_e(meta.get('old_hash', '')[:16])}… and {_e(meta.get('new_hash', '')[:16])}… · {_e(meta.get('generated'))} ·
ramseyer {_e(meta.get('version'))}</div>
<div class="counts">{_e(head)}</div>
{''.join(body)}
</main></body></html>"""
