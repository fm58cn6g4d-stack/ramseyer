"""M11 model fallback (docs/10-model-fallback.md): residue -> propose -> verify.

Deterministic code runs first. Only its residue reaches a model:
  unparsed    an instruction the grammar could not read (op UNPARSED). A verified proposal replaces it in the run.
  unresolved  a parsed text edit whose target did not resolve (UNKNOWN). The model picks one of the Code sections
              that contain the struck words; that is a suggestion shown to the reader, never applied, because
              several sections can contain the same words and code cannot tell which one the drafter meant.
  not_found   a text edit whose quoted words are absent from its target (NOT_FOUND). The model names the words it
              thinks were meant; checked to occur in the target, shown as a note, never applied (the bill is wrong
              as drafted, and ramseyer does not correct drafts).

Every proposal is checked in code before use (verify_*): quotations are referred to by number, so every inserted or
struck word comes from the bill itself; the target must resolve in the index; and the edit, run through the engine
with the other instructions on the same section, must come out CLEAN without making any of them worse. A failed
check is retried once with the reason, then once on the escalation model, then marked NEEDS_HUMAN.

Calls are cached (key: prompt version, item, target text, release point, model), capped per bill (tokens and
dollars from ramseyer.toml), clustered by instruction shape, and logged one line per item to var/residue_log.jsonl.
Nothing is sent unless model fallback is turned on and the user confirms once per session (drafts are unpublished).
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import time
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from lxml import etree

from ramseyer import config
from ramseyer.data.index import LookupError_
from ramseyer.data.indexer import text_of
from ramseyer.fallback.client import Proposer, Usage
from ramseyer.fallback.schema import Answer, Answers, Edit
from ramseyer.dryrun.engine import SEVERITY
from ramseyer.parse.grammar import PH_RE, Ctx, apply_head, lift_quotes, quote_free, shape_hash
from ramseyer.parse.ir import Instruction, Target

PROMPT_VERSION = "m11-1"
LABEL = re.compile(r"^\([A-Za-z0-9]+\)$")
NEEDS = {"STRIKE_INSERT": ("find", "replace"), "STRIKE": ("find",), "INSERT_AFTER": ("find", "new_text"),
         "INSERT_BEFORE": ("find", "new_text"), "ADD_END": ("new_text",), "STRIKE_THROUGH": ("find", "through"),
         "ADD_UNIT_AFTER": ("unit", "new_text"), "ADD_UNIT_BEFORE": ("unit", "new_text"),
         "REPLACE_UNIT": ("unit", "new_text"), "STRIKE_UNIT": ("unit",), "REDESIGNATE": ("redesignate",),
         "REPEAL": (), "AMEND_HEADING": ()}
# Statuses from best to worst for "did the proposal make another instruction worse" (dryrun.engine.SEVERITY order).
GOOD = ("CLEAN",)
_confirmed: bool | None = None          # one confirmation per process (the app and CLI are one session each)


# ---- settings ------------------------------------------------------------------------------------------------
@dataclass
class Settings:
    enabled: bool = False
    draft_model: str = "claude-sonnet-5-6"
    draft_effort: str = "medium"
    escalate_model: str = "claude-opus-5-6"
    escalate_effort: str = "high"
    max_tokens_per_bill: int = 400_000
    max_dollars_per_bill: float = 3.00
    prices: dict[str, tuple[float, float]] = field(default_factory=dict)    # model -> ($/M input, $/M output)
    cluster_size: int = 6
    text_cap: int = 6000
    cache_path: Path = config.VAR / "cache" / "fallback.sqlite"
    log_path: Path = config.VAR / "residue_log.jsonl"

    def dollars(self, u: Usage) -> float:
        p_in, p_out = self.prices.get(u.model, max(self.prices.values(), default=(0.0, 0.0)))
        return (u.input_tokens * p_in + u.output_tokens * p_out) / 1e6

    def attempts(self) -> list[tuple[str, str]]:
        """Draft model, the same again with the failure reason, then the escalation model."""
        return [(self.draft_model, self.draft_effort), (self.draft_model, self.draft_effort),
                (self.escalate_model, self.escalate_effort)]


def load_settings(root: Path = config.ROOT) -> Settings:
    raw = tomllib.loads((root / "ramseyer.toml").read_text())
    m, b = raw.get("models", {}), raw.get("budgets", {})
    s = Settings()
    s.enabled = bool(m.get("enabled", False))
    for k in ("draft_model", "draft_effort", "escalate_model", "escalate_effort"):
        if k in m:
            setattr(s, k, str(m[k]))
    s.prices = {k: (float(v[0]), float(v[1])) for k, v in m.get("prices", {}).items()}
    s.max_tokens_per_bill = int(b.get("model_tokens_per_bill", s.max_tokens_per_bill))
    s.max_dollars_per_bill = float(b.get("model_dollars_per_bill", s.max_dollars_per_bill))
    s.cluster_size = int(m.get("cluster_size", s.cluster_size))
    return s


# ---- residue items --------------------------------------------------------------------------------------------
@dataclass
class Item:
    id: str
    kind: str                        # unparsed | unresolved | not_found
    instruction: Instruction
    quotes: list[str]
    block: str | None
    scope: str                       # the enclosing bill text ("Section 5 of the ... Act is amended—")
    reason: str
    target_cite: str | None = None
    target_text: str | None = None   # the target unit's text at the baseline, capped
    candidates: list[tuple[str, str, str]] = field(default_factory=list)   # (cite, identifier, snippet)

    @property
    def shape(self) -> str:
        return self.instruction.shape_hash or shape_hash(lift_quotes(self.instruction.source_text)[0])


def _nodes_by_loc(nodes) -> dict:
    out, stack = {}, list(nodes)
    while stack:
        n = stack.pop()
        out[n.loc] = n
        stack.extend(n.children)
    return out


def statuses(run) -> dict[str, str]:
    """Instruction id -> its status in the run (the first non-CLEAN one when it reached several sections)."""
    out: dict[str, str] = {}
    for tr in run.traces:
        if tr.result is not None:
            prev = out.get(tr.instruction.id)
            out[tr.instruction.id] = tr.result.status if prev in (None, "CLEAN") else prev
    return out


def _unit_text(ix, tr, cap: int) -> tuple[str | None, str | None]:
    res = tr.resolution
    nid = res.node_id or res.section_id
    if nid is None:
        return None, None
    try:
        n = ix._node(nid)
        sec = n if n.kind == "section" else ix.by_identifier(tr.section) if tr.section else n
        el = etree.fromstring(ix.section_xml(sec).encode())
    except (LookupError_, ValueError, etree.XMLSyntaxError):
        return res.cite, None
    text = n.text if n.kind != "section" and n.text else text_of(el)
    return res.cite or n.cite, text[:cap]


def _candidates(ix, phrase: str, limit: int = 6) -> list[tuple[str, str, str]]:
    """Code sections at the baseline whose text contains the phrase (FTS5 phrase query, then a substring check)."""
    words = re.findall(r"[\w’'§.\-–]+", phrase)
    if len(words) < 2:
        return []
    q = '"' + " ".join(w.replace('"', "") for w in words) + '"'
    out, seen = [], set()
    try:
        rows = ix.db.execute("SELECT n.id FROM fts_nodes JOIN nodes n ON n.id = fts_nodes.rowid WHERE fts_nodes "
                             "MATCH ? AND n.rp=? ORDER BY bm25(fts_nodes) LIMIT 40", (q, ix.rp_id)).fetchall()
    except sqlite3.Error:
        return []
    for (nid,) in rows:
        n = ix._node(nid)
        sec = n
        while sec.kind != "section":
            parent = ix.db.execute("SELECT parent_id FROM nodes WHERE id=?", (sec.id,)).fetchone()
            if not parent or parent[0] is None:
                break
            sec = ix._node(parent[0])
        if sec.kind != "section" or sec.identifier in seen or phrase not in (n.text or ""):
            continue
        seen.add(sec.identifier)
        i = n.text.index(phrase)
        out.append((sec.cite or sec.identifier, sec.identifier, n.text[max(0, i - 150): i + len(phrase) + 150]))
        if len(out) >= limit:
            break
    return out


def collect(parsed, instructions: list[Instruction], run, ix, text_cap: int = 6000) -> list[Item]:
    """The residue of one deterministic run, in bill order."""
    nodes = _nodes_by_loc(parsed.nodes)
    st = statuses(run)
    trace = {}
    for tr in run.traces:
        trace.setdefault(tr.instruction.id, tr)
    items = []
    for ins in instructions:
        tr = trace.get(ins.id)
        node = nodes.get(ins.bill_loc)
        parts = ins.bill_loc.split(".")
        scope = " … ".join(nodes[".".join(parts[:k])].text[:400] for k in range(1, len(parts))
                           if ".".join(parts[:k]) in nodes and nodes[".".join(parts[:k])].text)
        quotes = lift_quotes(ins.source_text)[1]
        base = dict(id=ins.id, instruction=ins, quotes=quotes, block=node.block if node else None, scope=scope)
        if ins.op == "UNPARSED":
            # Only where a reading could be dry-run: a note or an uncodified Act section is not (docs/06).
            if tr is not None and tr.resolution.outcome not in ("CODIFIED", "UNKNOWN"):
                continue
            cite, text = _unit_text(ix, tr, text_cap) if tr else (None, None)
            items.append(Item(kind="unparsed", reason=ins.reason or "", target_cite=cite, target_text=text, **base))
        elif tr is not None and tr.resolution.outcome == "UNKNOWN" and ins.find:
            items.append(Item(kind="unresolved", reason=tr.resolution.reason or "target not found",
                              candidates=_candidates(ix, ins.find), **base))
        elif st.get(ins.id) == "NOT_FOUND" and ins.find and tr is not None:
            cite, text = _unit_text(ix, tr, text_cap)
            if text:
                items.append(Item(kind="not_found", reason=tr.result.detail if tr.result else "", target_cite=cite,
                                  target_text=text, **base))
    return items


# ---- prompt ---------------------------------------------------------------------------------------------------
SYSTEM = """You help a program that checks draft amendments to the United States Code. The program reads most \
amendatory instructions with a grammar; you see only the ones it could not handle. Your answer is checked by code \
against the Code text and applied only if the check passes, so say cannot_tell rather than guess.

Rules:
- Never write statute or bill text. Quotations in an instruction are numbered Q0, Q1, ...; the block that follows \
the instruction, if any, is B. Refer to them only by number (find_quote, insert_quote, through_quote, insert_block).
- unparsed item: give the instruction as one or more edits in the order they apply. Leave target empty when the \
edit applies to the target the parser read; give path labels like "(b)", "(2)" for units inside the section.
- unresolved item: give the number of the candidate section the instruction most likely amends, from the Act and \
section the instruction names. If none fits, cannot_tell.
- not_found item: the struck words do not occur in the target text. In intended_text copy, exactly, the words in \
the target text the drafter most likely meant; leave it empty if nothing is close.
- Judge only how the instruction reads, never its legal effect or merit.
- Answer every item, in order, with its item_id."""


def _show(ins: Instruction) -> str:
    lifted, _, _ = lift_quotes(ins.source_text)
    return PH_RE.sub(lambda m: f"[Q{m.group(0)[1:-1]}]", lifted)


def item_prompt(it: Item, rp: str, cap: int) -> str:
    t = it.instruction.target
    lines = [f"Item {it.id} ({it.kind})", f"Release point: {rp}"]
    if it.scope:
        lines.append(f"Enclosing bill text: {it.scope}")
    lines.append(f"Instruction: {_show(it.instruction)}")
    for k, q in enumerate(it.quotes):
        lines.append(f"Q{k}: “{q[:cap // 4]}”")
    if it.block and it.kind == "unparsed":
        lines.append(f"B (block that follows): {it.block[:cap // 3]}")
    lines.append(f"Target as the parser read it: {t.cite_norm or t.cite_raw or '(none)'}"
                 + (f" path {''.join(t.path)}" if t.path and not t.cite_norm else ""))
    if it.kind == "unresolved":
        lines.append(f"Why the target did not resolve: {it.reason}")
        lines.append(f"Struck words: “{it.instruction.find}”")
        for k, (cite, _, snip) in enumerate(it.candidates):
            lines.append(f"Candidate {k}: {cite}: …{snip}…")
    else:
        lines.append(f"Why the program stopped: {it.reason}")
    if it.target_text:
        lines.append(f"Target text ({it.target_cite}):\n{it.target_text}")
    return "\n".join(lines)


def cluster_prompt(items: list[Item], rp: str, cap: int, feedback: dict[str, str]) -> str:
    parts = []
    for it in items:
        p = item_prompt(it, rp, cap)
        if it.id in feedback:
            p += f"\nYour earlier answer for this item failed the check: {feedback[it.id]}"
        parts.append(p)
    return "\n\n---\n\n".join(parts)


# ---- verification ---------------------------------------------------------------------------------------------
def _target(edit: Edit, ins: Instruction) -> tuple[Target | None, str | None]:
    if edit.target.strip():
        ctx = Ctx()
        head, qs, _ = lift_quotes(edit.target)
        apply_head(head, ctx, qs)
        t = ctx.target_out()
        if t.kind == "unknown" or not t.section:
            return None, f"target “{edit.target[:80]}” names no section the program can read"
        t.cite_raw = edit.target
    else:
        t = ins.target.model_copy(deep=True)
    if edit.path:
        bad = [p for p in edit.path if not LABEL.match(p)]
        if bad:
            return None, f"path labels must look like (b) or (2): {bad}"
        t.path = list(edit.path)
        if t.kind == "usc" and t.title and t.section:
            t.cite_norm = f"{t.title} U.S.C. {t.section}" + "".join(t.path)
    return t, None


def to_instructions(answer: Answer, it: Item) -> tuple[list[Instruction], str | None]:
    """An unparsed item's answer as instructions, every quoted word copied from the bill. (None, reason) on failure."""
    if answer.status != "proposed" or not answer.edits:
        return [], "no proposal" if answer.status == "proposed" else f"cannot tell: {answer.reason[:200]}"
    ins, out = it.instruction, []

    def quote(n: int, what: str) -> tuple[str | None, str | None]:
        if n < 0:
            return None, None
        if n >= len(it.quotes):
            return None, f"{what} Q{n} does not exist (the instruction has {len(it.quotes)} quotations)"
        return it.quotes[n], None

    for k, e in enumerate(answer.edits):
        t, err = _target(e, ins)
        if err:
            return [], f"edit {k + 1}: {err}"
        find, err1 = quote(e.find_quote, "find_quote")
        through, err2 = quote(e.through_quote, "through_quote")
        repl, err3 = quote(e.insert_quote, "insert_quote")
        if err1 or err2 or err3:
            return [], f"edit {k + 1}: {err1 or err2 or err3}"
        if e.insert_block and not it.block:
            return [], f"edit {k + 1}: insert_block, but no block follows the instruction"
        new_text = it.block if e.insert_block else (repl if e.op != "STRIKE_INSERT" else None)
        replace = repl if e.op == "STRIKE_INSERT" else None
        redes = list(zip(e.redesignate_from, e.redesignate_to)) if e.op == "REDESIGNATE" else None
        if e.op == "REDESIGNATE" and (len(e.redesignate_from) != len(e.redesignate_to) or not redes or
                                      not all(LABEL.match(a) and LABEL.match(b) for a, b in redes)):
            return [], f"edit {k + 1}: redesignation labels must pair up, like (2) -> (3)"
        fields = dict(find=find, replace=replace, through=through, new_text=new_text, unit=e.unit.strip() or None,
                      redesignate=redes)
        missing = [f for f in NEEDS[e.op] if not fields.get(f)]
        if missing:
            return [], f"edit {k + 1}: {e.op} needs {', '.join(missing)}"
        out.append(Instruction(id=f"{ins.id}~m{k}", bill_loc=ins.bill_loc, source_text=ins.source_text,
                               span=ins.span, target=t, op=e.op, occurrence=e.occurrence, confidence=0.5,
                               shape_hash=ins.shape_hash, flags=ins.flags + ["model proposal, verified"],
                               reason=f"read by the model: {answer.reason[:200]}", **fields))
    return out, None


def _rank(status: str | None) -> int:
    return SEVERITY.index(status) if status in SEVERITY else len(SEVERITY)


# Words the instruction itself must use for a reading to be accepted (review of #37: a reading that runs is not yet
# a reading of these words). Checked on the quote-free text, so quoted matter never supplies a cue.
STRIKE_W = r"\b(?:strik|delet|remov|omit|eliminat)\w*"
INSERT_W = r"\b(?:insert|substitut|put|add|plac|replac)\w*"
OP_CUES = {
    "STRIKE_INSERT": (STRIKE_W, INSERT_W), "STRIKE": (STRIKE_W,), "STRIKE_THROUGH": (STRIKE_W, r"\bthrough\b"),
    "INSERT_AFTER": (INSERT_W, r"\bafter\b"), "INSERT_BEFORE": (INSERT_W, r"\bbefore\b"),
    "ADD_END": (INSERT_W + r"|\bappend\w*", r"\bend\b"),
    "ADD_UNIT_AFTER": (INSERT_W, r"\bafter\b"), "ADD_UNIT_BEFORE": (INSERT_W, r"\bbefore\b"),
    "REPLACE_UNIT": (r"\bread\b|" + INSERT_W,), "STRIKE_UNIT": (STRIKE_W,),
    "REDESIGNATE": (r"\b(?:redesignat|renumber)\w*",), "REPEAL": (r"\brepeal\w*",),
    "AMEND_HEADING": (r"\b(?:heading|caption)s?\b",)}
EACH_W = r"\b(?:each|every)\b[^.;]{0,40}\b(?:place|time|appears?)\b|\bwherever\b|\ball (?:places|instances)\b"


def check_wording(new: list[Instruction], it: Item) -> str | None:
    """None when each edit's op and occurrence are borne out by the instruction's own words."""
    words = quote_free(it.instruction.source_text).lower()
    for n in new:
        missing = [c for c in OP_CUES.get(n.op, ()) if not re.search(c, words)]
        if missing:
            return f"{n.op} is not what the instruction says: it has no word matching /{missing[0]}/"
        each = re.search(EACH_W, words)
        if n.occurrence == "each" and not each:
            return "occurrence 'each', but the instruction does not say each place the words appear"
        if n.occurrence == "first" and each and n.find:
            return "the instruction says each place the words appear, but the reading changes only the first"
        if n.occurrence == "last" and not re.search(r"\blast\b", words):
            return "occurrence 'last', but the instruction does not say last"
    return None


def trial(proposals: dict[str, list[Instruction]], instructions: list[Instruction], run, resolver, baseline,
          run_bill) -> dict[str, str]:
    """Run the given proposals together, each in place of the instruction it reads, with every other instruction
    on the sections they reach. Item id -> why it fails (absent: it ran CLEAN and made no other instruction worse).
    A proposal that fails alone fails here too; one that only fails beside another is caught here (review of #37)."""
    fails: dict[str, str] = {}
    secs: dict[str, set[str]] = {}
    for item_id, new in proposals.items():
        for n in new:
            res = resolver.resolve(n.target)
            if res.outcome != "CODIFIED" or res.section_id is None:
                fails[item_id] = f"target {n.target.cite_norm or n.target.cite_raw} does not resolve " \
                                 f"({res.outcome}: {(res.reason or '')[:120]})"
                break
            secs.setdefault(item_id, set()).add(resolver.ix._node(res.section_id).identifier)
    live = {k: v for k, v in proposals.items() if k not in fails}
    if not live:
        return fails
    reached = set().union(*(secs[k] for k in live))
    before = statuses(run)
    others = {tr.instruction.id for tr in run.traces if tr.section in reached and tr.instruction.id not in live}
    subset = []
    for ins in instructions:
        if ins.id in live:
            subset.extend(live[ins.id])
        elif ins.id in others:
            subset.append(ins)
    out = run_bill(subset, resolver, baseline)
    after = statuses(out)
    for item_id, new in live.items():
        for n in new:
            st = after.get(n.id, "NOT_EXECUTED")
            if st not in GOOD:
                detail = next((tr.result.detail for tr in out.traces if tr.instruction.id == n.id and tr.result), "")
                fails[item_id] = f"{n.op} on {n.target.cite_norm or n.target.cite_raw}: {st} ({detail[:160]})"
                break
    # Another instruction on a section is worse when its status moves down the severity order (WARN to CONFLICT
    # counts; review of #37). Every live proposal on that section is blamed.
    sec_of = {tr.instruction.id: tr.section for tr in out.traces}
    for i in others:
        if _rank(after.get(i)) > _rank(before.get(i)):
            for item_id in live:
                if sec_of.get(i) in secs[item_id] and item_id not in fails:
                    fails[item_id] = f"the edit makes another instruction on the section worse: {i} " \
                                     f"{before.get(i)} -> {after.get(i)}"
    return fails


def verify_unparsed(new: list[Instruction], it: Item, instructions: list[Instruction], run, resolver, baseline,
                    run_bill) -> str | None:
    """None when the reading matches the instruction's words, resolves, and runs CLEAN with the section's other
    instructions without making any of them worse; else why not."""
    err = check_wording(new, it)
    if err:
        return err
    return trial({it.id: new}, instructions, run, resolver, baseline, run_bill).get(it.id)


def verify_unresolved(answer: Answer, it: Item) -> tuple[str | None, str | None]:
    if answer.status != "proposed" or not 0 <= answer.candidate < len(it.candidates):
        return None, f"no candidate chosen ({answer.reason[:160]})"
    cite, ident, _ = it.candidates[answer.candidate]
    return f"the model reads the target as {cite} (one of {len(it.candidates)} sections containing the struck " \
           f"words; not applied)", None


def verify_not_found(answer: Answer, it: Item) -> tuple[str | None, str | None]:
    s = answer.intended_text.strip()
    if answer.status != "proposed" or not s:
        return None, f"no intended text ({answer.reason[:160]})"
    if s == (it.instruction.find or "").strip():
        return None, "intended_text repeats the struck words, which are not in the target"
    if not it.target_text or s not in it.target_text:
        return None, "intended_text does not occur in the target text exactly"
    return f"the drafter may have meant “{s[:200]}”, which occurs in {it.target_cite} (model suggestion; the " \
           f"instruction is not changed)", None


SCHEMA_HASH = hashlib.sha256((SYSTEM + json.dumps(Answers.model_json_schema(), sort_keys=True)).encode()
                             ).hexdigest()[:16]


# ---- cache and log --------------------------------------------------------------------------------------------
class Cache:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.execute("CREATE TABLE IF NOT EXISTS answers (key TEXT PRIMARY KEY, answer TEXT, model TEXT, "
                        "tokens INTEGER, at TEXT)")

    @staticmethod
    def key(prompt: str, rp: str, model: str, effort: str) -> str:
        # The system prompt and the answer schema are part of the key, so changing either is a fresh cache.
        return hashlib.sha256("\x1f".join((PROMPT_VERSION, SCHEMA_HASH, rp, model, effort, prompt)).encode()
                              ).hexdigest()

    def get(self, key: str) -> Answer | None:
        row = self.db.execute("SELECT answer FROM answers WHERE key=?", (key,)).fetchone()
        try:
            return Answer.model_validate_json(row[0]) if row else None
        except ValueError:                      # a row written under an older schema: ask again
            return None

    def put(self, key: str, answer: Answer, model: str, tokens: int) -> None:
        self.db.execute("INSERT OR REPLACE INTO answers VALUES (?,?,?,?,?)",
                        (key, answer.model_dump_json(), model, tokens, time.strftime("%Y-%m-%dT%H:%M:%SZ",
                                                                                     time.gmtime())))
        self.db.commit()


# ---- the loop -------------------------------------------------------------------------------------------------
@dataclass
class Outcome:
    item_id: str
    kind: str
    outcome: str                     # VERIFIED | SUGGESTED | NEEDS_HUMAN
    detail: str
    model: str | None = None
    attempts: int = 0
    cached: bool = False
    escalated: bool = False
    tokens: int = 0
    instructions: list[Instruction] = field(default_factory=list)


@dataclass
class FallbackResult:
    items: list[Item]
    outcomes: list[Outcome]
    instructions: list[Instruction]          # the bill's instructions with verified proposals in place
    usage: Usage
    dollars: float
    metrics: dict
    off_reason: str | None = None            # why no model was called at all


def run_fallback(parsed, instructions: list[Instruction], run, resolver, baseline, settings: Settings,
                 proposer: Proposer | None, run_bill, bill_hash: str = "", confirm: Callable[[str], bool] | None = None,
                 log: bool = True) -> FallbackResult:
    global _confirmed
    rp = baseline.release_point
    items = collect(parsed, instructions, run, baseline, settings.text_cap)
    usage, outcomes = Usage(), {}
    cache = Cache(settings.cache_path)
    feedback: dict[str, str] = {}
    pending = [it for it in items]
    off = None
    if not items:
        off = "no residue"
    elif not settings.enabled or proposer is None:
        off = "model fallback is off" if not settings.enabled else "no model client"
    by_id = {it.id: it for it in items}
    prompts = {it.id: item_prompt(it, rp, settings.text_cap) for it in items}
    for it in items:
        if it.kind == "unresolved" and not it.candidates:
            outcomes[it.id] = Outcome(it.id, it.kind, "NEEDS_HUMAN", "no Code section contains the struck words")
    pending = [it for it in items if it.id not in outcomes]

    def judge(it: Item, ans: Answer) -> tuple[str | None, list[Instruction], str]:
        """(failure reason or None, instructions, detail)."""
        if it.kind == "unparsed":
            new, err = to_instructions(ans, it)
            if err:
                return err, [], ""
            err = verify_unparsed(new, it, instructions, run, resolver, baseline, run_bill)
            return err, new, (f"read as {len(new)} edit(s) ({', '.join(n.op for n in new)}), verified CLEAN: "
                              f"{ans.reason[:200]}") if not err else ""
        detail, err = (verify_unresolved if it.kind == "unresolved" else verify_not_found)(ans, it)
        return err, [], detail or ""

    for attempt, (model, effort) in enumerate(settings.attempts(), start=1):
        if off or not pending:
            break
        # Cached answers first: they cost nothing and are checked like fresh ones.
        fresh = []
        for it in pending:
            p = prompts[it.id] + (f"\nYour earlier answer for this item failed the check: {feedback[it.id]}"
                                  if it.id in feedback else "")
            ans = cache.get(Cache.key(p, rp, model, effort))
            if ans is None:
                fresh.append(it)
                continue
            if ans.status == "cannot_tell":
                outcomes[it.id] = Outcome(it.id, it.kind, "NEEDS_HUMAN", f"the model could not read it either: "
                                          f"{ans.reason[:200]}", model, attempt, cached=True)
                continue
            err, new, detail = judge(it, ans)
            if err is None:
                outcomes[it.id] = Outcome(it.id, it.kind, "SUGGESTED" if it.kind != "unparsed" else "VERIFIED",
                                          detail, model, attempt, cached=True, escalated=attempt == 3,
                                          instructions=new)
            else:
                feedback[it.id] = err
        if fresh and _confirmed is None:
            _confirmed = confirm(f"Model fallback will send {len(fresh)} instruction(s) from this draft, with the "
                                 f"Code text they amend, to {model}. Drafts are unpublished. Send?") \
                if confirm else True
        if fresh and not _confirmed:
            off = "the user declined to send draft text to the model"
            break
        groups: dict[str, list[Item]] = {}
        for it in fresh:
            groups.setdefault(f"{it.kind}:{it.shape}", []).append(it)
        for key, group in groups.items():
            for i in range(0, len(group), settings.cluster_size):
                chunk = group[i:i + settings.cluster_size]
                if usage.tokens >= settings.max_tokens_per_bill or \
                        settings.dollars(usage) >= settings.max_dollars_per_bill:
                    for it in chunk:
                        outcomes.setdefault(it.id, Outcome(it.id, it.kind, "NEEDS_HUMAN",
                                                           "the per-bill model budget is used up", attempts=attempt))
                    continue
                prompt = cluster_prompt(chunk, rp, settings.text_cap, feedback)
                answers, u, err = proposer.propose(SYSTEM, prompt, model, effort)
                u.model = u.model or model
                usage.add(u)
                share = u.tokens // max(1, len(chunk))
                got = {a.item_id: a for a in (answers.answers if answers else [])}
                for it in chunk:
                    ans = got.get(it.id)
                    if ans is None:
                        feedback[it.id] = err or "no answer for this item"
                        continue
                    p = prompts[it.id] + (f"\nYour earlier answer for this item failed the check: "
                                          f"{feedback[it.id]}" if it.id in feedback else "")
                    cache.put(Cache.key(p, rp, model, effort), ans, u.model, share)
                    if ans.status == "cannot_tell":
                        # An answer, not a failed check: asking again would only invite a guess.
                        outcomes[it.id] = Outcome(it.id, it.kind, "NEEDS_HUMAN", f"the model could not read it "
                                                  f"either: {ans.reason[:200]}", u.model, attempt, tokens=share)
                        continue
                    bad, new, detail = judge(it, ans)
                    if bad is None:
                        outcomes[it.id] = Outcome(it.id, it.kind, "SUGGESTED" if it.kind != "unparsed" else
                                                  "VERIFIED", detail, u.model, attempt, escalated=attempt == 3,
                                                  tokens=share, instructions=new)
                    else:
                        feedback[it.id] = bad
                    if it.id in outcomes:
                        outcomes[it.id].tokens = outcomes[it.id].tokens or share
        pending = [it for it in pending if it.id not in outcomes]
    for it in items:
        if it.id not in outcomes:
            why = off if off else f"no verified proposal after {len(settings.attempts())} attempts: " \
                                  f"{feedback.get(it.id, 'no answer')}"
            outcomes[it.id] = Outcome(it.id, it.kind, "NEEDS_HUMAN", why,
                                      attempts=0 if off else len(settings.attempts()),
                                      escalated=not off)
    # Proposals were verified one at a time; they are applied together, so check them together, and withdraw any
    # that fails beside the others until the set is stable (review of #37).
    while True:                                 # cached readings too, even when the user declined
        together = {o.item_id: o.instructions for o in outcomes.values() if o.outcome == "VERIFIED"}
        fails = trial(together, instructions, run, resolver, baseline, run_bill) if len(together) > 1 else {}
        if not fails:
            break
        for item_id, why in fails.items():
            o = outcomes[item_id]
            o.outcome, o.instructions = "NEEDS_HUMAN", []
            o.detail = f"verified alone, but withdrawn: run with the other verified readings, {why}"
    # The bill with verified proposals in place of the instructions they read.
    replace = {o.item_id: o.instructions for o in outcomes.values() if o.outcome == "VERIFIED" and o.instructions}
    out_ins = []
    for ins in instructions:
        out_ins.extend(replace.get(ins.id, [ins]))
    ordered = [outcomes[it.id] for it in items]
    handled = [o for o in ordered if o.attempts]
    metrics = dict(instructions=len(instructions), residue=len(items),
                   residue_rate=round(len(items) / len(instructions), 4) if instructions else 0.0,
                   calls=usage.calls, tokens=usage.tokens, dollars=round(settings.dollars(usage), 4),
                   verified=sum(o.outcome == "VERIFIED" for o in ordered),
                   suggested=sum(o.outcome == "SUGGESTED" for o in ordered),
                   needs_human=sum(o.outcome == "NEEDS_HUMAN" for o in ordered),
                   verified_rate=round(sum(o.outcome != "NEEDS_HUMAN" for o in handled) / len(handled), 4)
                   if handled else None,
                   escalation_rate=round(sum(o.escalated for o in handled) / len(handled), 4) if handled else None,
                   cached=sum(o.cached for o in ordered))
    result = FallbackResult(items, ordered, out_ins, usage, settings.dollars(usage), metrics, off)
    if log:
        write_log(result, bill_hash, settings.log_path, rp)
    return result


def write_log(result: FallbackResult, bill_hash: str, path: Path, rp: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    with path.open("a") as fh:
        for it, o in zip(result.items, result.outcomes):
            fh.write(json.dumps(dict(ts=now, bill_hash=bill_hash, release_point=rp, item=it.id, kind=it.kind,
                                     shape_hash=it.shape, text=it.instruction.source_text[:600],
                                     outcome=o.outcome, verified=o.outcome != "NEEDS_HUMAN" and bool(o.attempts),
                                     model=o.model, tokens=o.tokens, attempts=o.attempts, cached=o.cached,
                                     escalated=o.escalated, detail=o.detail[:400],
                                     proposal=[i.model_dump(include={"op", "target", "find", "replace", "new_text",
                                                                     "unit", "through", "occurrence", "redesignate"})
                                               for i in o.instructions]), ensure_ascii=False) + "\n")


def default_proposer():
    """The Anthropic client, or None when the SDK is not installed (pip install 'ramseyer[model]')."""
    try:
        from ramseyer.fallback.client import AnthropicProposer
        key = config._load_dotenv(config.ROOT / ".env").get("ANTHROPIC_API_KEY") or None
        return AnthropicProposer(api_key=key)
    except Exception:                       # SDK not installed, or no credential the SDK can find
        return None


def mark(run, result: FallbackResult) -> None:
    """Predictions for sections a verified model proposal reached say so (harness.Prediction.deterministic)."""
    tokens = {i.id: o.tokens for o in result.outcomes for i in o.instructions}
    for p in run.predictions:
        ids = [tr.instruction.id for tr in run.traces if tr.section == p.identifier and tr.instruction.id in tokens]
        if ids:
            p.deterministic = False
            p.model_tokens = sum(tokens[i] for i in ids)


def reset_confirmation() -> None:
    global _confirmed
    _confirmed = None


__all__ = ["Answers", "Item", "default_proposer", "mark", "Outcome", "FallbackResult", "Settings", "collect", "load_settings", "run_fallback",
           "reset_confirmation", "statuses"]
