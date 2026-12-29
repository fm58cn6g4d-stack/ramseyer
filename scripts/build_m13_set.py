"""M13 answer-key sets (docs/07, "Fourth round").

Development: House bills the Senate amended (`eas`) that were enrolled (`enr`) with no House amendment to the Senate
amendment (`eah`) published, and whose congress.gov action record shows the House agreeing to the Senate amendment
(no conference, no further amendment), 110th to 119th Congresses (the third round's sealed 110th to 112th joined
development in the fourth). Lists them from GovInfo, downloads the House-passed (`eh`), `eas` and `enr` XML (and the
`eh` PDF, for page-and-line amendments) under var/m13/, and writes tests/oracle/m13_set.json.

With --sealed, the fourth round's sealed set, the mirror case: Senate bills the House amended (`eah`), enrolled with
no Senate amendment to the House amendment (`eas`) published, where the record shows the Senate agreeing to the House
amendment, 110th to 119th: Senate-passed (`es`) + `eah` = `enr`, into tests/oracle/m13_sealed.json. Build it only
once the round's fixes are committed, and measure it once with `m13_gate.py --sealed`, without reading its cases
first. (The 108th and 109th have no bill XML on GovInfo: records/verify-first.md.)

When the amendment replaces "the matter proposed to be inserted" by a committee amendment, the bill as reported in
the amending chamber (`rs`, or `rh` for a Senate bill) is downloaded too: it shows what that matter was.

Needs API_DATA_GOV_KEY (in .env or the environment)."""
from __future__ import annotations

import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

from lxml import etree

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
VAR = ROOT / "var" / "m13"
ALL = ("110", "111", "112", "113", "114", "115", "116", "117", "118", "119")
# Each set: the kinds of bill, the version passed by the first chamber, the other chamber's amendment, the version
# that would show the first chamber amending that amendment back (excluded), and the amending chamber's reported bill.
MODES = {
    "dev": {"kinds": "hr|hjres", "passed": "eh", "amendment": "eas", "back": "eah", "reported": "rs",
            "out": "m13_set.json"},
    "sealed": {"kinds": "s|sjres", "passed": "es", "amendment": "eah", "back": "eas", "reported": "rh",
               "out": "m13_sealed.json"},
}
CONGRESSES = {c: "dev" for c in ALL}
KINDS = MODES["dev"]["kinds"]


def key() -> str:
    k = os.environ.get("API_DATA_GOV_KEY")
    env = ROOT / ".env"
    if not k and env.exists():
        m = re.search(r"^API_DATA_GOV_KEY=(.+)$", env.read_text(), re.M)
        k = m and m.group(1).strip()
    if not k:
        sys.exit("API_DATA_GOV_KEY is not set (see .env.example)")
    return k


def versions(ver: str, k: str) -> set[str]:
    out, mark = set(), "*"
    while mark:
        u = (f"https://api.govinfo.gov/collections/BILLS/{SINCE}?offsetMark={urllib.parse.quote(mark)}"
             f"&pageSize=1000&billVersion={ver}&api_key={k}")
        d = json.load(urllib.request.urlopen(u, timeout=120))
        for p in d["packages"]:
            m = re.match(rf"BILLS-(\d+)({KINDS})(\d+)" + ver + "$", p["packageId"])
            if m and m.group(1) in CONGRESSES:
                out.add(m.group(1) + m.group(2) + m.group(3))
        nxt = d.get("nextPage")
        m = re.search(r"offsetMark=([^&]+)", nxt) if nxt else None
        mark = urllib.parse.unquote(m.group(1)) if m else None
        time.sleep(1)
    return out


def fetch(bill: str, ver: str, ext: str = "xml") -> Path:
    p = VAR / ext / f"{bill}{ver}.{ext}"
    if not p.exists():
        p.parent.mkdir(parents=True, exist_ok=True)
        u = f"https://www.govinfo.gov/content/pkg/BILLS-{bill}{ver}/{ext}/BILLS-{bill}{ver}.{ext}"
        for attempt in range(4):
            try:
                data = urllib.request.urlopen(u, timeout=120).read()
                break
            except Exception:
                if attempt == 3:
                    raise
                time.sleep(5 * (attempt + 1))
        if data.lstrip()[:15].lower().startswith((b"<!doctype html", b"<html")):
            # GovInfo answers a missing file with its "Page Not Found" page, not an error code (some 110th-111th
            # Senate amendments have no XML). Never kept as if it were the bill.
            raise FileNotFoundError(f"GovInfo has no {ext.upper()} for {bill}{ver}")
        p.write_bytes(data)
        time.sleep(0.3)
    return p


def actions(bill: str, k: str) -> list[str]:
    """The bill's action texts, newest first: every page followed, then sorted by date and time (review of #42)."""
    m = re.match(r"(\d+)([a-z]+)(\d+)", bill)
    u = f"https://api.congress.gov/v3/bill/{m.group(1)}/{m.group(2)}/{m.group(3)}/actions?limit=250&api_key={k}"
    acts = []
    while u:
        req = urllib.request.Request(u, headers={"User-Agent": "ramseyer"})
        for attempt in range(5):                       # congress.gov answers 520 now and then
            try:
                d = json.load(urllib.request.urlopen(req, timeout=120))
                break
            except Exception:
                if attempt == 4:
                    raise
                time.sleep(10 * (attempt + 1))
        acts += d["actions"]
        nxt = (d.get("pagination") or {}).get("next")
        u = (nxt + ("&" if "?" in nxt else "?") + f"api_key={k}") if nxt and "api_key=" not in nxt else nxt
        time.sleep(0.5)
    acts.sort(key=lambda a: (a.get("actionDate") or "", a.get("actionTime") or ""), reverse=True)
    return [a["text"] for a in acts]


def concurrence(texts: list[str]) -> str | None:
    """The House action agreeing to the Senate amendment as it stands, from congress.gov's action record, or None
    (the House amended it further, or went to conference, or the last word on the Senate amendment is a disagreement
    or the Senate receding from it). The record lists the newest action first, and the latest decision counts:
    H.R. 240 (114th) first disagreed and later receded and concurred; H.R. 5021 (113th) disagreed, and the Senate
    receded, so the House text was enrolled ("disagree" holds "agree": found in the third round). `texts` come
    from `actions`, sorted newest first."""
    if any("conference report" in t.lower() or "with an amendment" in t.lower() and "Senate amendment" in t
           for t in texts):
        return None
    for t in texts:                                 # newest first
        if "Senate receded from its amendment" in t or re.search(r"\bdisagree to the Senate amendment", t):
            return None
        if "Agreed to" in t and (re.search(r"\bagree to the Senate amendment", t)
                                 or re.search(r"\brecede and concur in the Senate\b", t)) and not re.search(
                r"Senate amendment (to|with) (the House|an) amendment", t):
            return t
    return None

def senate_concurrence(texts: list[str]) -> str | None:
    """The mirror of `concurrence`: the Senate action agreeing to the House amendment as it stands, or None. The
    record words it "Senate agreed to House amendment(s)" (with "and title amendment" at times) or "Senate concurred
    in the House amendment"; "concurred ... with an amendment", "disagreed to House amendments" and a conference are
    excluded (checked on 109th-Congress Senate bills, outside every set: records/verify-first.md)."""
    if any("conference report" in t.lower() for t in texts):
        return None
    for t in texts:                                 # newest first
        if re.search(r"\bSenate disagreed to (?:the )?House amendment", t) or "House receded from its amendment" in t:
            return None
        m = re.search(r"\bSenate (?:agreed to|concurred (?:in|to)) (?:the )?House amendments?\b(?P<rest>.{0,80})", t)
        if m and not re.match(r"\s*(?:to the Senate amendment|with an amendment)", m.group("rest")) \
                and "with an amendment" not in m.group("rest"):
            return t
    return None


SINCE = "2007-01-01T00:00:00Z"


def main() -> None:
    global CONGRESSES, KINDS
    sealed = "--sealed" in sys.argv[1:]
    mode = MODES["sealed" if sealed else "dev"]
    CONGRESSES, KINDS = {c: "sealed" if sealed else "dev" for c in ALL}, mode["kinds"]
    passed, amend, back, reported = mode["passed"], mode["amendment"], mode["back"], mode["reported"]
    agreed = senate_concurrence if sealed else concurrence
    k = key()
    am, enr, bk = versions(amend, k), versions("enr", k), versions(back, k)
    bills = sorted(am & enr - bk)
    rows, missing, not_concurred = [], [], []
    for b in bills:
        texts = actions(b, k)
        how = agreed(texts)
        # A concurrent resolution correcting the enrollment changes the enrolled text after both chambers passed it.
        corrections = [t[:200] for t in texts if "enroll" in t.lower() and ("correct" in t.lower()
                                                                             or "con. res" in t.lower())]
        if not how:
            not_concurred.append(b)
            continue
        try:
            for v in (passed, amend, "enr"):
                p = fetch(b, v)
                try:
                    etree.parse(str(p))
                except etree.XMLSyntaxError:            # an error page saved in place of the XML: fetch again
                    p.unlink()
                    p = fetch(b, v)
                    etree.parse(str(p))
            from ramseyer.billcompare.amend import needs_print, steps
            am_root = etree.parse(str(VAR / "xml" / f"{b}{amend}.xml")).getroot()
            if needs_print(am_root):
                fetch(b, passed, "pdf")            # page and line numbers are only in the print
            if any(re.search(r"In lieu of (?:the )?matter proposed to be inserted", s.form) for s in steps(am_root)):
                try:
                    ok = etree.parse(str(fetch(b, reported))).getroot().tag == "bill"
                except Exception:
                    ok = False
                if not ok:                         # not published, or an error page: the step stays NOT_READ
                    (VAR / "xml" / f"{b}{reported}.xml").unlink(missing_ok=True)
        except Exception as e:
            missing.append({"bill": b, "reason": f"{type(e).__name__}: {e}"})
            continue
        resolutions = []
        for t in corrections:                       # the correction resolutions named, downloaded for the gate
            for ch, n in re.findall(r"\b(H|S)\. ?Con\. ?Res\. ?(\d+)", t):
                cr = f"{b[:3]}{ch.lower()}conres{n}"
                dst = VAR / "conres" / f"{cr}.xml"
                if not dst.exists():
                    try:
                        src = fetch(cr, "enr")
                        if etree.parse(str(src)).getroot().tag == "resolution":
                            dst.parent.mkdir(parents=True, exist_ok=True)
                            src.replace(dst)
                        else:
                            src.unlink()
                    except Exception:
                        (VAR / "xml" / f"{cr}enr.xml").unlink(missing_ok=True)
                if dst.exists() and cr not in resolutions:
                    resolutions.append(cr)
        rows.append({"bill": b, "congress": int(b[:3]), "split": CONGRESSES[b[:3]], "concurred": how[:200],
                     "versions": {"passed": passed, "amendment": amend, "reported": reported},
                     "enrollment_corrections": corrections, "correction_resolutions": resolutions})
    out = {"source": f"GovInfo BILLS collection: {amend} and enr published, no {back}",
           "built": time.strftime("%Y-%m-%d"),
           "counts": {s: sum(r["split"] == s for r in rows) for s in sorted(set(CONGRESSES.values()))},
           "excluded_amended_back": len(am & enr & bk),
           "excluded_no_concurrence_action": not_concurred, "not_downloaded": missing, "bills": rows}
    (ROOT / "tests" / "oracle" / mode["out"]).write_text(json.dumps(out, indent=1) + "\n")
    print(out["counts"], "amended back (excluded):", out["excluded_amended_back"], "no concurrence action:",
          len(not_concurred), "not downloaded:", len(missing))


if __name__ == "__main__":
    main()
