"""M11 model fallback (docs/10-model-fallback.md): residue -> propose -> verify, on the red team's synthetic index
(placeholder statute text only) with a fake model. No call leaves the machine."""
import importlib.util
import json
import zipfile
from pathlib import Path

import pytest

from ramseyer import fallback
from ramseyer.data.index import Index
from ramseyer.data.indexer import Indexer
from ramseyer.dryrun.predict import run_bill
from ramseyer.fallback.client import FakeProposer
from ramseyer.parse import parse_text
from ramseyer.resolve.popular import norm_name
from ramseyer.resolve.resolver import Resolver

_spec = importlib.util.spec_from_file_location("synthetic", Path(__file__).parents[2] / "redteam" / "synthetic.py")
synthetic = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(synthetic)

HEAD = "SEC. 2. AMENDMENTS.\n"
A = ("(a) Section 101(b) of title 98, United States Code, is amended so as to strike “$1,000,000” and put in its "
     "place “$2,000,000”.\n")
B = ("(b) Section 102(a) of title 98, United States Code, is amended by striking “consult the Secretray” and "
     "inserting “notify the Secretary”.\n")
C = ("(c) Section 301 of the Unlisted Program Act is amended by striking “carry out the alpha program” and "
     "inserting “carry out the gamma program”.\n")
DRAFT = HEAD + A + B + C


@pytest.fixture(scope="module")
def resolver(tmp_path_factory):
    d = tmp_path_factory.mktemp("fallback")
    z = d / "1-1.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("usc98.xml", synthetic.t98())
        zf.writestr("usc99.xml", synthetic.t99())
    ix = Indexer(d / "synthetic.sqlite")
    ix.mark_complete(ix.load_release_point(z, "1-1", None, "synthetic", log=lambda s: None))
    return Resolver(Index(d / "synthetic.sqlite", "1-1"), {norm_name("Placeholder Act"): [{"identities": ["pl:150-7"]}]},
                    {})


@pytest.fixture()
def settings(tmp_path):
    fallback.reset_confirmation()
    return fallback.Settings(enabled=True, cache_path=tmp_path / "cache.sqlite", log_path=tmp_path / "log.jsonl",
                             prices={"draft": (2.0, 10.0), "big": (4.0, 20.0)}, draft_model="draft",
                             escalate_model="big")


def edit(op, **kw):
    e = dict(op=op, target="", path=[], find_quote=-1, through_quote=-1, insert_quote=-1, insert_block=False,
             unit="", redesignate_from=[], redesignate_to=[], occurrence="first")
    e.update(kw)
    return e


def answer(item_id, edits=(), candidate=-1, intended="", status="proposed"):
    return dict(item_id=item_id, status=status, reason="test", edits=list(edits), candidate=candidate,
                intended_text=intended)


GOOD = {"sec2.a#0": answer("sec2.a#0", [edit("STRIKE_INSERT", find_quote=0, insert_quote=1)]),
        "sec2.b#0": answer("sec2.b#0", intended="consult the Secretary"),
        "sec2.c#0": answer("sec2.c#0", candidate=0)}


def replying(table):
    """A fake model that answers every item in the prompt from `table` (item id -> answer)."""
    def ans(prompt, model):
        ids = [line.split()[1] for line in prompt.splitlines() if line.startswith("Item ")]
        return {"answers": [table[i] if not callable(table[i]) else table[i](model) for i in ids if i in table]}
    return ans


def go(resolver, settings, proposer, draft=DRAFT, confirm=None):
    p = parse_text(draft)
    run = run_bill(p.instructions, resolver, resolver.ix)
    return fallback.run_fallback(p, p.instructions, run, resolver, resolver.ix, settings, proposer, run_bill,
                                 bill_hash="h", confirm=confirm)


def test_residue_is_collected_by_kind(resolver):
    p = parse_text(DRAFT)
    run = run_bill(p.instructions, resolver, resolver.ix)
    items = {i.id: i for i in fallback.collect(p, p.instructions, run, resolver.ix)}
    assert {k: v.kind for k, v in items.items()} == {"sec2.a#0": "unparsed", "sec2.b#0": "not_found",
                                                    "sec2.c#0": "unresolved"}
    assert items["sec2.a#0"].quotes == ["$1,000,000", "$2,000,000"]
    assert "not more than $1,000,000" in items["sec2.a#0"].target_text
    assert [c[1] for c in items["sec2.c#0"].candidates] == ["/us/usc/t99/s1"]
    prompt = fallback.item_prompt(items["sec2.a#0"], "1-1", 6000)
    assert "[Q0]" in prompt and "Q1: “$2,000,000”" in prompt


def test_verified_proposal_replaces_the_unparsed_instruction(resolver, settings):
    fake = FakeProposer(replying(GOOD))
    r = go(resolver, settings, fake)
    out = {o.item_id: o for o in r.outcomes}
    assert out["sec2.a#0"].outcome == "VERIFIED" and out["sec2.a#0"].attempts == 1
    assert out["sec2.b#0"].outcome == "SUGGESTED" and "consult the Secretary" in out["sec2.b#0"].detail
    assert out["sec2.c#0"].outcome == "SUGGESTED" and "99 U.S.C. 1" in out["sec2.c#0"].detail
    new = [i for i in r.instructions if i.id.startswith("sec2.a#0")]
    # The inserted words are the bill's own quotation, copied by code.
    assert [(i.op, i.find, i.replace) for i in new] == [("STRIKE_INSERT", "$1,000,000", "$2,000,000")]
    # Suggestions never change the bill: the NOT_FOUND and unresolved instructions are kept as drafted.
    assert [i.find for i in r.instructions if i.id in ("sec2.b#0", "sec2.c#0")] == ["consult the Secretray",
                                                                                    "carry out the alpha program"]
    rerun = run_bill(r.instructions, resolver, resolver.ix)
    pred = {p.identifier: p for p in rerun.predictions}
    assert "$2,000,000" in pred["/us/usc/t98/s101"].text
    assert r.metrics["verified"] == 1 and r.metrics["suggested"] == 2 and r.metrics["calls"] >= 1


@pytest.mark.parametrize("bad, why", [
    (answer("sec2.a#0", [edit("STRIKE_INSERT", find_quote=0, insert_quote=7)]), "does not exist"),
    (answer("sec2.a#0", [edit("STRIKE_INSERT", find_quote=1, insert_quote=0)]), "NOT_FOUND"),
    (answer("sec2.a#0", [edit("STRIKE_INSERT", find_quote=0, insert_quote=1, target="section 999 of title 98, "
                                                                                    "United States Code")]),
     "does not resolve"),
    (answer("sec2.a#0", [edit("STRIKE_INSERT", find_quote=0, insert_quote=1, path=["b"])]), "path labels"),
    (answer("sec2.a#0", [edit("STRIKE", find_quote=-1)]), "needs find"),
    (answer("sec2.a#0", [edit("ADD_END", insert_block=True)]), "no block"),
])
def test_bad_unparsed_proposals_are_rejected_and_escalated(resolver, settings, bad, why):
    fake = FakeProposer(replying({"sec2.a#0": bad}))
    r = go(resolver, settings, fake, draft=HEAD + A)
    (o,) = r.outcomes
    assert o.outcome == "NEEDS_HUMAN" and why in o.detail, o.detail
    # Draft model, a retry with the reason, then the escalation model.
    assert [m for m, _ in fake.calls] == ["draft", "draft", "big"]
    assert "failed the check" in fake.calls[1][1]
    assert [i.op for i in r.instructions] == ["UNPARSED"]          # nothing unverified is applied


def test_invented_text_for_not_found_is_rejected(resolver, settings):
    fake = FakeProposer(replying({"sec2.b#0": answer("sec2.b#0", intended="consult the Secretary of Lorem")}))
    r = go(resolver, settings, fake, draft=HEAD + B)
    (o,) = r.outcomes
    assert o.outcome == "NEEDS_HUMAN" and "does not occur" in o.detail


def test_second_attempt_can_succeed(resolver, settings):
    good = GOOD["sec2.a#0"]
    bad = answer("sec2.a#0", [edit("STRIKE_INSERT", find_quote=1, insert_quote=0)])
    fake = FakeProposer(lambda prompt, model: {"answers": [good if "failed the check" in prompt else bad]})
    r = go(resolver, settings, fake, draft=HEAD + A)
    assert r.outcomes[0].outcome == "VERIFIED" and r.outcomes[0].attempts == 2 and len(fake.calls) == 2


def test_off_and_declined_make_no_calls(resolver, settings, tmp_path):
    fake = FakeProposer(replying(GOOD))
    settings.enabled = False
    r = go(resolver, settings, fake)
    assert not fake.calls and r.off_reason == "model fallback is off"
    assert {o.outcome for o in r.outcomes} == {"NEEDS_HUMAN"}
    settings.enabled = True
    asked = []
    r = go(resolver, settings, fake, confirm=lambda msg: asked.append(msg) or False)
    assert not fake.calls and len(asked) == 1 and "unpublished" in asked[0]
    assert r.off_reason.startswith("the user declined")
    r = go(resolver, settings, fake, confirm=lambda msg: asked.append(msg) or True)
    assert not fake.calls and len(asked) == 1                      # asked once per session


def test_cache_replays_without_calls(resolver, settings):
    fake = FakeProposer(replying(GOOD))
    first = go(resolver, settings, fake)
    n = len(fake.calls)
    second = go(resolver, settings, fake)
    assert len(fake.calls) == n and second.metrics["calls"] == 0 and second.metrics["cached"] == 3
    assert [o.outcome for o in second.outcomes] == [o.outcome for o in first.outcomes]


def test_budget_cap_marks_the_rest_needs_human(resolver, settings):
    settings.max_tokens_per_bill = 1000            # one fake call uses 1200
    fake = FakeProposer(replying(GOOD))
    r = go(resolver, settings, fake)
    assert len(fake.calls) == 1
    assert sum("budget" in o.detail for o in r.outcomes) == 2


def test_identical_shapes_share_one_call(resolver, settings):
    draft = ("SEC. 2. AMENDMENTS.\n" + "".join(
        f"({x}) Section 10{n}(a) of title 98, United States Code, is amended so as to strike “The Board” and put in "
        f"its place “The Lorem Board”.\n" for x, n in (("a", 1), ("b", 2), ("c", 3))))
    table = {f"sec2.{x}#0": answer(f"sec2.{x}#0", [edit("STRIKE_INSERT", find_quote=0, insert_quote=1)])
             for x in "abc"}
    fake = FakeProposer(replying(table))
    r = go(resolver, settings, fake, draft=draft)
    assert len(fake.calls) == 1 and r.metrics["residue"] == 3


def test_log_has_one_line_per_item(resolver, settings):
    go(resolver, settings, FakeProposer(replying(GOOD)))
    lines = [json.loads(x) for x in settings.log_path.read_text().splitlines()]
    assert [x["item"] for x in lines] == ["sec2.a#0", "sec2.b#0", "sec2.c#0"]
    assert {"ts", "bill_hash", "shape_hash", "text", "outcome", "model", "tokens", "verified"} <= set(lines[0])
    assert lines[0]["verified"] and lines[0]["proposal"][0]["replace"] == "$2,000,000"


def test_cannot_tell_is_not_retried(resolver, settings):
    fake = FakeProposer(replying({"sec2.a#0": answer("sec2.a#0", status="cannot_tell")}))
    r = go(resolver, settings, fake, draft=HEAD + A)
    assert len(fake.calls) == 1 and r.outcomes[0].outcome == "NEEDS_HUMAN"
    assert "could not read it either" in r.outcomes[0].detail


D = ("(d) Section 101(b) of title 98, United States Code, is amended so as to put “ or more” after "
     "“$1,000,000”.\n")
D_AFTER = answer("sec2.d#0", [edit("INSERT_AFTER", find_quote=1, insert_quote=0)])


@pytest.mark.parametrize("bad, why", [
    (answer("sec2.d#0", [edit("INSERT_BEFORE", find_quote=1, insert_quote=0)]), "INSERT_BEFORE is not what"),
    (answer("sec2.d#0", [edit("INSERT_AFTER", find_quote=1, insert_quote=0, occurrence="each")]), "'each'"),
])
def test_a_reading_must_match_the_instruction_words(resolver, settings, bad, why):
    """Review of #37: a reading that runs CLEAN is not yet a reading of these words."""
    r = go(resolver, settings, FakeProposer(replying({"sec2.d#0": bad})), draft=HEAD + D)
    o = r.outcomes[0]
    assert o.outcome == "NEEDS_HUMAN" and why in o.detail
    settings.cache_path = settings.cache_path.with_name("fresh.sqlite")     # not the cached bad answer
    r = go(resolver, settings, FakeProposer(replying({"sec2.d#0": D_AFTER})), draft=HEAD + D)
    assert r.outcomes[0].outcome == "VERIFIED"


def test_readings_verified_alone_are_checked_together(resolver, settings):
    """Review of #37: A strikes the words D inserts after, so D fails once A has run."""
    fake = FakeProposer(replying({"sec2.a#0": GOOD["sec2.a#0"], "sec2.d#0": D_AFTER}))
    r = go(resolver, settings, fake, draft=HEAD + A + D)
    out = {o.item_id: o for o in r.outcomes}
    assert out["sec2.a#0"].outcome == "VERIFIED"
    assert out["sec2.d#0"].outcome == "NEEDS_HUMAN" and "withdrawn" in out["sec2.d#0"].detail
    assert not [i for i in r.instructions if i.id.startswith("sec2.d#0~m")]


def test_worse_follows_the_severity_order():
    assert fallback._rank("WARN") < fallback._rank("CONFLICT") < fallback._rank("NOT_EXECUTED")


def test_cache_key_covers_the_system_prompt_and_old_rows_are_asked_again(tmp_path, monkeypatch):
    k1 = fallback.Cache.key("p", "1-1", "m", "medium")
    monkeypatch.setattr(fallback, "SCHEMA_HASH", "other")
    assert fallback.Cache.key("p", "1-1", "m", "medium") != k1
    c = fallback.Cache(tmp_path / "c.sqlite")
    cols = [r[1] for r in c.db.execute("PRAGMA table_info(answers)")]
    c.db.execute(f"INSERT INTO answers ({cols[0]}, {cols[1]}) VALUES (?, ?)", ("k", '{"answers_v0": 1}'))
    assert c.get("k") is None


def test_cached_readings_are_checked_together_even_when_the_user_declines(resolver, settings):
    """Review of #37, round 2: a decline must not skip the joint check on readings replayed from the cache."""
    table = {"sec2.a#0": GOOD["sec2.a#0"], "sec2.d#0": D_AFTER, "sec2.b#0": GOOD["sec2.b#0"]}
    go(resolver, settings, FakeProposer(replying(table)), draft=HEAD + A + D)
    fallback.reset_confirmation()
    fake = FakeProposer(replying(table))
    r = go(resolver, settings, fake, draft=HEAD + A + B + D, confirm=lambda *a: False)
    out = {o.item_id: o for o in r.outcomes}
    assert not fake.calls
    assert out["sec2.a#0"].outcome == "VERIFIED" and out["sec2.a#0"].cached
    assert out["sec2.d#0"].outcome == "NEEDS_HUMAN" and "withdrawn" in out["sec2.d#0"].detail
    assert not [i for i in r.instructions if i.id.startswith("sec2.d#0~m")]
