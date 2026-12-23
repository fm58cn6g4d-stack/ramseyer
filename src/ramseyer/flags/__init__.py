"""M10: flags and the authorization ledger (docs/09-flags.md).

Deterministic detectors surface what staff track by hand; every finding quotes the text that triggered it, and
judgment stays with the reader. The patterns, cites and referral table live in rules.yaml, not here.

**Ledger.** Every new, changed or removed authorization of appropriations is one row: amount, fiscal years, program,
target, bill location and the exact sentence. Rows come from:
- the dry-run, comparing each changed section's authorization sentences before and after the bill (Code sections, and
  Act text on HOLC's compilations): a sentence only after is "new or changed", one only before is "removed or
  replaced";
- quoted text of instructions placed nowhere, read straight from the bill ("new, not placed");
- the bill's own freestanding provisions ("new").
An amount whose fiscal years or kind cannot be read completely is an UNRESOLVED row with the sentence: never
estimated.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

import yaml

RULES = Path(__file__).with_name("rules.yaml")
# The authorizing forms only: "There is (are) authorized to be appropriated ...", or an amount as the subject
# ("$5,000,000 is authorized to be appropriated", "such sums as may be necessary are authorized ..."). A sentence that
# only mentions authorized amounts ("amounts authorized to be appropriated for fiscal year 2026", "No additional funds
# are authorized to be appropriated") is not one.
AUTH = re.compile(r"\bthere\s+(?:is|are)\s+(?:hereby\s+)?authorized\s+to\s+be\s+appropriated\b|"
                  r"(?:\$\s?\d[\d,]*(?:\.\d+)?(?:\s+(?:thousand|million|billion))?|such\s+sums\s+as\s+(?:may\s+be|are)\s+"
                  r"necessary)(?:\s+[\w,()]+){0,12}?\s+(?:is|are)\s+(?:hereby\s+)?authorized\s+to\s+be\s+appropriated\b", re.I)
NO_YEAR = re.compile(r"without\s+fiscal\s+year\s+limitation", re.I)
# A clause ends at a sentence's period, or at a semicolon that closes its unit: one followed by the next unit's
# enumerator ("; and (b) ...") or by the end of the text. Inside a list the authorization itself opens ("... this
# section— (1) $X for fiscal year 2009; (2) ..."), a semicolon before the next item does not end it.
END = re.compile(r"\.(?=[”’\"]|\s+[A-Z(“\"‘]|\s*$)|;\s*(?:and|or)?\s*(?=[“\"‘]?\([A-Za-z0-9]{1,6}\)|$)")
ENUM = re.compile(r"[“\"‘]?\([A-Za-z0-9]{1,6}\)")
LIST_OPEN = re.compile(r"[—:]\s*[“\"‘]?\([A-Za-z0-9]{1,6}\)")
UNIT_START = re.compile(r";\s*(?:and|or)?\s*(?=[“\"‘]?\([A-Za-z0-9]{1,6}\))")
SUB = re.compile(r"\bof\s+the\s+(?:amounts|funds|sums)\s+(?:authorized|made\s+available)", re.I)
MONEY = re.compile(r"\$\s?(\d[\d,]*(?:\.\d+)?)(?:\s+(thousand|million|billion))?")
SUCH = re.compile(r"such\s+sums\s+as\s+(?:may\s+be|are)\s+necessary", re.I)
FY = r"(\d{4})"
WORDS = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen "
                                    "fourteen fifteen sixteen seventeen eighteen nineteen twenty".split())}
N = r"(\d{1,2}|" + "|".join(WORDS) + r")"
AFTER = [  # (kind, pattern matched right after an amount or "such sums"); the open-ended form first
    ("ongoing", re.compile(rf"^\s*for\s+fiscal\s+year\s+{FY},?\s+and\s+(?:for\s+)?(?:each|every)\s+(?:(?:succeeding|"
                           r"subsequent|following)\s+fiscal\s+year|fiscal\s+year\s+thereafter)", re.I)),
    # "for fiscal year 2026 and each of the 4 succeeding fiscal years": five years, 2026 through 2030.
    ("n_more", re.compile(rf"^\s*for\s+fiscal\s+year\s+{FY},?\s+and\s+(?:for\s+)?each\s+of\s+the\s+{N}\s+"
                          r"(?:succeeding|subsequent|following)\s+fiscal\s+years", re.I)),
    ("each_year", re.compile(rf"^\s*for\s+each\s+of\s+(?:the\s+)?fiscal\s+years\s+{FY}\s+through\s+{FY}", re.I)),
    ("period", re.compile(rf"^\s*for\s+the\s+period\s+of\s+fiscal\s+years\s+{FY}\s+through\s+{FY}", re.I)),
    # One year only when nothing extends it: "for fiscal year 2026 and ...", "... through ..." are other forms, and an
    # unread one is UNRESOLVED, not a single year.
    ("single_year", re.compile(rf"^\s*for\s+fiscal\s+year\s+{FY}\b(?!\s*,?\s*(?:and|or)\s+(?![$“\"‘(]|such\s+sums)|"
                               r"\s*,?\s*(?:through|to)\s+(?:fiscal\s+years?\s+)?\d|\s*[-–]\s*\d)", re.I)),
]
BEFORE = re.compile(rf"for\s+fiscal\s+year\s+{FY},?\s*$", re.I)
PROGRAM = re.compile(r"\bto\s+carry\s+out\s+(.+?)(?=,|—|\s+\$|\s+such\s+sums|\s+for\s+(?:each|fiscal|the\s+period)|;|"
                     r"\.\s|\.$|$)", re.I)
# A list of amounts each "for carrying out" its own section, with one shared fiscal-year range closing the sentence:
# "— (1) $30,000,000 for carrying out section 26101; and (2) $30,000,000 for carrying out section 26102, for each of
# the fiscal years 2006 through 2013."
ITEM = re.compile(r"^\s*(?:for\s+carrying\s+out|to\s+carry\s+out|for)\s+([^;,$]+?)\s*(?:[;,]|$)", re.I)
SHARED = re.compile(rf"for\s+each\s+of\s+(?:the\s+)?fiscal\s+years\s+{FY}\s+through\s+{FY}\s*\.?\s*$", re.I)
SCALE = {None: 1, "thousand": 10 ** 3, "million": 10 ** 6, "billion": 10 ** 9}


@dataclass
class LedgerRow:
    change: str                     # new | new or changed | removed or replaced | new, not placed
    status: str                     # parsed | UNRESOLVED
    amount: int | None              # dollars, per year for each_year, total for period
    kind: str                       # each_year | period | single_year | ongoing | no_year | such_sums | indefinite |
                                    # unresolved
    fy_start: int | None
    fy_end: int | None
    total: int | None               # over the fiscal years; None for such sums or unresolved
    program: str
    target: str                     # where the sentence is (Code cite, Act section, or the bill)
    source: str                     # Code | Act (HOLC compilation) | bill text
    bill_loc: str
    sentence: str
    reason: str = ""                # why UNRESOLVED
    # Whether the authorization's years still run, against the fiscal year the analysis ran in (`as_of`):
    # "expired" (its last fiscal year is before the current one), "in effect", or "unknown" (years not read).
    in_effect: str = ""
    as_of: int | None = None        # the current fiscal year used for in_effect

    def as_dict(self) -> dict:
        return asdict(self)


@dataclass
class Flag:
    id: str
    severity: str                   # info | review
    rule_id: str
    flag: str
    label: str
    evidence: str                   # the text that triggered it, quoted
    bill_loc: str
    target: str = ""

    def as_dict(self) -> dict:
        return asdict(self)


@dataclass
class Findings:
    ledger: list[LedgerRow] = field(default_factory=list)
    flags: list[Flag] = field(default_factory=list)
    cross_cutting: list[dict] = field(default_factory=list)   # present or absent, with the quote when present
    referral: list[dict] = field(default_factory=list)        # ranked guesses, heuristic
    rules_version: int = 0
    unverified: list[str] = field(default_factory=list)       # rule cites still marked verify first

    def as_dict(self) -> dict:
        return {"rules_version": self.rules_version, "unverified_cites": self.unverified,
                "ledger": [r.as_dict() for r in self.ledger], "flags": [f.as_dict() for f in self.flags],
                "cross_cutting": self.cross_cutting, "referral": self.referral}


def load_rules(path: Path | None = None) -> dict:
    return yaml.safe_load((path or RULES).read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------------------------- the ledger

def _clauses(text: str) -> list[str]:
    """Each authorization sentence in `text`, from its subject to its end ("There is authorized ... 2031."). A clause
    stays inside the unit it starts in: it ends at its period, or at "; and" before the next unit's enumerator,
    unless the authorization itself opened a list of items ("... this section— (1) $X ...; (2) $Y ...")."""
    out = []
    flat = " ".join(text.split())
    for m in AUTH.finditer(flat):
        dot, dash = flat.rfind(". ", 0, m.start()), flat.rfind("—", 0, m.start())
        cands = ([dot + 2] if dot >= 0 else []) + ([dash + 1] if dash >= 0 else [])
        cands += [u.end() for u in UNIT_START.finditer(flat, 0, m.start())]
        start = max(cands or [0])
        pos, end = m.end(), len(flat)
        listed = None
        while True:
            e = END.search(flat, pos)
            if not e:
                break
            if e.group(0).startswith(";"):
                if listed is None:
                    lo = LIST_OPEN.search(flat, m.end(), e.start())
                    listed = bool(lo)
                if listed:
                    pos = e.end()
                    continue
            end = e.end()
            break
        clause = re.sub(r"^[“\"‘]?\([A-Za-z0-9]{1,6}\)\s*", "", flat[start:end].strip(" “”\""))
        out.append(re.sub(r"\s*;\s*(?:and|or)?\s*$", ".", clause))
    return list(dict.fromkeys(out))


def _years(kind: str, m) -> dict:
    g = m.groups()
    if kind == "n_more":
        start = int(g[0])
        more = int(g[1]) if g[1].isdigit() else WORDS[g[1].lower()]
        return {"kind": "each_year", "fy_start": start, "fy_end": start + more}
    fy = [int(x) for x in g]
    # An ongoing authorization has a first year and no last one: its total is left open, not estimated.
    return {"kind": kind, "fy_start": fy[0], "fy_end": None if kind == "ongoing" else fy[-1]}


def parse_authorization(sentence: str) -> list[dict]:
    """The amounts in one authorization sentence, each with its fiscal years; an amount that cannot be read whole is
    returned with kind "unresolved" and why."""
    rows = []
    program = PROGRAM.search(sentence)
    program = program.group(1).strip() if program else ""
    spans = [(m.start(), m.end(), int(float(m.group(1).replace(",", "")) * SCALE[m.group(2) and m.group(2).lower()]))
             for m in MONEY.finditer(sentence)]
    spans += [(m.start(), m.end(), None) for m in SUCH.finditer(sentence)]
    spans.sort()
    if not spans:
        return [{"kind": "unresolved", "amount": None, "fy_start": None, "fy_end": None, "program": program,
                 "reason": "an authorization with no dollar amount and no \"such sums\" the patterns read"}]
    used_tail = False                # whether the previous amount took the year phrase that follows it
    for k, (a, b, amount) in enumerate(spans):
        nxt = spans[k + 1][0] if k + 1 < len(spans) else len(sentence)
        tail, head = sentence[b:nxt], sentence[(spans[k - 1][1] if k else 0):a]
        if SUB.search(sentence[:a]):
            rows.append({"kind": "unresolved", "amount": amount, "fy_start": None, "fy_end": None, "program": program,
                         "reason": "a sub-allocation of amounts already authorized (\"of the amounts authorized ...\"): "
                         "not new money, so not added in"})
            continue
        # The amount-first form: "$2,000,000 is authorized to be appropriated for fiscal year 2028".
        tail = re.sub(r"^\s*,?\s*(?:is|are)\s+(?:hereby\s+)?authorized\s+to\s+be\s+appropriated", "", tail, flags=re.I)
        # The same, running on past the next amount, so a lookahead sees what follows ("…2027, and such sums …").
        ahead = tail + sentence[nxt:]
        row = None
        took = used_tail
        used_tail = False
        for kind, pat in AFTER:
            m = pat.match(ahead)
            if m and m.end() <= len(tail):
                row = _years(kind, m)
                used_tail = True
                break
        if row is None and re.match(r"\s*,?\s*for\s+(?:each\s+of\s+)?(?:the\s+)?fiscal\s+years?\b", tail, re.I):
            # The amount names its own years in a form not read: never borrow another amount's year.
            rows.append({"kind": "unresolved", "amount": amount, "fy_start": None, "fy_end": None,
                         "program": program, "reason": "the fiscal years for this amount are not in a form the "
                         "patterns read: " + " ".join((sentence[a:nxt]).split())[:120]})
            used_tail = True
            continue
        # The year-first form ("for fiscal year 2027, $7,000,000"), only when that year phrase is not the previous
        # amount's own ("$5,000,000 for fiscal year 2026, $6,000,000 ...").
        if row is None and not took:
            m = BEFORE.search(head)
            if m:
                row = {"kind": "single_year", "fy_start": int(m.group(1)), "fy_end": int(m.group(1))}
        item = ITEM.match(tail)
        shared = SHARED.search(sentence)
        if row is None and item:
            rest = tail[item.end():]
            own = next(((kind, m) for kind, pat in AFTER if (m := pat.match(rest))), None)
            if own:
                row = {**_years(*own), "program": item.group(1).strip()}
                used_tail = True
            elif shared:
                row = {"kind": "each_year", "fy_start": int(shared.group(1)), "fy_end": int(shared.group(2)),
                       "program": item.group(1).strip()}
        if row is None and NO_YEAR.search(sentence) and amount is not None:
            row = {"kind": "no_year", "fy_start": None, "fy_end": None}
        if row is None and amount is None and not re.search(r"fiscal\s+year", sentence, re.I):
            # "such sums as may be necessary to carry out this section", with no years at all: a permanent
            # indefinite authorization. No amount and no total, and no final year to flag.
            row = {"kind": "indefinite", "fy_start": None, "fy_end": None}
        if row is None:
            rows.append({"kind": "unresolved", "amount": amount, "fy_start": None, "fy_end": None,
                         "program": program, "reason": "the fiscal years for this amount are not in a form the "
                         "patterns read: " + " ".join((sentence[a:nxt]).split())[:120]})
            continue
        if amount is None and row["kind"] != "indefinite":
            row["kind"] = "such_sums"
        rows.append({"program": program, **row, "amount": amount, "reason": ""})
    return rows


def _rows(sentence: str, change: str, target: str, source: str, bill_loc: str) -> list[LedgerRow]:
    out = []
    for p in parse_authorization(sentence):
        total = None
        if p["kind"] == "each_year" and p["amount"] is not None:
            total = p["amount"] * (p["fy_end"] - p["fy_start"] + 1)
        elif p["kind"] in ("period", "single_year", "no_year") and p["amount"] is not None:
            total = p["amount"]
        out.append(LedgerRow(change, "UNRESOLVED" if p["kind"] == "unresolved" else "parsed", p["amount"], p["kind"],
                             p["fy_start"], p["fy_end"], total, p["program"], target, source, bill_loc, sentence,
                             p["reason"]))
    return out


def _section_text(work) -> tuple[str, str]:
    """A dry-run section's text before and after the bill, one unit per line."""
    from ramseyer.comparative.redline import redline, strip
    tree = redline(work.original, None if work.removed else work.el)
    if tree is None:
        return "", ""
    return strip(tree, "before"), strip(tree, "after")


def _loc_for(sentence: str, traces, section: str, removed: bool = False) -> str:
    """The bill location of the instruction that put the sentence there (or took it out): the one whose quoted text
    holds the sentence, else its first amount; for a removed sentence, the one that strikes or replaces a whole unit
    of the section. All the section's instructions only when none of these singles one out."""
    ins = [tr.instruction for tr in traces if getattr(tr, "section", None) == section]
    head = " ".join(sentence.split()).rstrip(".;”'\" ")[:200]
    m = MONEY.search(sentence)
    tests = []
    if removed:
        tests = [lambda i: m is not None and m.group(0) in (i.find or ""),
                 lambda i: i.op in ("REPLACE_UNIT", "STRIKE_UNIT", "REPEAL")]
    else:
        tests = [lambda i: head in " ".join(((i.new_text or "") + " " + (i.replace or "")).split()),
                 lambda i: m is not None and m.group(0) in ((i.new_text or "") + (i.replace or ""))]
    for t in tests:
        hit = [i.bill_loc for i in ins if t(i)]
        if hit:
            return ", ".join(dict.fromkeys(hit))
    return ", ".join(dict.fromkeys(i.bill_loc for i in ins))


def fiscal_year(day=None) -> int:
    """The federal fiscal year a date falls in: FY2027 runs from October 1, 2026 to September 30, 2027."""
    import datetime
    day = day or datetime.date.today()
    return day.year + 1 if day.month >= 10 else day.year


def _standing(row: LedgerRow, fy: int) -> str:
    if row.status != "parsed":
        return "unknown"
    if row.kind in ("ongoing", "no_year", "indefinite") or row.fy_end is None:
        return "in effect"
    return "expired" if row.fy_end < fy else "in effect"


def ledger(run=None, act=None, unplaced_instructions=(), freestanding=(), cite=lambda s: s,
           today=None) -> list[LedgerRow]:
    rows: list[LedgerRow] = []
    for working, traces, source, label in (
            (getattr(run, "working", {}) or {}, getattr(run, "traces", []), "Code", cite),
            (getattr(act, "working", {}) or {}, getattr(act, "traces", []), "Act (HOLC compilation)",
             lambda s: (getattr(act, "labels", {}) or {}).get(s, s))):
        for ident, work in working.items():
            before, after = _section_text(work)
            b, a = _clauses(before), _clauses(after)
            for s in a:
                if s not in b:
                    rows += _rows(s, "new or changed", label(ident), source, _loc_for(s, traces, ident))
            for s in b:
                if s not in a:
                    rows += _rows(s, "removed or replaced", label(ident), source,
                                  _loc_for(s, traces, ident, removed=True))
    for ins in unplaced_instructions:
        for s in _clauses((ins.new_text or "") + " " + (ins.replace or "")):
            rows += _rows(s, "new, not placed", ins.target.cite_raw or "(target not read)", "bill text", ins.bill_loc)
    for loc, text in freestanding:
        for s in _clauses(text):
            rows += _rows(s, "new", "the bill", "bill text", loc)
    fy = fiscal_year(today)
    for r in rows:
        r.in_effect, r.as_of = _standing(r, fy), fy
    # New authorizations first, then those the bill removes that still run (or whose years were not read), and last
    # the removed ones that had already expired: deleting those changes no money. The dry-run's order within each.
    def order(r: LedgerRow) -> int:
        if r.change != "removed or replaced":
            return 1 if r.change == "new, not placed" else 0
        return 3 if r.in_effect == "expired" else 2
    return sorted(rows, key=order)


def bill_ledger(parsed) -> list[LedgerRow]:
    """Authorizations stated in full in the bill's own text: the quoted matter it inserts and its freestanding
    provisions, read without the dry-run. Used to grade the ledger on enacted laws (already in the Code, so the
    dry-run sees nothing change). An authorization changed by swapping only its amount or years inside existing law
    is not a full sentence here; only the dry-run's before and after shows it."""
    rows: list[LedgerRow] = []
    for ins in parsed.instructions:
        for t in (ins.new_text, ins.replace):
            for s in _clauses(t or ""):
                rows += _rows(s, "in the bill's text", ins.target.cite_raw or "(target not read)", "bill text",
                              ins.bill_loc)
    for loc, text in freestanding_texts(parsed):
        for s in _clauses(text):
            rows += _rows(s, "in the bill's text", "the bill", "bill text", loc)
    return rows


# ---------------------------------------------------------------------------------------------- flags

def _quote(text: str, a: int, b: int, width: int = 140) -> str:
    s, e = max(0, a - width), min(len(text), b + width)
    if s > 0:
        s = text.find(" ", s) + 1 or s
    if e < len(text):
        e = max(text.rfind(" ", b, e), b)
    return ("…" if s > 0 else "") + text[s:e] + ("…" if e < len(text) else "")


def new_texts(parsed, instructions) -> list[tuple[str, str, str]]:
    """(bill location, text, target) for what the bill makes law: quoted matter it inserts, and its own
    freestanding provisions. The amending instructions' own wording is left out."""
    out = []
    for ins in instructions:
        for t in (ins.new_text, ins.replace):
            if t:
                out.append((ins.bill_loc, " ".join(t.split()), ins.target.cite_raw))
    return out + [(loc, text, "the bill") for loc, text in freestanding_texts(parsed)]


def freestanding_texts(parsed) -> list[tuple[str, str]]:
    out = []

    def walk(n):
        if n.cls == "FREESTANDING" and (n.text or "").strip():
            out.append((n.loc, " ".join(((n.header or "") + " " + n.text).split())))
        for c in n.children:
            if c.cls != "QUOTED":
                walk(c)
    for n in getattr(parsed, "nodes", []):
        walk(n)
    return out


def find(parsed, instructions, run=None, act=None, unplaced_instructions=(), rules: dict | None = None,
         cite=lambda s: s, amended: list[str] = (), today=None) -> Findings:
    rules = rules if rules is not None else load_rules()
    f = Findings(rules_version=rules.get("version", 0))
    f.ledger = ledger(run, act, unplaced_instructions, freestanding_texts(parsed), cite, today)
    texts = new_texts(parsed, instructions)
    n = 0
    for rule in rules.get("rules") or []:
        if rule.get("from") == "ledger":
            for row in f.ledger:
                if row.status == "parsed" and row.fy_end and row.change != "removed or replaced":
                    n += 1
                    f.flags.append(Flag(f"{rule['id']}-{n}", rule.get("severity", "info"), rule["id"], rule["flag"],
                                        f"{rule['label']}: fiscal year {row.fy_end}", row.sentence, row.bill_loc,
                                        row.target))
            continue
        if rule.get("from") == "ledger-removed":
            # Removing an authorization whose years still run (or could not be read) takes away money; removing one
            # that already expired does not, and is not flagged.
            for row in f.ledger:
                if row.change == "removed or replaced" and row.in_effect != "expired":
                    n += 1
                    years = (f"fiscal years {row.fy_start}-{row.fy_end}" if row.fy_end and row.fy_end != row.fy_start
                             else f"fiscal year {row.fy_start}" if row.fy_start else "years not read")
                    f.flags.append(Flag(f"{rule['id']}-{n}", rule.get("severity", "review"), rule["id"], rule["flag"],
                                        f"{rule['label']} ({row.in_effect}; {years})", row.sentence, row.bill_loc,
                                        row.target))
            continue
        try:
            pat = re.compile(rule["pattern"], re.I)
        except (re.error, KeyError, TypeError) as err:
            n += 1
            f.flags.append(Flag(f"{rule.get('id', 'rule')}-{n}", "review", rule.get("id", "?"), "rule-error",
                                f"Rule {rule.get('id', '?')} could not run", f"rules.yaml: {err}", "rules.yaml"))
            continue
        for loc, text, target in texts:
            for m in pat.finditer(text):
                n += 1
                f.flags.append(Flag(f"{rule['id']}-{n}", rule.get("severity", "info"), rule["id"], rule["flag"],
                                    rule["label"], _quote(text, m.start(), m.end()), loc, target))
    for cc in rules.get("cross_cutting") or []:
        hit = None
        for loc, text, target in texts:
            for p in cc["patterns"]:
                try:
                    m = re.search(p, text, re.I)
                except re.error as err:
                    f.flags.append(Flag(f"{cc['id']}-err", "review", cc["id"], "rule-error",
                                        f"Rule {cc['id']} could not run", f"rules.yaml: {err}", "rules.yaml"))
                    m = None
                if m:
                    hit = (loc, _quote(text, m.start(), m.end()), target)
                    break
            if hit:
                break
        f.cross_cutting.append({"rule_id": cc["id"], "name": cc["name"], "cite": cc["cite"],
                                "verify": cc.get("verify", ""), "present": bool(hit),
                                "evidence": hit[1] if hit else "", "bill_loc": hit[0] if hit else ""})
        if hit:
            n += 1
            f.flags.append(Flag(f"{cc['id']}-{n}", "info", cc["id"], "cross-cutting",
                                f"{cc['name']} referenced", hit[1], hit[0], hit[2]))
    f.referral = referral(rules, amended, texts)
    for r in f.referral:
        n += 1
        f.flags.append(Flag(f"{r['rule_id']}-{n}", "info", r["rule_id"], "referral",
                            f"Likely referral (heuristic): {r['house']} / {r['senate']}", r["evidence"],
                            r["bill_loc"]))
    f.unverified = sorted({x.get("cite") or x.get("basis") for x in (rules.get("cross_cutting") or []) +
                           (rules.get("referral") or []) if x.get("verify") == "first"})
    return f


def _code_parts(ident: str) -> tuple[str, int | None]:
    m = re.match(r"/us/usc/t(\w+)/s(\d+)", ident)
    return (m.group(1), int(m.group(2))) if m else ("", None)


def referral(rules: dict, amended: list[str], texts) -> list[dict]:
    """Committees whose jurisdiction the bill's changed Code sections and new text fall in, ranked. A heuristic."""
    out = []
    for r in rules.get("referral") or []:
        hits, evidence, loc = 0, "", ""
        for ident in amended:
            title, sec = _code_parts(ident)
            for c in r.get("code", []):
                if title == str(c["title"]) and (sec is None or ("from" not in c or c["from"] <= sec <= c["to"])):
                    hits += 1
                    if not evidence:
                        evidence = f"the bill changes {title} U.S.C. {ident.rsplit('/s', 1)[-1]}"
                    break
        for kw in r.get("keywords", []):
            for l, text, _t in texts:
                m = re.search(re.escape(kw), text, re.I)
                if m:
                    hits += 1
                    if not evidence or not loc:
                        evidence, loc = _quote(text, m.start(), m.end()), l
                    break
        if hits:
            out.append({"rule_id": r["id"], "house": r["house"], "senate": r["senate"], "basis": r["basis"],
                        "verify": r.get("verify", ""), "score": hits, "evidence": evidence, "bill_loc": loc,
                        "label": "heuristic"})
    return sorted(out, key=lambda x: -x["score"])
