"""M12: keep the copy of the Code current. `sync_release` indexes a release point (what `ramseyer sync` runs);
`check` says whether OLRC has published a newer one than this machine uses, for the app's reminder."""
from __future__ import annotations

import json
import re
import time
from urllib.parse import urljoin

from ramseyer import config
from ramseyer.data import olrc
from ramseyer.data.http import Fetcher
from ramseyer.data.indexer import Indexer

CHECK_EVERY = 24 * 3600          # seconds between checks against OLRC


class SyncError(Exception):
    pass


def label_key(label: str) -> tuple[int, int] | None:
    """(Congress, last public law) of an OLRC release point label: "119-162not155" -> (119, 162)."""
    m = re.match(r"(\d+)-(\d+)", label or "")
    return (int(m.group(1)), int(m.group(2))) if m else None


def newer(current: str, pinned: str) -> bool:
    a, b = label_key(current), label_key(pinned)
    return bool(a and b and a > b) or (a == b and current != pinned and "not" in pinned)


def sync_release(release: str | None = None, force: bool = False, update_pin: bool = False, log=print) -> str:
    """Fetch and index a release point: the pin by default, "current" for OLRC's newest. With `update_pin`, this
    machine then uses it (var/local.toml). Returns the label indexed."""
    cfg = config.load()
    f = Fetcher(cfg)
    page_url = urljoin(cfg.olrc_base, "download.html")
    rp = olrc.parse_release_point(f.get(page_url, refresh=True).text(), page_url)
    want = rp.label if release == "current" else (release or cfg.release_pin)
    if rp.label != want:
        prior_url = urljoin(cfg.olrc_base, "priorreleasepoints.html")
        page = olrc.prior_page(f.get(prior_url, refresh=True).text(), prior_url, want)
        if page is None:
            raise SyncError(f"release point {want} is neither current ({rp.label}) nor listed among OLRC's prior "
                            "release points")
        rp = olrc.parse_release_point(f.get(page).text(), page)
        if rp.label != want:
            raise SyncError(f"OLRC's page for {want} describes {rp.label}; nothing indexed")
        log(f"note: OLRC is now past {want}; indexing it from the prior release points")
    if rp.label != cfg.release_pin and not update_pin:
        log(f"note: this machine uses {cfg.release_pin} ({cfg.pin_source}); indexing {rp.label}. "
            "Run with --update-pin to use it.")
    ix = Indexer(cfg.index_path)
    done = ix.db.execute("SELECT id FROM release_points WHERE label=? AND complete=1", (rp.label,)).fetchone()
    if done and not force:
        log(f"release point {rp.label} is already indexed")
    else:
        log(f"release point {rp.label} ({rp.date}); downloading {rp.xml_all}")
        zip_resp = f.get(rp.xml_all)
        if zip_resp.status != 200:
            raise SyncError(f"download failed: HTTP {zip_resp.status}")
        row = ix.db.execute("SELECT id FROM release_points WHERE label=?", (rp.label,)).fetchone()
        if row:                                   # forced, or a load that stopped part way
            ix.drop_release_point(row[0])
        rp_id = ix.load_release_point(zip_resp.path, rp.label, rp.date, rp.xml_all, rp.currency, log=log)
        xhtml_url = rp.xml_all.replace("/xml_uscAll@", "/htm_uscAll@")
        x_resp = f.get(xhtml_url)
        if x_resp.status != 200:
            raise SyncError(f"XHTML edition download failed: HTTP {x_resp.status}")
        counts = ix.cross_check_xhtml(rp_id, x_resp.path)
        log("XHTML cross-check: " + ", ".join(f"{k} {v:,}" for k, v in counts.items()))
        ix.mark_complete(rp_id)
    if update_pin:
        config.set_local_pin(rp.label)
        log(f"this machine now uses {rp.label} (var/local.toml)")
    prune(ix, cfg, rp.label, log)
    log(f"indexed {rp.label} into {cfg.index_path}")
    return rp.label


def prune(ix, cfg, just_indexed: str, log=print) -> list[str]:
    """Drop complete release points beyond cfg.keep_prior, newest kept first. Never dropped: ramseyer.toml's pin (the
    gates and baselines), this machine's own pin, and the one just indexed (review of #39). Returns those dropped."""
    keep = {cfg.repo_pin or cfg.release_pin, cfg.release_pin, config.local_pin() or just_indexed, just_indexed}
    prior = ix.db.execute("SELECT id, label FROM release_points WHERE complete=1 ORDER BY id DESC").fetchall()
    kept, dropped = 0, []
    for old_id, label in prior:
        if label in keep:
            continue
        kept += 1
        if kept > cfg.keep_prior:
            log(f"dropping release point {label} (keep_prior={cfg.keep_prior})")
            ix.drop_release_point(old_id)
            dropped.append(label)
    return dropped


def check(refresh: bool = False) -> dict:
    """{"pinned", "source", "current", "current_date", "newer", "checked", "error"}: whether OLRC has a newer release
    point than this machine uses. Asked of OLRC at most once a day (var/cache/release_check.json); an offline
    machine gets an error, never a guess."""
    cfg = config.load()
    path = cfg.var / "cache" / "release_check.json"
    out = {"pinned": cfg.release_pin, "source": cfg.pin_source}
    cached = json.loads(path.read_text()) if path.exists() else None
    if cached and not refresh and time.time() - cached.get("at", 0) < CHECK_EVERY:
        cur = {k: cached.get(k) for k in ("current", "current_date", "error", "checked")}
    else:
        try:
            page_url = urljoin(cfg.olrc_base, "download.html")
            rp = olrc.parse_release_point(Fetcher(cfg).get(page_url, refresh=True).text(), page_url)
            cur = {"current": rp.label, "current_date": rp.date, "error": None}
        except Exception as e:                   # offline, OLRC down, page changed
            cur = {"current": None, "current_date": None, "error": f"could not reach OLRC: {type(e).__name__}"}
        cur["checked"] = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime())
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({**cur, "at": time.time()}))
    out.update(cur)
    out["newer"] = bool(cur.get("current")) and newer(cur["current"], cfg.release_pin)
    return out
