"""M13 answer-key set: House bills the Senate amended (`eas`) that were enrolled (`enr`) with no House amendment to
the Senate amendment (`eah`) published, and whose congress.gov action record shows the House agreeing to the Senate
amendment (no conference, no further amendment). Lists them from GovInfo, downloads the House-passed
(`eh`), `eas` and `enr` XML (and the `eh` PDF, for page-and-line amendments) under var/m13/, and writes the manifest
tests/oracle/m13_set.json: development = 115th to 119th Congresses (the first round's held-out Congresses, 115th,
116th and 119th, were looked at and joined development in the second round).

With --sealed, builds the second round's sealed set instead, the 113th and 114th Congresses, into
tests/oracle/m13_sealed.json. Build it only once the round's fixes are finished, and measure it once with
`m13_gate.py --sealed`, without reading its cases first.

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
DEV = {"115": "dev", "116": "dev", "117": "dev", "118": "dev", "119": "dev"}
SEALED = {"113": "sealed", "114": "sealed"}
CONGRESSES = DEV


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
            m = re.match(r"BILLS-(\d+)(hr|hjres)(\d+)" + ver + "$", p["packageId"])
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
                p.write_bytes(urllib.request.urlopen(u, timeout=120).read())
                break
            except Exception:
                if attempt == 3:
                    raise
                time.sleep(5 * (attempt + 1))
        time.sleep(0.3)
    return p


def actions(bill: str, k: str) -> list[str]:
    m = re.match(r"(\d+)([a-z]+)(\d+)", bill)
    u = f"https://api.congress.gov/v3/bill/{m.group(1)}/{m.group(2)}/{m.group(3)}/actions?limit=250&api_key={k}"
    req = urllib.request.Request(u, headers={"User-Agent": "ramseyer"})
    for attempt in range(5):                           # congress.gov answers 520 now and then
        try:
            acts = json.load(urllib.request.urlopen(req, timeout=120))["actions"]
            break
        except Exception:
            if attempt == 4:
                raise
            time.sleep(10 * (attempt + 1))
    time.sleep(0.5)
    return [a["text"] for a in acts]


def concurrence(texts: list[str]) -> str | None:
    """The House action agreeing to the Senate amendment as it stands, from congress.gov's action record, or None
    (the House amended it further, disagreed, or went to conference)."""
    if any("conference report" in t.lower() or "with an amendment" in t.lower() and "Senate amendment" in t
           for t in texts):
        return None
    hits = [t for t in texts if re.search(r"agree to the Senate amendment", t) and "Agreed to" in t
            and not re.search(r"Senate amendment (to|with) (the House|an) amendment", t)]
    return hits[0] if hits else None


SINCE = "2015-01-01T00:00:00Z"


def main() -> None:
    global CONGRESSES, SINCE
    sealed = "--sealed" in sys.argv[1:]
    if sealed:
        CONGRESSES, SINCE = SEALED, "2013-01-01T00:00:00Z"
    k = key()
    eas, enr, eah = versions("eas", k), versions("enr", k), versions("eah", k)
    bills = sorted(eas & enr - eah)
    rows, missing, not_concurred = [], [], []
    for b in bills:
        texts = actions(b, k)
        how = concurrence(texts)
        # A concurrent resolution correcting the enrollment changes the enrolled text after both chambers passed it.
        corrections = [t[:200] for t in texts if "enroll" in t.lower() and ("correct" in t.lower()
                                                                             or "con. res" in t.lower())]
        if not how:
            not_concurred.append(b)
            continue
        try:
            for v in ("eh", "eas", "enr"):
                p = fetch(b, v)
                try:
                    etree.parse(str(p))
                except etree.XMLSyntaxError:            # an error page saved in place of the XML: fetch again
                    p.unlink()
                    p = fetch(b, v)
                    etree.parse(str(p))
            from ramseyer.billcompare.amend import needs_print
            if needs_print(etree.parse(str(VAR / "xml" / f"{b}eas.xml")).getroot()):
                fetch(b, "eh", "pdf")              # page and line numbers are only in the print
        except Exception as e:
            missing.append({"bill": b, "reason": f"{type(e).__name__}: {e}"})
            continue
        rows.append({"bill": b, "congress": int(b[:3]), "split": CONGRESSES[b[:3]], "concurred": how[:200],
                     "enrollment_corrections": corrections})
    out = {"source": "GovInfo BILLS collection: eas and enr published, no eah", "built": time.strftime("%Y-%m-%d"),
           "counts": {s: sum(r["split"] == s for r in rows) for s in sorted(set(CONGRESSES.values()))},
           "excluded_amended_back": len(eas & enr & eah),
           "excluded_no_concurrence_action": not_concurred, "not_downloaded": missing, "bills": rows}
    (ROOT / "tests" / "oracle" / ("m13_sealed.json" if sealed else "m13_set.json")).write_text(json.dumps(out, indent=1) + "\n")
    print(out["counts"], "amended back (excluded):", out["excluded_amended_back"], "no concurrence action:",
          len(not_concurred), "not downloaded:", len(missing))


if __name__ == "__main__":
    main()
