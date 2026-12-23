"""M12 gate: packaging and hardening (docs/11-packaging.md). Writes var/m12_gate.md.

The gate installs ramseyer from this folder into a fresh copy, as on a clean machine:
- a new folder holding only the repository's files;
- an empty home directory, with no uv and no Python 3.11 on the PATH, so the installer fetches both;
- no .env, and no var/.

It then runs the quickstart and the app from that copy and checks that every file of the report folder is produced.

  .venv/bin/python scripts/m12_gate.py          # the copy reuses this machine's index (no 1.6 GB download)
  .venv/bin/python scripts/m12_gate.py --full   # the copy downloads and indexes the Code itself (~3 min, ~2 GB)

Not checked here: "a non-programmer installs from the guide on a clean machine". That half of the gate is Espen's,
on their own machine, with INSTALL.md.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPORT_FILES = ["summary.html", "comparative.html", "comparative-working.html", "comparative.docx", "ripple.html",
                "ledger.csv", "ledger.json", "flags.json", "ir.json", "instructions.json", "run.log", "run.json"]


def sh(cmd, env, cwd, timeout=1800) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--full", action="store_true", help="download and index the Code in the clean copy")
    ap.add_argument("--keep", action="store_true", help="keep the clean copy (printed) for inspection")
    args = ap.parse_args()
    checks: list[tuple[str, bool, str]] = []
    base = Path(tempfile.mkdtemp(prefix="m12_clean_"))
    home, repo = base / "home", base / "ramseyer-main"
    home.mkdir()
    files = subprocess.run(["git", "ls-files", "-co", "--exclude-standard"], cwd=ROOT, capture_output=True,
                           text=True, check=True).stdout.split()
    for f in files:
        src = ROOT / f
        if src.is_file() and not src.is_symlink():
            (repo / f).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, repo / f)
    env = {"HOME": str(home), "PATH": "/usr/local/bin:/usr/bin:/bin", "LANG": "C.UTF-8",
           "UV_CACHE_DIR": str(home / ".cache" / "uv"), "UV_PYTHON_INSTALL_DIR": str(home / ".local" / "python")}
    for k in ("HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY", "SSL_CERT_FILE", "REQUESTS_CA_BUNDLE", "https_proxy",
              "http_proxy", "no_proxy"):
        if k in os.environ:                  # this cloud machine reaches the internet through a proxy
            env[k] = os.environ[k]
    env["XDG_CONFIG_HOME"] = str(home / ".config")
    checks.append(("The clean copy holds only the repository's files: no .venv, var/ or .env",
                   not (repo / ".venv").exists() and not (repo / "var").exists() and not (repo / ".env").exists(),
                   f"{len(files)} files copied to {repo}"))

    # 1. The installer, from nothing.
    if not args.full:
        (repo / "var" / "index").mkdir(parents=True)
        for f in (ROOT / "var" / "index").iterdir():
            os.symlink(f.resolve(), repo / "var" / "index" / f.name)
    t0 = time.time()
    flags = [] if args.full else ["--no-sync"]
    inst = sh(["bash", "scripts/install.sh", *flags], env, repo, timeout=3600)
    took = time.time() - t0
    (base / "install.log").write_text(inst.stdout + inst.stderr)
    uv_fetched = (home / ".local" / "bin" / "uv").exists()
    py = repo / ".venv" / "bin" / "python"
    ver = sh([str(py), "--version"], env, repo).stdout.strip() if py.exists() else "none"
    icon = next((p for p in [home / "Desktop" / "ramseyer.command",
                             home / ".local" / "share" / "applications" / "ramseyer.desktop"] if p.exists()), None)
    checks.append(("The installer runs from nothing: it fetches uv and Python 3.11, installs ramseyer and makes the "
                   "app icon", inst.returncode == 0 and uv_fetched and ver.startswith("Python 3.11") and icon is not None,
                   f"exit {inst.returncode} in {took:.0f} s; uv fetched {uv_fetched}; {ver}; icon {icon}; "
                   f"Code {'downloaded and indexed' if args.full else 'index reused (--full downloads it)'}; "
                   f"last line: {(inst.stdout.strip().splitlines() or [''])[-1][:120]}"))
    again = sh(["bash", "scripts/install.sh", "--no-sync"], env, repo, timeout=900)
    checks.append(("Running the installer again is safe: each step already done is skipped",
                   again.returncode == 0 and ".env already exists" in again.stdout, f"exit {again.returncode}"))
    if inst.returncode != 0:
        return report(checks, base, args, inst.stdout[-2000:] + inst.stderr[-2000:])
    rs = str(repo / ".venv" / "bin" / "ramseyer")

    # 2. The quickstart command.
    t0 = time.time()
    q = sh([rs, "analyze", "examples/sample-draft.xml", "--out", "report"], env, repo, timeout=900)
    got = sorted(p.name for p in (repo / "report").iterdir()) if (repo / "report").exists() else []
    missing = [f for f in REPORT_FILES if f not in got]
    checks.append(("The quickstart (`ramseyer analyze examples/sample-draft.xml --out report`) writes every file of "
                   "the report folder", q.returncode == 0 and not missing,
                   f"exit {q.returncode} in {time.time() - t0:.0f} s; missing {missing or 'none'}; "
                   f"{(q.stdout.strip().splitlines() or [''])[-1][:160]}"))
    summ = (repo / "report" / "summary.html").read_text() if "summary.html" in got else ""
    runj = json.loads((repo / "report" / "run.json").read_text()) if "run.json" in got else {}
    rlog = (repo / "report" / "run.log").read_text() if "run.log" in got else ""
    checks.append(("Every output records the tool version, release point and input hash",
                   bool(runj) and all(runj.get("input_hash", "x")[:16] in t for t in (summ, rlog)) and
                   all(runj.get("release_point", "x") in t for t in (summ, rlog)) and "ramseyer " in rlog,
                   f"release point {runj.get('release_point')}, buckets {runj.get('buckets')}, "
                   f"version {runj.get('version')}"))

    # 3. The review loop from the command line.
    w = sh([rs, "analyze", "examples/sample-with-review.xml", "--out", "r1"], env, repo, timeout=900)
    rows = json.loads((repo / "r1" / "instructions.json").read_text()) if w.returncode == 0 else []
    review = [r for r in rows if r.get("bucket") == "review"]
    ok_loop, detail = False, "no item needs review"
    if review:
        r = review[0]
        (repo / "decisions.json").write_text(json.dumps({"decisions": {r["id"]: {
            "decision": "reject", "source_sha": r["source_sha"], "note": "gate"}}}))
        sh([rs, "analyze", "examples/sample-with-review.xml", "--out", "r2", "--decisions", "decisions.json"], env,
           repo, timeout=900)
        rej = {x["id"]: x for x in json.loads((repo / "r2" / "instructions.json").read_text())}.get(r["id"], {})
        (repo / "decisions.json").write_text(json.dumps({"decisions": {r["id"]: {
            "decision": "accept", "source_sha": r["source_sha"]}}}))
        sh([rs, "analyze", "examples/sample-with-review.xml", "--out", "r3", "--decisions", "decisions.json"], env,
           repo, timeout=900)
        acc = {x["id"]: x for x in json.loads((repo / "r3" / "instructions.json").read_text())}.get(r["id"], {})
        ok_loop = rej.get("status") == "REJECTED" and rej.get("bucket") == "broken" and acc.get("bucket") == "clean"
        detail = (f"{r['id']} {r['status']}: rejected -> {rej.get('status')}/{rej.get('bucket')}, accepted -> "
                  f"{acc.get('status')}/{acc.get('bucket')}")
    checks.append(("Review loop: `--decisions decisions.json` applies a reject (left out of the print, listed) and an "
                   "accept (counted clean)", ok_loop, detail))

    # 4. The app, from the clean install.
    app = subprocess.Popen([rs, "app", "--port", "0", "--no-browser"], cwd=repo, env=env, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, text=True)
    url, lines = None, []

    def read():
        for line in app.stdout:
            lines.append(line)
    threading.Thread(target=read, daemon=True).start()
    for _ in range(600):
        url = next((x.split("running at ")[1].split()[0] for x in lines if "running at " in x), None)
        if url or app.poll() is not None:
            break
        time.sleep(0.5)
    app_ok, app_detail, dec_ok, dec_detail, st_detail, st_ok = False, "app did not start: " + "".join(lines)[-300:], \
        False, "", "", False
    if url:
        try:
            page = urllib.request.urlopen(url, timeout=30).read().decode()
            token = page.split('const TOKEN = "')[1].split('"')[0]
            origin = url.rstrip("/")

            def post(path, body, kind="application/octet-stream"):
                req = urllib.request.Request(origin + path, data=body, method="POST",
                                             headers={"X-Token": token, "Origin": origin, "Content-Type": kind})
                return json.loads(urllib.request.urlopen(req, timeout=900).read())
            d = post("/analyze?name=sample-draft.xml", (repo / "examples" / "sample-draft.xml").read_bytes())
            folder = Path(d["folder"])
            served = sorted(p.name for p in folder.iterdir())
            missing = [f for f in REPORT_FILES if f not in served]
            same = sorted(json.loads((folder / "run.json").read_text())["counts"].items()) == \
                sorted(runj.get("counts", {}).items())
            summary_served = b"Needs review" in urllib.request.urlopen(f"{origin}/report/{d['id']}/summary.html",
                                                                         timeout=30).read()
            app_ok = not missing and same and summary_served
            app_detail = (f"report folder {folder.relative_to(repo)}; missing {missing or 'none'}; same counts as "
                          f"the command line: {same}; summary served: {summary_served}")
            d = post("/analyze?name=sample-with-review.xml",
                     (repo / "examples" / "sample-with-review.xml").read_bytes())
            item = next((x for x in d["instructions"] if x.get("bucket") == "review"), None)
            if item:
                d2 = post("/decide", json.dumps({"rid": d["id"], "id": item["id"], "decision": "reject",
                                                 "source_sha": item["source_sha"], "note": "gate"}).encode(),
                          "application/json")
                saved = json.loads((Path(d2["folder"]) / "decisions.json").read_text())
                after = {x["id"]: x for x in d2["instructions"]}[item["id"]]
                d3 = post("/analyze?name=sample-with-review.xml",
                          (repo / "examples" / "sample-with-review.xml").read_bytes())
                again = {x["id"]: x for x in d3["instructions"]}[item["id"]]
                dec_ok = after["status"] == "REJECTED" and item["id"] in saved["decisions"] and \
                    again["status"] == "REJECTED"
                dec_detail = (f"{item['id']}: after Reject {after['status']}; saved in decisions.json: "
                              f"{item['id'] in saved['decisions']}; analyzing the draft again keeps it: "
                              f"{again['status']}")
            req = urllib.request.Request(origin + "/status", headers={"X-Token": token})
            st = json.loads(urllib.request.urlopen(req, timeout=60).read())
            st_ok = bool(st.get("release_point")) and (st.get("newer") is not None) and \
                (st.get("current") is not None or bool(st.get("error")))
            st_detail = (f"this copy uses {st.get('release_point')} ({st.get('source')}); OLRC's newest "
                         f"{st.get('current')} ({st.get('current_date')}); reminder shown: {st.get('newer')}"
                         + (f"; {st['error']}" if st.get("error") else ""))
        except Exception as e:                       # report, don't crash the gate
            app_detail += f"; error {type(e).__name__}: {e}"
        finally:
            app.terminate()
    else:
        app.terminate()
    checks.append(("The local app (what the icon starts) writes the same full report folder", app_ok, app_detail))
    checks.append(("In the app, Accept or Reject applies at once and is saved as decisions.json beside the report",
                   dec_ok, dec_detail or "no item needs review"))
    checks.append(("The app reminds when OLRC has a newer copy of the Code than this machine uses (or says it could "
                   "not check)", st_ok, st_detail))

    # 5. The MCP server's analyze_draft tool, over stdio from the clean install.
    mcp_py = (
        "import asyncio, json, sys\n"
        "from mcp import ClientSession, StdioServerParameters\n"
        "from mcp.client.stdio import stdio_client\n"
        "async def go():\n"
        f"    p = StdioServerParameters(command={rs!r}, args=['serve-mcp'], cwd={str(repo)!r})\n"
        "    async with stdio_client(p) as (r, w):\n"
        "        async with ClientSession(r, w) as s:\n"
        "            await s.initialize()\n"
        "            names = [t.name for t in (await s.list_tools()).tools]\n"
        f"            res = await s.call_tool('analyze_draft', {{'path': {str(repo / 'examples' / 'sample-draft.xml')!r},"
        f" 'out': {str(repo / 'mcp-report')!r}}})\n"
        "            print(json.dumps({'names': names, 'text': res.content[0].text}))\n"
        "asyncio.run(go())\n")
    m = sh([str(py), "-c", mcp_py], env, repo, timeout=900)
    try:
        out = json.loads(m.stdout.strip().splitlines()[-1])
        res = json.loads(out["text"])
        mcp_ok = "analyze_draft" in out["names"] and res.get("buckets") == runj.get("buckets") and \
            all(f in res.get("files", []) for f in REPORT_FILES)
        mcp_detail = f"{len(out['names'])} tools; analyze_draft buckets {res.get('buckets')}; folder {res.get('report_folder')}"
    except Exception as e:
        mcp_ok, mcp_detail = False, f"{type(e).__name__}: {(m.stdout + m.stderr)[-400:]}"
    checks.append(("`ramseyer serve-mcp` offers analyze_draft, and it writes the same report", mcp_ok, mcp_detail))
    checks.append(("A non-programmer installs from INSTALL.md on a clean machine and gets a first report in the app",
                   None, "Espen, on their own machine (not run here)"))
    return report(checks, base, args)


def report(checks, base: Path, args, tail: str = "") -> int:
    done = [c for c in checks if c[1] is not None]
    passed = sum(1 for c in done if c[1])
    verdict = "PASS" if passed == len(done) else "FAIL"
    lines = ["# M12 gate: packaging and hardening", "",
             f"Clean copy: {base} ({'kept' if args.keep else 'removed after the run'}); "
             f"{'--full: the Code downloaded and indexed in the copy' if args.full else 'index reused'}.", "",
             "| Check | Result | Measured |", "| --- | --- | --- |"]
    for name, ok, detail in checks:
        lines.append(f"| {name} | {'PASS' if ok else 'FAIL' if ok is not None else 'PENDING'} | "
                     f"{detail.replace('|', '/')} |")
    lines += ["", f"{passed}/{len(done)} checks pass: {verdict}." + (" One check is Espen's (PENDING)." if
                                                                      len(done) < len(checks) else "")]
    if tail:
        lines += ["", "```", tail, "```"]
    text = "\n".join(lines) + "\n"
    out = ROOT / "var" / "m12_gate.md"
    out.parent.mkdir(exist_ok=True)
    out.write_text(text)
    print(text)
    if not args.keep:
        shutil.rmtree(base, ignore_errors=True)
    return 0 if verdict == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
