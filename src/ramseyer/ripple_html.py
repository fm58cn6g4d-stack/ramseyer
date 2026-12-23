"""M9: the ripple graph as one self-contained HTML file (docs/08-ripple-graph.md, "Rendering").

Cytoscape.js 3.30.2 (MIT) is embedded in the page rather than loaded from cdnjs, so the graph opens offline and on
networks that block CDNs; the file is cdnjs's own, checked against its SHA-256 before it is used. Node color is the
Code title and size the in-degree; clicking a node shows its text, the sentences that link it and a link to
uscode.house.gov. Filters: title, hop count and edge type; the visible edges export to CSV; a cap of about 300 nodes
with a show-more control and a list of anything hidden. Definition edges say "Possible" wherever they appear.
"""
from __future__ import annotations

import hashlib
import html
import json
from pathlib import Path

from ramseyer.ripple import Ripple

ASSET = Path(__file__).with_name("assets") / "cytoscape-3.30.2.min.js"
ASSET_SHA256 = "83e8c54a6bec655bfd81df07df605649c268af69aeca67a5ea2da54ea42dac81"


def _cytoscape() -> str:
    data = ASSET.read_bytes()
    if hashlib.sha256(data).hexdigest() != ASSET_SHA256:
        raise RuntimeError(f"{ASSET.name} does not match the cdnjs file it was taken from; not embedding it")
    return data.decode("utf-8").replace("</script", "<\\/script")


CSS = """
:root { --ink:#1b1b1b; --muted:#5b5b5b; --line:#d8d8d8; --paper:#fff; --soft:#f4f6f9; --accent:#1f4e8c; --warn:#a1260d;
  --possible:#7a5c00; }
@media (prefers-color-scheme: dark) { :root:not([data-theme="light"]) { --ink:#e8e8e8; --muted:#a8a8a8; --line:#3a3a3a;
  --paper:#151515; --soft:#1f2329; --accent:#8db4ef; --warn:#ff8a70; --possible:#e3c35a; } }
:root[data-theme="dark"] { --ink:#e8e8e8; --muted:#a8a8a8; --line:#3a3a3a; --paper:#151515; --soft:#1f2329;
  --accent:#8db4ef; --warn:#ff8a70; --possible:#e3c35a; }
* { box-sizing: border-box; }
body { margin: 0; font: 15px/1.45 system-ui, sans-serif; color: var(--ink); background: var(--paper); }
header { padding: 12px 16px; border-bottom: 1px solid var(--line); }
h1 { font-size: 1.2rem; margin: 0 0 2px; } .muted { color: var(--muted); font-size: .85rem; }
.wrap { display: grid; grid-template-columns: 260px 1fr 320px; height: calc(100vh - 64px); }
@media (max-width: 900px) { .wrap { grid-template-columns: 1fr; height: auto; } #cy { height: 70vh; } }
aside { padding: 12px 16px; overflow: auto; border-right: 1px solid var(--line); }
#info { border-right: 0; border-left: 1px solid var(--line); }
#cy { min-height: 400px; background: var(--paper); }
fieldset { border: 1px solid var(--line); border-radius: 6px; margin: 0 0 12px; padding: 8px 10px; }
legend { font-weight: 600; font-size: .85rem; } label { display: block; font-size: .88rem; }
button { font: inherit; border: 1px solid var(--line); background: var(--soft); color: var(--ink); border-radius: 6px;
  padding: 4px 10px; cursor: pointer; margin: 2px 0; }
.tag { display: inline-block; font-size: .75rem; padding: 0 6px; border-radius: 4px; border: 1px solid var(--line); }
.possible { color: var(--possible); border-color: var(--possible); } .warning { color: var(--warn); border-color: var(--warn); }
#info a { color: var(--accent); } #info p { margin: 6px 0; } .edge { border-top: 1px solid var(--line); padding: 6px 0; }
"""

JS = r"""
const D = JSON.parse(document.getElementById('ripple-data').textContent);
const LABEL = {cites: 'cites', cited_by: 'cited by', definition: 'Possible (text match, not a formal reference)',
               redesignation: 'Warning: broken by redesignation'};
const PALETTE = ['#1f77b4','#d62728','#2ca02c','#9467bd','#8c564b','#e377c2','#17becf','#bcbd22','#ff7f0e','#7f7f7f',
                 '#393b79','#637939','#8c6d31','#843c39','#7b4173','#3182bd'];
const titles = [...new Set(D.nodes.map(n => n.title))].sort((a, b) => (parseInt(a) || 999) - (parseInt(b) || 999));
const color = t => PALETTE[titles.indexOf(t) % PALETTE.length];
let shown = Math.min(D.cap, D.nodes.length);
const byId = new Map(D.nodes.map(n => [n.id, n]));
function esc(s) { return String(s).replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c])); }
const elements = D.nodes.map((n, k) => ({group: 'nodes', data: {id: 'n' + n.id, label: n.cite, title: n.title,
  color: color(n.title), size: 18 + 6 * Math.log2(1 + n.in_degree), amended: n.kind === 'amended' ? 1 : 0,
  hop: n.hop, rank: k}})).concat(D.edges.map((e, k) => ({group: 'edges', data: {id: 'e' + k, source: 'n' + e.src,
  target: 'n' + e.dst, type: e.type, hop: e.hop, cross: e.cross_title ? 1 : 0}})));
const cy = cytoscape({container: document.getElementById('cy'), elements, wheelSensitivity: 0.2,
  style: [
    {selector: 'node', style: {'background-color': 'data(color)', width: 'data(size)', height: 'data(size)',
      label: 'data(label)', 'font-size': 9, color: getComputedStyle(document.body).color, 'text-valign': 'bottom'}},
    {selector: 'node[amended = 1]', style: {'border-width': 4, 'border-color': '#000', shape: 'round-rectangle'}},
    {selector: 'edge', style: {width: 1.2, 'curve-style': 'bezier', 'target-arrow-shape': 'triangle',
      'line-color': '#8a8a8a', 'target-arrow-color': '#8a8a8a', 'arrow-scale': .7}},
    {selector: 'edge[cross = 1]', style: {width: 2.4, 'line-color': '#1f4e8c', 'target-arrow-color': '#1f4e8c'}},
    {selector: 'edge[type = "definition"]', style: {'line-style': 'dashed', 'line-color': '#b08900',
      'target-arrow-color': '#b08900'}},
    {selector: 'edge[type = "redesignation"]', style: {width: 3, 'line-color': '#c0392b', 'target-arrow-color': '#c0392b'}},
    {selector: '.off', style: {display: 'none'}}, {selector: ':selected', style: {'overlay-opacity': .25}}]});
function visible() {
  const hop = +document.getElementById('hop').value;
  const types = new Set([...document.querySelectorAll('.etype:checked')].map(x => x.value));
  const ts = new Set([...document.querySelectorAll('.title:checked')].map(x => x.value));
  cy.batch(() => {
    cy.nodes().forEach(n => n.toggleClass('off', n.data('rank') >= shown && !n.data('amended') ||
                                          n.data('hop') > hop || !ts.has(n.data('title'))));
    cy.edges().forEach(e => e.toggleClass('off', !types.has(e.data('type')) || e.data('hop') > hop ||
                                          e.source().hasClass('off') || e.target().hasClass('off')));
  });
  const hidden = D.nodes.filter((n, k) => k >= shown && n.kind !== 'amended');
  document.getElementById('hidden').innerHTML = hidden.length ? '<p class="muted">' + hidden.length +
    ' sections not drawn (above the cap):</p><p>' + hidden.map(n => esc(n.cite)).join(', ') + '</p>' : '';
  document.getElementById('more').disabled = shown >= D.nodes.length;
  document.getElementById('count').textContent = cy.nodes(':visible').length + ' sections, ' +
    cy.edges(':visible').length + ' links shown';
}
function layout() {
  const l = cy.elements(':visible').layout({name: 'concentric', animate: false, minNodeSpacing: 8,
    concentric: n => n.data('amended') ? 3 : 3 - n.data('hop'), levelWidth: () => 1});
  l.one('layoutstop', () => { window.rippleReady = performance.now(); }); l.run();
}
function link(n) {
  const m = n.identifier.match(/^\/us\/usc\/t(\w+)\/s([^/]+)$/);
  return m ? 'https://uscode.house.gov/view.xhtml?req=granuleid:USC-prelim-title' + m[1] + '-section' + m[2] +
    '&num=0&edition=prelim' : '';
}
cy.on('tap', 'node', ev => {
  const n = byId.get(+ev.target.id().slice(1)), url = link(n);
  const es = D.edges.filter(e => e.src === n.id || e.dst === n.id).slice(0, 40);
  document.getElementById('info').innerHTML = '<h2 style="font-size:1rem">' + esc(n.cite) + '</h2>' +
    '<p class="muted">' + (n.kind === 'amended' ? 'Amended by the bill' : 'Neighbor, hop ' + n.hop) + ' · ' +
    n.in_degree + ' formal references into it' + (n.kind !== 'amended' ? ' · linked to ' + n.connects +
    ' amended sections' : '') + '</p>' + (url ? '<p><a href="' + esc(url) + '" target="_blank" rel="noopener">' +
    'Open on uscode.house.gov</a></p>' : '') + '<p>' + esc(n.heading) + '</p><p class="muted">' + esc(n.snippet) +
    '</p>' + es.map(e => '<div class="edge"><span class="tag ' + (e.type === 'definition' ? 'possible' :
    e.type === 'redesignation' ? 'warning' : '') + '">' + esc(LABEL[e.type]) + '</span> ' + esc(byId.get(e.src).cite) +
    ' → ' + esc(byId.get(e.dst).cite) + (e.count > 1 ? ' (' + e.count + ' references)' : '') + '<br><span class="muted">' +
    esc(e.detail) + '</span></div>').join('');
});
document.querySelectorAll('input, select').forEach(x => x.addEventListener('change', () => { visible(); layout(); }));
document.getElementById('more').onclick = () => { shown += D.cap; visible(); layout(); };
document.getElementById('csv').onclick = () => {
  const q = s => '"' + String(s).replace(/"/g, '""') + '"';
  const rows = [['from', 'to', 'type', 'label', 'references', 'cross_title', 'detail']].concat(
    cy.edges(':visible').map(e => { const d = D.edges[+e.id().slice(1)];
      return [byId.get(d.src).cite, byId.get(d.dst).cite, d.type, d.label, d.count, d.cross_title, d.detail]; }));
  const blob = new Blob([rows.map(r => r.map(q).join(',')).join('\n')], {type: 'text/csv'});
  const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = 'ripple-edges.csv'; a.click();
};
document.getElementById('titles').innerHTML = titles.map(t => '<label><input type="checkbox" class="title" value="' +
  esc(t) + '" checked> <span style="color:' + color(t) + '">■</span> Title ' + esc(t) + '</label>').join('');
document.querySelectorAll('.title').forEach(x => x.addEventListener('change', () => { visible(); layout(); }));
visible(); layout();
"""


def render(r: Ripple, *, title: str = "Ripple graph", cap: int | None = None) -> str:
    data = r.as_dict()
    data["cap"] = cap or 300
    # Every "<" written as \u003c: no "</script" and no "<!--" can reach the HTML parser (review of #33).
    blob = json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")
    amended = sum(n.kind == "amended" for n in r.nodes)
    hops = max([e.hop for e in r.edges] or [1])
    notes = "".join(f"<p class='muted'>{html.escape(n)}</p>" for n in r.notes + [
        f"Not in the index: {u}" for u in r.unresolved])
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{html.escape(title)}</title>
<style>{CSS}</style></head><body>
<header><h1>{html.escape(title)}</h1><div class="muted">{amended} amended sections, {len(r.nodes) - amended} neighbors,
{len(r.edges)} links. Checked against release point {html.escape(r.release_point)}; generated {html.escape(r.generated)}.
Dashed links are <span class="tag possible">Possible</span>: the defined term appears in the text, which is not a
formal reference. <span id="count"></span></div></header>
<div class="wrap"><aside>
<fieldset><legend>Links</legend>
<label><input type="checkbox" class="etype" value="cites" checked> Cites (formal reference)</label>
<label><input type="checkbox" class="etype" value="cited_by" checked> Cited by (formal reference)</label>
<label><input type="checkbox" class="etype" value="definition" checked> Definition use (Possible)</label>
<label><input type="checkbox" class="etype" value="redesignation" checked> Broken by redesignation (Warning)</label>
</fieldset>
<fieldset><legend>Reach</legend><select id="hop"><option value="1">1 hop</option>
{'<option value="2">2 hops</option>' if hops > 1 else ''}</select>
<p class="muted">1 hop: links that touch an amended section. 2 hops adds the formal references of the sections it
cites or is cited by; a link between two neighbors is a second-hop link and shows with 2 hops.</p></fieldset>
<fieldset><legend>Titles</legend><div id="titles"></div></fieldset>
<button id="more">Show more sections</button> <button id="csv">Export visible links (CSV)</button>
<div id="hidden"></div>{notes}
</aside><div id="cy" role="img" aria-label="Graph of the amended sections and what they reference"></div>
<aside id="info"><p class="muted">Click a section to see its text, the sentences that link it, and a link to the Code.</p>
</aside></div>
<script type="application/json" id="ripple-data">{blob}</script>
<script>{_cytoscape()}</script><script>{JS}</script></body></html>"""
