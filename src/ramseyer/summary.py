"""M12: summary.html, the report folder's front page (docs/11-packaging.md). Three buckets (Clean, Needs review,
Broken) with counts, the release point and the input hash. Each item that needs review shows its source text, the
candidates and accept or reject controls.

Opened from the report folder, the controls write decisions.json for `ramseyer analyze --decisions`. Shown inside
the app, they apply at once through the app. The page is self-contained: no outside fonts, scripts or requests."""
from __future__ import annotations

import html
import json

LABEL = {"clean": "Clean", "review": "Needs review", "broken": "Broken"}
WHAT = {"clean": "carried out with no problem found, or accepted by you",
        "review": "carried out, but a person should check the reading",
        "broken": "not carried out: the reason is given, and nothing is dropped"}

STYLE = """
:root { --ink:#1b1b1b; --muted:#5b5b5b; --line:#d8d8d8; --accent:#1f4e8c; --paper:#fff; --soft:#f4f6f9;
  --ok:#1d6b3a; --warn:#8a5a00; --bad:#a1260d; }
@media (prefers-color-scheme: dark) { :root { --ink:#e8e8e8; --muted:#a8a8a8; --line:#3a3a3a; --accent:#8db4ef;
  --paper:#151515; --soft:#1f2329; --ok:#7fd19b; --warn:#f0c060; --bad:#ff9a85; } }
body { font: 16px/1.5 system-ui, sans-serif; color: var(--ink); background: var(--paper); margin: 0; }
main { max-width: 60rem; margin: 0 auto; padding: 1.25rem 1rem 3rem; }
h1 { font-size: 1.4rem; margin: 0 0 .25rem; } h2 { font-size: 1.15rem; margin: 1.75rem 0 .5rem; }
.muted { color: var(--muted); font-size: .9rem; }
.buckets { display: flex; gap: .75rem; flex-wrap: wrap; margin: 1rem 0; }
.bucket { flex: 1 1 12rem; border: 1px solid var(--line); border-radius: 8px; padding: .75rem 1rem; }
.bucket b { font-size: 1.8rem; display: block; line-height: 1.1; }
.clean b { color: var(--ok); } .review b { color: var(--warn); } .broken b { color: var(--bad); }
.item { border: 1px solid var(--line); border-radius: 8px; padding: .75rem 1rem; margin: .6rem 0; }
.item .src { white-space: pre-wrap; background: var(--soft); border-radius: 6px; padding: .5rem .65rem;
  font-size: .9rem; margin: .4rem 0; }
.item .why { font-size: .9rem; } .tag { font-size: .8rem; font-weight: 600; text-transform: uppercase;
  letter-spacing: .03em; }
.controls { display: flex; gap: .75rem; align-items: center; flex-wrap: wrap; margin-top: .5rem; font-size: .95rem; }
.controls input[type=text] { flex: 1 1 14rem; font: inherit; padding: .3rem .45rem; border: 1px solid var(--line);
  border-radius: 6px; background: var(--paper); color: var(--ink); }
button { font: inherit; background: var(--accent); color: #fff; border: 0; border-radius: 6px; padding: .5rem 1rem;
  cursor: pointer; }
.decided { font-weight: 600; } details { margin: .5rem 0; } summary { cursor: pointer; }
table { border-collapse: collapse; width: 100%; font-size: .88rem; }
td, th { border-bottom: 1px solid var(--line); padding: .3rem .45rem; text-align: left; vertical-align: top; }
"""


def _e(s) -> str:
    return html.escape(str(s or ""))


def _item(r: dict, controls: bool) -> str:
    cands = "".join(f"<li>{_e(c)}</li>" for c in r.get("candidates") or [])
    model = r.get("model")
    extra = ""
    if cands:
        extra += f"<div class='why'>Candidates:<ul>{cands}</ul></div>"
    if model:
        extra += (f"<div class='why'>Model ({_e(model.get('model'))}): {_e(model.get('outcome'))}. "
                  f"{_e(model.get('detail'))}</div>")
    state = ""
    if r.get("review") == "accepted":
        state = "<div class='decided'>Accepted by you" + (f": {_e(r.get('review_note'))}" if r.get("review_note")
                                                          else "") + "</div>"
    elif r.get("review") == "rejected":
        state = "<div class='decided'>Rejected by you; not in the print.</div>"
    ctl = ""
    if controls:
        name = _e(r["id"])
        now = {"accepted": "accept", "rejected": "reject"}.get(r.get("review"), "")
        on = lambda v: " checked" if v == now else ""
        ctl = (f"<div class='controls' data-id='{name}' data-sha='{_e(r.get('source_sha'))}' data-now='{now}'>"
               f"<label><input type='radio' name='d-{name}' value='accept'{on('accept')}> Accept</label>"
               f"<label><input type='radio' name='d-{name}' value='reject'{on('reject')}> Reject</label>"
               f"<label><input type='radio' name='d-{name}' value=''{on('')}> Undecided</label>"
               f"<input type='text' placeholder='Note (optional)' aria-label='Note' "
               f"value='{_e(r.get('review_note'))}'></div>")
    return (f"<div class='item' id='i-{_e(r['id'])}'><span class='tag'>{_e(r['status'])}</span> "
            f"<span class='muted'>{_e(r['id'])} · {_e(r.get('target'))}</span>"
            f"<div class='src'>{_e(r.get('source'))}</div><div class='why'>{_e(r.get('detail'))}</div>"
            f"{extra}{state}{ctl}</div>")


def page(a) -> str:
    rows = a.instructions
    by = {"clean": [], "review": [], "broken": []}
    for r in rows:
        by[r.get("bucket", "broken")].append(r)
    cards = "".join(f"<div class='bucket {k}'><b>{len(v)}</b>{LABEL[k]}<div class='muted'>{WHAT[k]}</div></div>"
                    for k, v in by.items())
    # A decided item stays listed under Needs review with its decision, so it can be changed.
    review = [r for r in rows if r.get("review") in ("accepted", "rejected") or r.get("bucket") == "review"]
    review_html = "".join(_item(r, controls=True) for r in review) or \
        "<p class='muted'>Nothing needs review.</p>"
    broken = [r for r in by["broken"] if r.get("review") != "rejected"]
    broken_html = "".join(_item(r, controls=False) for r in broken) or "<p class='muted'>Nothing is broken.</p>"
    clean_rows = "".join(f"<tr><td>{_e(r['status'])}</td><td>{_e(r.get('target'))}</td><td>{_e(r.get('detail'))}"
                         f"</td></tr>" for r in by["clean"] if r.get("review") != "accepted")
    ignored = a.decisions_ignored or []
    ign = "".join(f"<li>{_e(d['id'])} ({_e(d.get('decision'))}): {_e(d['reason'])}</li>" for d in ignored)
    meta = {"input_hash": a.input_hash, "release_point": a.release_point, "title": a.title}
    save = ("<p><button id='save'>Save decisions.json</button> <span class='muted' id='saved'>Then run "
            "<code>ramseyer analyze DRAFT --decisions decisions.json</code>, or open the draft in the app, where "
            "choices apply at once.</span></p>") if review else ""
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Summary: {_e(a.title)}</title>
<style>{STYLE}</style></head><body><main>
<h1>{_e(a.title)}</h1>
<div class="muted">Checked against U.S. Code release point {_e(a.release_point)} · input sha256
{_e(a.input_hash[:16])}… · {_e(a.generated)} · ramseyer {_e(a.version)}</div>
<div class="buckets">{cards}</div>
<p class="muted">Open <a href="comparative.html">the comparative print</a>, <a href="comparative-working.html">the
working redline</a> or <a href="comparative.docx">the Word version</a>. Every instruction is in one of the three
groups.</p>
{"<h2>Decisions not applied</h2><ul>" + ign + "</ul>" if ign else ""}
<h2>Needs review ({len(by["review"])})</h2>{review_html}{save}
<h2>Broken ({len(by["broken"])})</h2>{broken_html}
<details><summary><b>Clean ({len(by["clean"])})</b></summary>
<table><tr><th>Status</th><th>Target</th><th>What was done</th></tr>{clean_rows}</table></details>
</main><script>
const META = {json.dumps(meta)};
const decisions = {{}};
document.querySelectorAll('.controls').forEach(c => {{
  const id = c.dataset.id, sha = c.dataset.sha, note = c.querySelector('input[type=text]');
  if (c.dataset.now) decisions[id] = {{decision: c.dataset.now, source_sha: sha, note: note.value}};
  const put = () => {{
    const v = c.querySelector('input[type=radio]:checked').value;
    if (v) decisions[id] = {{decision: v, source_sha: sha, note: note.value}}; else delete decisions[id];
    if (window.parent !== window && window.parent.ramseyerDecide) window.parent.ramseyerDecide(id, v, sha, note.value);
  }};
  c.querySelectorAll('input[type=radio]').forEach(x => x.onchange = put);
  note.onchange = () => c.querySelector('input[type=radio]:checked').value && put();
}});
const save = document.getElementById('save');
if (save) save.onclick = () => {{
  const body = JSON.stringify({{...META, decisions}}, null, 1);
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([body], {{type: 'application/json'}}));
  a.download = 'decisions.json'; a.click();
  document.getElementById('saved').textContent = Object.keys(decisions).length + ' decision(s) saved.';
}};
</script></body></html>"""
