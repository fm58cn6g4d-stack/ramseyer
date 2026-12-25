"""M8: the local app's server: 127.0.0.1 only, a per-page token on analysis, reports served from their own folder."""
import json
import threading
import urllib.error
import urllib.request
from types import SimpleNamespace

import ramseyer.analyze as analyze_mod
from ramseyer.app import make_server


def test_the_app_analyzes_a_draft_and_serves_its_report(tmp_path, monkeypatch):
    fake = analyze_mod.Analysis(title="d.txt", release_point="1-1", input_hash="ab" * 32, generated="g", version="0",
                                counts={"CLEAN": 1}, committee_html="<p>print</p>", working_html="<p>work</p>",
                                docx=b"PK", instructions=[{"id": "s#0", "status": "CLEAN", "target": "t",
                                                           "source": "s", "detail": ""}])
    monkeypatch.setattr(analyze_mod, "resolver", lambda: SimpleNamespace(ix=SimpleNamespace(release_point="1-1")))
    calls = []

    def fake_analyze(name, data, changes="accept", decisions=None):
        calls.append(decisions)
        return fake
    monkeypatch.setattr(analyze_mod, "analyze", fake_analyze)
    server = make_server(0, tmp_path)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        assert server.server_address[0] == "127.0.0.1"
        page = urllib.request.urlopen(base + "/").read().decode()
        token = page.split('const TOKEN = "')[1].split('"')[0]
        try:
            urllib.request.urlopen(urllib.request.Request(base + "/analyze?name=d.txt", data=b"x", method="POST",
                                                          headers={"Origin": base}))
            raise AssertionError("posted without the page's token")
        except urllib.error.HTTPError as e:
            assert e.code == 403
        req = urllib.request.Request(base + "/analyze?name=d.txt", data=b"x", method="POST",
                                     headers={"X-Token": token, "Origin": base})
        body = json.loads(urllib.request.urlopen(req).read())
        assert body["counts"] == {"CLEAN": 1}
        assert urllib.request.urlopen(f"{base}/report/{body['id']}/comparative.html").read() == b"<p>print</p>"
        # The same draft with tracked changes rejected is a separate report, not written over (review of #29).
        req = urllib.request.Request(base + "/analyze?name=d.txt&changes=reject", data=b"x", method="POST",
                                     headers={"X-Token": token, "Origin": base})
        rejected = json.loads(urllib.request.urlopen(req).read())
        assert rejected["id"] != body["id"] and (rejected["id"][-1], body["id"][-1]) == ("r", "a")
        # A review decision applies at once: saved beside the report, and the draft re-run with it (M12).
        req = urllib.request.Request(base + "/decide", method="POST", headers={"X-Token": token, "Origin": base},
                                     data=json.dumps({"rid": body["id"], "id": "s#0", "decision": "reject",
                                                      "source_sha": "abc", "note": "not meant"}).encode())
        json.loads(urllib.request.urlopen(req).read())
        saved = json.loads((tmp_path / body["id"] / "decisions.json").read_text())
        assert saved["decisions"]["s#0"] == {"decision": "reject", "source_sha": "abc", "note": "not meant"}
        assert calls[-1] == saved["decisions"]
        # Analyzing the same draft again applies the saved decisions.
        req = urllib.request.Request(base + "/analyze?name=d.txt", data=b"x", method="POST",
                                     headers={"X-Token": token, "Origin": base})
        urllib.request.urlopen(req).read()
        assert calls[-1] == saved["decisions"]
        try:
            urllib.request.urlopen(urllib.request.Request(base + "/decide", method="POST", data=b"{}",
                                                          headers={"X-Token": "wrong", "Origin": base}))
            raise AssertionError("decided without the page's token")
        except urllib.error.HTTPError as e:
            assert e.code == 403
        try:
            urllib.request.urlopen(f"{base}/report/{body['id']}/run.json")
            raise AssertionError("served a file outside the print")
        except urllib.error.HTTPError as e:
            assert e.code == 404
    finally:
        server.shutdown()


def test_an_unsupported_draft_is_refused_with_a_reason():
    import pytest
    with pytest.raises(ValueError, match="ramseyer reads Word"):
        analyze_mod.draft_text("bill.doc", b"\xd0\xcf")             # the old binary Word format
    with pytest.raises(ValueError, match="could not read the Word file"):
        analyze_mod.draft_text("bill.docx", b"PK")                   # damaged: not a Word package


def test_a_rebound_domain_or_another_origin_is_refused(tmp_path, monkeypatch):
    # Review of #21: a page that rebinds its own domain to 127.0.0.1 (DNS rebinding) sends its own Host header; it
    # must not get the page (and its token), and a draft may be posted only from the app's own origin.
    import http.client
    monkeypatch.setattr(analyze_mod, "resolver", lambda: SimpleNamespace(ix=SimpleNamespace(release_point="1-1")))
    server = make_server(0, tmp_path)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_address[1]
    try:
        def call(method, path, headers, body=None):
            c = http.client.HTTPConnection("127.0.0.1", port)
            c.putrequest(method, path, skip_host=True)
            for k, v in headers.items():
                c.putheader(k, v)
            c.putheader("Content-Length", str(len(body or b"")))
            c.endheaders(body)
            r = c.getresponse()
            return r.status, r.read().decode(errors="replace")
        status, body = call("GET", "/", {"Host": f"attacker.example:{port}"})
        assert status == 403 and "TOKEN" not in body
        status, body = call("GET", "/", {"Host": f"localhost:{port}"})
        token = body.split('const TOKEN = "')[1].split('"')[0]
        status, _ = call("POST", "/analyze?name=d.txt", {"Host": f"127.0.0.1:{port}", "X-Token": token,
                                                         "Origin": "http://attacker.example"}, b"x")
        assert status == 403
        status, _ = call("POST", "/analyze?name=d.txt", {"Host": f"127.0.0.1:{port}", "X-Token": token}, b"x")
        assert status == 403                                    # no Origin at all
    finally:
        server.shutdown()


def test_the_app_reminds_when_a_newer_copy_of_the_code_is_out(tmp_path, monkeypatch):
    import ramseyer.update as update_mod
    monkeypatch.setattr(analyze_mod, "resolver", lambda: SimpleNamespace(ix=SimpleNamespace(release_point="1-1")))
    monkeypatch.setattr(update_mod, "check", lambda: {"pinned": "1-1", "current": "1-5", "current_date": "d",
                                                      "newer": True, "error": None})
    server = make_server(0, tmp_path)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        token = urllib.request.urlopen(base + "/").read().decode().split('const TOKEN = "')[1].split('"')[0]
        st = json.loads(urllib.request.urlopen(urllib.request.Request(base + "/status",
                                                                      headers={"X-Token": token})).read())
        assert st["newer"] and st["current"] == "1-5" and st["release_point"] == "1-1" and not st["updating"]
    finally:
        server.shutdown()


def test_release_point_labels_compare_by_law_number():
    from ramseyer.update import newer
    assert newer("119-162not155", "119-134") and newer("119-162", "119-162not155")
    assert not newer("119-134", "119-134") and not newer("119-99", "119-134") and not newer("garbled", "119-134")


def test_an_updated_release_point_is_kept_on_this_machine_only(tmp_path):
    from ramseyer import config
    root = tmp_path
    (root / "ramseyer.toml").write_text((config.ROOT / "ramseyer.toml").read_text())
    base = config.load(root, local=True)
    assert base.pin_source == "ramseyer.toml"
    config.set_local_pin("119-162not155", root)
    moved = config.load(root, local=True)
    assert (moved.release_pin, moved.pin_source, moved.repo_pin) == ("119-162not155", "var/local.toml",
                                                                     base.release_pin)
    # Gate and builder scripts never take the machine's pin: they measure where their baselines were (review of #39).
    assert config.load(root, local=False).release_pin == base.release_pin
    assert config.local_path(root).parent.name == "var"          # gitignored, never committed
    config.local_path(root).unlink()
    assert config.load(root, local=True).release_pin == base.release_pin


def test_pruning_never_drops_either_pin(tmp_path, monkeypatch):
    """The reviewer's probe on #39: ramseyer.toml at 119-134, this machine at 119-200, six later release points."""
    from ramseyer import config, update
    from ramseyer.data.indexer import Indexer
    ix = Indexer(tmp_path / "s.sqlite")
    for label in ["119-134", "119-150", "119-160", "119-170", "119-180", "119-190", "119-200"]:
        rid = ix.db.execute("INSERT INTO release_points(label, date, source_url, source_sha256, loaded_at) "
                            "VALUES (?,?,?,?,?)", (label, "d", "u", "h", "t")).lastrowid
        ix.mark_complete(rid)
    ix.db.commit()
    cfg = SimpleNamespace(repo_pin="119-134", release_pin="119-200", keep_prior=4)
    monkeypatch.setattr(config, "local_pin", lambda root=None: "119-200")
    dropped = update.prune(ix, cfg, "119-200", log=lambda s: None)
    left = [r[0] for r in ix.db.execute("SELECT label FROM release_points WHERE complete=1")]
    assert dropped == ["119-150"] and "119-134" in left and "119-200" in left


def test_the_app_compares_two_versions(tmp_path, monkeypatch):
    """M13: the Compare view posts both files; the comparison report is served from its own folder."""
    monkeypatch.setattr(analyze_mod, "resolver", lambda: SimpleNamespace(ix=SimpleNamespace(release_point="1-1")))
    server = make_server(0, tmp_path)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        page = urllib.request.urlopen(base + "/").read().decode()
        token = page.split('const TOKEN = "')[1].split('"')[0]
        a = b"SEC. 1. SHORT TITLE.\nLorem Act.\nSEC. 2. IPSUM.\nDolor.\n"
        b = b"SEC. 1. SHORT TITLE.\nLorem Ipsum Act.\nSEC. 2. IPSUM.\nDolor.\n"
        req = urllib.request.Request(f"{base}/compare?a=a.txt&b=b.txt&alen={len(a)}", data=a + b, method="POST",
                                     headers={"X-Token": token, "Origin": base})
        d = json.loads(urllib.request.urlopen(req).read())
        assert d["page"] == "compare.html" and "1 changed" in d["summary"]
        html = urllib.request.urlopen(f"{base}/report/{d['id']}/compare.html").read().decode()
        assert "<ins>Lorem Ipsum Act." in html or "<ins>Ipsum " in html
        bad = urllib.request.Request(f"{base}/compare?a=a.txt&b=b.txt&alen=999", data=a + b, method="POST",
                                     headers={"X-Token": token, "Origin": base})
        try:
            urllib.request.urlopen(bad)
            raise AssertionError("a bad length was accepted")
        except urllib.error.HTTPError as e:
            assert e.code == 400
    finally:
        server.shutdown()
