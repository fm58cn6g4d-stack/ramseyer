"""M8: the first version of the local app (docs/11-packaging.md): a page in the web browser that runs on this machine
only. Drop a draft, click Analyze, read the summary and the comparative print, download the Word version.

The server listens on 127.0.0.1 only, so nothing outside this computer can reach it, and drafts are never sent
anywhere; each analysis is also written to a report folder under var/app/. Python's standard library serves the page;
nothing else is installed for it. Finished in M12: summary with accept and reject controls that apply at once and are
saved as decisions.json beside the report, and a reminder (with an Update button) when OLRC has a newer copy of the
Code than this machine uses.
"""
from __future__ import annotations

import html
import json
import secrets
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from ramseyer import config

PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>ramseyer</title><style>
:root { --ink:#1b1b1b; --muted:#5b5b5b; --line:#d8d8d8; --accent:#1f4e8c; --paper:#fff; --soft:#f4f6f9; }
@media (prefers-color-scheme: dark) { :root { --ink:#e8e8e8; --muted:#a8a8a8; --line:#3a3a3a; --accent:#8db4ef;
  --paper:#151515; --soft:#1f2329; } }
body { font: 16px/1.5 system-ui, sans-serif; color: var(--ink); background: var(--paper); margin: 0; }
main { max-width: 60rem; margin: 0 auto; padding: 1.5rem 1rem 4rem; }
h1 { font-size: 1.5rem; margin: 0 0 .25rem; } .muted { color: var(--muted); font-size: .9rem; }
#drop { border: 2px dashed var(--line); border-radius: 10px; padding: 2rem 1rem; text-align: center; margin: 1.25rem 0;
  background: var(--soft); cursor: pointer; } #drop.over { border-color: var(--accent); }
button { font: inherit; background: var(--accent); color: #fff; border: 0; border-radius: 6px; padding: .55rem 1.1rem;
  cursor: pointer; } button[disabled] { opacity: .5; cursor: default; }
.tabs { display: flex; gap: .25rem; border-bottom: 1px solid var(--line); margin-top: 1.5rem; flex-wrap: wrap; }
.tabs button { background: none; color: var(--ink); border-radius: 6px 6px 0 0; }
.tabs button.on { background: var(--soft); color: var(--accent); font-weight: 600; }
.panel { display: none; padding-top: 1rem; } .panel.on { display: block; }
iframe { width: 100%; height: 75vh; border: 1px solid var(--line); border-radius: 6px; background: #fff; }
table { border-collapse: collapse; width: 100%; font-size: .9rem; } td, th { border-bottom: 1px solid var(--line);
  padding: .35rem .5rem; text-align: left; vertical-align: top; } .err { color: #a1260d; }
#update { border: 1px solid var(--line); border-radius: 8px; padding: .6rem .9rem; margin-top: 1rem; }
#update button { margin-left: .5rem; padding: .3rem .8rem; }
</style></head><body><main>
<h1>ramseyer</h1><div class="muted">Maps a draft bill onto the U.S. Code. Runs on this computer only; nothing is
uploaded. Code checked against release point <span id="rp">__RP__</span>.</div>
<div id="update" class="muted" hidden></div>
<div id="drop">Drop a draft here (Word .docx, .txt, .md or bill .xml), or click to choose a file<br>
<span class="muted" id="fname">No file chosen</span><input type="file" id="file" accept=".docx,.txt,.md,.xml" hidden></div>
<label class="muted"><input type="checkbox" id="reject"> Word drafts: reject tracked changes (default: accept them)</label><br>
<button id="go" disabled>Analyze</button> <span class="muted" id="state"></span>
<div id="results" hidden>
<div class="tabs"><button data-p="sum" class="on">Summary</button><button data-p="committee">Comparative print
</button><button data-p="working">Working redline</button><button data-p="ripple">Ripple graph</button><button
data-p="ledger">Ledger and flags</button><button data-p="list">All instructions</button></div>
<div class="panel on" id="p-sum"><p id="sumline"></p><iframe id="f-sum" title="Summary"></iframe></div>
<div class="panel" id="p-ledger"></div><div class="panel" id="p-list"></div>
<div class="panel" id="p-committee"><iframe id="f-committee" title="Comparative print"></iframe></div>
<div class="panel" id="p-working"><iframe id="f-working" title="Working redline"></iframe></div>
<div class="panel" id="p-ripple"><iframe id="f-ripple" title="Ripple graph"></iframe></div>
</div>
<h2 style="font-size:1.2rem;margin-top:2.5rem">Compare two versions</h2>
<div class="muted">Two versions of a bill (for example as introduced and as reported), or a bill and an amendment to it
(both bill .xml). Runs on this computer only.</div>
<p><label>First version <input type="file" id="cmpA" accept=".docx,.txt,.md,.xml"></label><br>
<label>Second version, or the amendment <input type="file" id="cmpB" accept=".docx,.txt,.md,.xml"></label><br>
<label class="muted"><input type="checkbox" id="cmpAmend"> The second file is an amendment to the first: apply it</label><br>
<label class="muted"><input type="checkbox" id="cmpEffect"> Also compare each version's effect on current law (slower)</label></p>
<button id="cmpGo">Compare</button> <span class="muted" id="cmpState"></span>
<div id="cmpOut" hidden><p id="cmpLine"></p><iframe id="f-cmp" title="Comparison"></iframe></div>
</main><script>
const TOKEN = "__TOKEN__";
let chosen = null;
const drop = document.getElementById('drop'), file = document.getElementById('file'), go = document.getElementById('go');
function pick(f) { chosen = f; document.getElementById('fname').textContent = f.name; go.disabled = false; }
drop.onclick = () => file.click(); file.onchange = () => file.files[0] && pick(file.files[0]);
drop.ondragover = e => { e.preventDefault(); drop.classList.add('over'); };
drop.ondragleave = () => drop.classList.remove('over');
drop.ondrop = e => { e.preventDefault(); drop.classList.remove('over'); e.dataTransfer.files[0] && pick(e.dataTransfer.files[0]); };
document.querySelectorAll('.tabs button').forEach(b => b.onclick = () => {
  document.querySelectorAll('.tabs button').forEach(x => x.classList.toggle('on', x === b));
  document.querySelectorAll('.panel').forEach(p => p.classList.toggle('on', p.id === 'p-' + b.dataset.p)); });
function esc(s) { return String(s).replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c])); }
const money = n => n === null || n === undefined ? '' : '$' + Number(n).toLocaleString('en-US');
function ledgerHtml(d) {
  const f = d.findings; if (!f) return '';
  const rows = f.ledger.map(r => '<tr' + (r.change === 'removed or replaced' && r.in_effect === 'expired' ? ' class="muted"' : '') + '><td>' +
    esc(r.change) + (r.status === 'UNRESOLVED' ? ' <b class="err">UNRESOLVED</b>' : '') +
    (r.change === 'removed or replaced' ? (r.in_effect === 'expired' ? '<br><small>already expired (FY' + r.fy_end + '); no money changes</small>' :
      r.in_effect === 'in effect' ? '<br><b class="err">still in effect</b>' : '<br><small>years not read</small>') : '') +
    '</td><td>' + money(r.amount) + (r.kind === 'each_year' ? ' a year' : r.kind === 'ongoing' ? ' a year, ongoing' : '') +
    '</td><td>' + (r.fy_start ? 'FY' + r.fy_start + (r.fy_end && r.fy_end !== r.fy_start ? '–' + r.fy_end : r.kind === 'ongoing' ? ' on' : '') : esc(r.kind)) +
    '</td><td>' + money(r.total) + '</td><td>' + esc(r.program) + '</td><td>' + esc(r.target) + '</td><td>' + esc(r.bill_loc) +
    '</td><td title="' + esc(r.sentence) + '">' + esc(r.reason || (r.sentence.length > 160 ? r.sentence.slice(0, 160) + '…' : r.sentence)) +
    '</td></tr>').join('');
  return '<h3>Authorization ledger</h3>' + (f.ledger.length ? '<table><tr><th>Change</th><th>Amount</th><th>Years</th>' +
    '<th>Total</th><th>Program</th><th>Where</th><th>Bill</th><th>Sentence</th></tr>' + rows + '</table>' :
    '<p class="muted">No authorizations of appropriations are added, changed or removed.</p>') +
    '<p><a href="/report/' + d.id + '/ledger.csv" download>Download the ledger (CSV)</a> · <a href="/report/' + d.id +
    '/flags.json" download>Flags and ledger (JSON)</a></p>';
}
function flagsHtml(d) {
  const f = d.findings; if (!f) return '';
  const fl = f.flags.map(x => '<tr><td>' + esc(x.severity) + '</td><td>' + esc(x.label) + '</td><td>' + esc(x.bill_loc) +
    '</td><td>' + esc(x.evidence) + '</td></tr>').join('');
  const cc = f.cross_cutting.map(c => esc(c.name) + ': ' + (c.present ? 'referenced' : 'not referenced')).join('; ');
  return '<h3>Flags</h3><p class="muted">Each flag quotes the text that triggered it; judgment stays with you. ' +
    'Referral guesses are heuristic. ' + f.unverified_cites.length + ' rule cites are still marked verify first.</p>' +
    (fl ? '<table><tr><th>Level</th><th>Flag</th><th>Bill</th><th>Evidence</th></tr>' + fl + '</table>' : '') +
    '<p class="muted">Cross-cutting requirements in the new text (present or absent only): ' + cc + '</p>';
}
let current = null;
window.ramseyerDecide = async (id, decision, sha, note) => {
  if (!current) return;
  document.getElementById('state').textContent = 'Applying your decision…';
  const r = await fetch('/decide', {method: 'POST', headers: {'X-Token': TOKEN, 'Content-Type': 'application/json'},
    body: JSON.stringify({rid: current, id, decision, source_sha: sha, note})});
  const d = await r.json();
  if (!r.ok) { document.getElementById('state').innerHTML = '<span class="err">' + esc(d.error) + '</span>'; return; }
  document.getElementById('state').textContent = 'Decision applied and saved (decisions.json beside the report).';
  show(d, false);
};
go.onclick = async () => {
  go.disabled = true; document.getElementById('state').textContent = 'Analyzing… (a large bill can take a few minutes)';
  const r = await fetch('/analyze?name=' + encodeURIComponent(chosen.name) +
                        (document.getElementById('reject').checked ? '&changes=reject' : ''),
                        {method: 'POST', headers: {'X-Token': TOKEN}, body: chosen});
  const d = await r.json(); go.disabled = false;
  if (!r.ok) { document.getElementById('state').innerHTML = '<span class="err">' + esc(d.error) + '</span>'; return; }
  document.getElementById('state').textContent = 'Done.' + (d.decisions_applied ?
    ' ' + d.decisions_applied + ' earlier decision(s) applied from decisions.json.' : '');
  show(d, true);
};
function show(d, reloadAll) {
  current = d.id;
  const t = '?t=' + Date.now();
  document.getElementById('f-sum').src = '/report/' + d.id + '/summary.html' + t;
  document.getElementById('results').hidden = false;
  document.getElementById('f-committee').src = '/report/' + d.id + '/comparative.html' + t;
  document.getElementById('f-working').src = '/report/' + d.id + '/comparative-working.html' + t;
  document.getElementById('f-ripple').src = d.ripple ? '/report/' + d.id + '/ripple.html' + t : 'about:blank';
  const counts = Object.entries(d.counts).map(([k, v]) => '<b>' + v + '</b> ' + esc(k)).join(' · ');
  const rows = d.instructions.map(i => '<tr><td>' + esc(i.status) + '</td><td>' + esc(i.target) + '</td><td>' +
    esc(i.source) + '</td><td>' + esc(i.detail) + '</td></tr>').join('');
  const w = d.draft ? '<p class="muted">Word draft: tracked changes ' + esc(d.draft.tracked_changes) + 'ed (' +
    d.draft.insertions + ' insertions, ' + d.draft.deletions + ' deletions); ' + d.draft.comments +
    ' comments and ' + d.draft.footnotes + ' footnotes not read as draft text.' +
    (d.draft.skipped_blocks ? ' <span class="err">' + d.draft.skipped_blocks +
     ' embedded documents were NOT read.</span>' : '') + '</p>' : '';
  document.getElementById('sumline').innerHTML = w + '<a href="/report/' + d.id +
    '/comparative.docx" download>Download the Word version</a> · <span class="muted">Report folder: ' +
    esc(d.folder) + '</span>';
  document.getElementById('p-ledger').innerHTML = ledgerHtml(d) + flagsHtml(d);
  document.getElementById('p-list').innerHTML = '<p>' + counts + '</p><p class="muted">Release point ' +
    esc(d.release_point) + ' · input ' + esc(d.input_hash.slice(0, 12)) + ' · ' + esc(d.generated) + '</p>' +
    '<table><tr><th>Status</th><th>Target</th><th>Instruction</th><th>Why</th></tr>' + rows + '</table>';
}
document.getElementById('cmpGo').onclick = async () => {
  const a = document.getElementById('cmpA').files[0], b = document.getElementById('cmpB').files[0];
  const st = document.getElementById('cmpState');
  if (!a || !b) { st.textContent = 'Choose both files.'; return; }
  st.textContent = 'Comparing…';
  const body = new Blob([await a.arrayBuffer(), await b.arrayBuffer()]);
  const q = '?a=' + encodeURIComponent(a.name) + '&b=' + encodeURIComponent(b.name) + '&alen=' + a.size +
    (document.getElementById('cmpAmend').checked ? '&amend=1' : '') + (document.getElementById('cmpEffect').checked ? '&effect=1' : '');
  const r = await fetch('/compare' + q, {method: 'POST', headers: {'X-Token': TOKEN}, body});
  const d = await r.json();
  if (!r.ok) { st.innerHTML = '<span class="err">' + esc(d.error) + '</span>'; return; }
  st.textContent = 'Done.';
  document.getElementById('cmpOut').hidden = false;
  document.getElementById('cmpLine').innerHTML = esc(d.summary) + ' · <span class="muted">Report folder: ' + esc(d.folder) + '</span>';
  document.getElementById('f-cmp').src = '/report/' + d.id + '/' + d.page + '?t=' + Date.now();
};
async function status() {
  const r = await fetch('/status', {headers: {'X-Token': TOKEN}}); const d = await r.json(); const u = document.getElementById('update');
  if (d.updating) { u.hidden = false; u.innerHTML = 'Updating the copy of the Code to ' + esc(d.updating) +
    '… (about 3 minutes; the app keeps working)<br><small>' + esc(d.log || '') + '</small>'; setTimeout(status, 3000); return; }
  if (d.update_error) { u.hidden = false; u.innerHTML = '<span class="err">Update failed: ' + esc(d.update_error) + '</span>'; return; }
  if (d.newer) { u.hidden = false; u.innerHTML = 'A newer copy of the U.S. Code is out: release point <b>' + esc(d.current) +
    '</b> (' + esc(d.current_date) + '). This app checks against ' + esc(d.pinned) + '.<button id="upd">Update</button>';
    document.getElementById('upd').onclick = async () => { await fetch('/update', {method: 'POST', headers: {'X-Token': TOKEN}}); status(); };
  } else if (d.error) { u.hidden = false; u.textContent = 'Could not check for a newer copy of the Code (' + d.error + ').'; }
  else { u.hidden = true; }
  if (d.release_point) document.getElementById('rp').textContent = d.release_point;
}
status();
</script></body></html>"""


def make_server(port: int = 0, root: Path | None = None) -> ThreadingHTTPServer:
    """The app's server on 127.0.0.1 (port 0: any free port). Each page load carries a fresh token that analysis
    requests must return, so another web page open in the browser cannot post drafts to it."""
    from ramseyer import analyze as an
    from ramseyer.analyze import analyze, load_decisions, resolver, write_report
    root = root or config.load().var / "app"
    token = secrets.token_urlsafe(16)
    resolver()
    drafts: dict[str, tuple[str, bytes, str]] = {}      # report id -> the draft, in memory only, for re-runs
    job: dict = {"updating": None, "log": "", "error": None}

    def run_update():
        from ramseyer.update import SyncError, sync_release

        def log(line):
            job["log"] = str(line)[-300:]
        try:
            sync_release("current", update_pin=True, log=log)
            an._resolver = None                 # the next analysis uses the new copy of the Code
            resolver()
        except (SyncError, OSError) as e:
            job["error"] = str(e)
        except Exception as e:                  # any other failure is shown too, never silent (review of #39)
            job["error"] = f"{type(e).__name__}: {e}"
        finally:
            job["updating"] = None

    def result(a, rid: str) -> dict:
        return {"id": rid, "counts": a.counts, "instructions": a.instructions, "release_point": a.release_point,
                "input_hash": a.input_hash, "generated": a.generated, "draft": a.draft,
                "ripple": bool(a.ripple_html), "folder": str(root / rid),
                "decisions_applied": len(a.decisions_applied or {}),
                "findings": a.findings.as_dict() if a.findings is not None else None}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):            # quiet: drafts' names are not logged
            pass

        def _local(self) -> bool:
            """Only requests addressed to this server by its own name. A page elsewhere that rebinds its domain to
            127.0.0.1 (DNS rebinding) still sends its own Host, and is refused (review of #21)."""
            port = self.server.server_address[1]
            return self.headers.get("Host", "") in (f"127.0.0.1:{port}", f"localhost:{port}")

        def _same_origin(self) -> bool:
            """A draft may be posted only from the app's own page."""
            port = self.server.server_address[1]
            return self.headers.get("Origin", "") in (f"http://127.0.0.1:{port}", f"http://localhost:{port}")

        def _send(self, code: int, body: bytes, kind: str, extra: dict | None = None):
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if not self._local():
                return self._send(403, b"not allowed", "text/plain")
            if self.path in ("/", "/index.html"):
                page = PAGE.replace("__TOKEN__", token).replace("__RP__", html.escape(resolver().ix.release_point))
                return self._send(200, page.encode(), "text/html; charset=utf-8")
            if self.path == "/status":
                if self.headers.get("X-Token") != token:
                    return self._send(403, b"not allowed", "text/plain")
                from ramseyer.update import check
                st = check() if not job["updating"] else {}
                st.update(release_point=resolver().ix.release_point, updating=job["updating"], log=job["log"],
                          update_error=job["error"])
                return self._send(200, json.dumps(st).encode(), "application/json")
            parts = self.path.split("?")[0].split("/")
            if len(parts) == 4 and parts[1] == "report" and parts[2].isalnum() and \
                    parts[3] in ("comparative.html", "comparative-working.html", "comparative.docx", "ripple.html",
                                 "ledger.csv", "flags.json", "summary.html", "run.log", "ir.json",
                                 "decisions.json", "compare.html", "compare.json", "amend.html", "amend.json",
                                 "amended.txt"):
                path = root / parts[2] / parts[3]
                if path.exists():
                    kind = "text/html; charset=utf-8" if parts[3].endswith(".html") else \
                        "text/plain; charset=utf-8" if parts[3].endswith(".log") else \
                        "text/csv; charset=utf-8" if parts[3].endswith(".csv") else \
                        "application/json; charset=utf-8" if parts[3].endswith(".json") else \
                        "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
                    return self._send(200, path.read_bytes(), kind)
            self._send(404, b"not found", "text/plain")

        def do_POST(self):
            if not self._local() or not self._same_origin() or self.headers.get("X-Token") != token or \
                    self.path.split("?")[0] not in ("/analyze", "/decide", "/update", "/compare"):
                return self._send(403, json.dumps({"error": "not allowed"}).encode(), "application/json")
            if self.path == "/update":
                if not job["updating"]:
                    job.update(updating="the newest release point", log="", error=None)
                    threading.Thread(target=run_update, daemon=True).start()
                return self._send(200, b"{}", "application/json")
            if self.path == "/decide":
                return self._decide()
            if self.path.startswith("/compare"):
                return self._compare()
            from urllib.parse import parse_qs, urlparse
            query = parse_qs(urlparse(self.path).query)
            name = query.get("name", ["draft.txt"])[0]
            changes = "reject" if query.get("changes", [""])[0] == "reject" else "accept"
            data = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            import hashlib
            # The same draft read with tracked changes accepted and rejected gets two reports (review of #29).
            rid = hashlib.sha256(data).hexdigest()[:15] + ("r" if changes == "reject" else "a")
            # Decisions made earlier on this draft, saved beside its report, apply again.
            dpath = root / rid / "decisions.json"
            dec = load_decisions(dpath) if dpath.exists() else None
            try:
                a = analyze(name, data, changes, decisions=dec)
            except ValueError as e:
                return self._send(400, json.dumps({"error": str(e)}).encode(), "application/json")
            drafts.pop(rid, None)
            drafts[rid] = (name, data, changes)
            while len(drafts) > 20:                 # the 20 most recent drafts, for Accept and Reject
                drafts.pop(next(iter(drafts)))
            write_report(a, root / rid)
            self._send(200, json.dumps(result(a, rid), ensure_ascii=False).encode(), "application/json")

        def _compare(self):
            """Compare two versions, or apply an amendment to a bill (M13); the report goes to its own folder."""
            import hashlib
            from urllib.parse import parse_qs, urlparse

            from ramseyer.billcompare import report as rep
            q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
            data = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            try:
                alen = int(q.get("alen", "-1"))
                if not 0 <= alen <= len(data):
                    raise ValueError("bad request")
                a, b = data[:alen], data[alen:]
                na, nb = q.get("a", "first.txt"), q.get("b", "second.txt")
                rid = "c" + hashlib.sha256(data + repr(sorted(q.items())).encode()).hexdigest()[:15]
                folder = root / rid
                if q.get("amend"):
                    res, cmp, after, meta = rep.amend_files(na, a, nb, b)
                    rep.write_amend(res, cmp, after, meta, folder)
                    page = "amend.html"
                    summary = "Instructions: " + ", ".join(f"{v} {k.replace('_', ' ').lower()}"
                                                          for k, v in sorted(res.counts().items()))
                    if meta["needs_print"]:
                        summary += " (page-and-line instructions need the printed bill: use ramseyer amend --print)"
                else:
                    cmp, meta = rep.compare_files(na, a, nb, b)
                    rep.write(cmp, meta, folder)
                    page = "compare.html"
                    summary = "Sections: " + ", ".join(f"{v} {k}" for k, v in sorted(cmp.counts().items()))
                if q.get("effect"):
                    from ramseyer.billcompare.effect import effect, effect_html
                    e = effect(na, a, nb, b) if not q.get("amend") else None
                    if e is not None:
                        p = folder / page
                        p.write_text(p.read_text().replace("<div class=\"counts\">", effect_html(e)
                                                           + "<div class=\"counts\">", 1))
                        summary += " · effect: " + ", ".join(f"{v} {k}" for k, v in sorted(e["counts"].items()))
            except ValueError as e:
                return self._send(400, json.dumps({"error": str(e)}).encode(), "application/json")
            self._send(200, json.dumps({"id": rid, "page": page, "summary": summary, "folder": str(folder)}
                                       ).encode(), "application/json")

        def _decide(self):
            """Apply one review decision at once: save it in decisions.json beside the report and re-run."""
            try:
                req = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
                rid, iid = str(req["rid"]), str(req["id"])
            except (ValueError, KeyError, TypeError):
                return self._send(400, json.dumps({"error": "bad request"}).encode(), "application/json")
            if not rid.isalnum() or rid not in drafts:
                return self._send(400, json.dumps({"error": "analyze the draft again first (the app was restarted, "
                                                           "or the draft is not among the last 20 analyzed)"}
                                                  ).encode(), "application/json")
            name, data, changes = drafts[rid]
            dpath = root / rid / "decisions.json"
            saved = json.loads(dpath.read_text()) if dpath.exists() else {"decisions": {}}
            if req.get("decision") in ("accept", "reject"):
                saved["decisions"][iid] = {"decision": req["decision"], "source_sha": req.get("source_sha"),
                                           "note": str(req.get("note") or "")[:500]}
            else:
                saved["decisions"].pop(iid, None)            # undecided again
            a = analyze(name, data, changes, decisions=saved["decisions"])
            saved.update(input_hash=a.input_hash, release_point=a.release_point, title=a.title)
            write_report(a, root / rid)
            dpath.write_text(json.dumps(saved, indent=1, ensure_ascii=False))
            self._send(200, json.dumps(result(a, rid), ensure_ascii=False).encode(), "application/json")

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def serve(port: int = 0, open_browser: bool = True) -> None:
    server = make_server(port)
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    print(f"ramseyer is running at {url} (only on this computer). Press Ctrl+C to stop.", flush=True)
    if open_browser:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
