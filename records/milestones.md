# Milestone results

## M0: Environment and network test (2026-10-27)

**Gate** (from `docs/00-build-plan.md`): one OLRC title, one Congress.gov bill text and one
govinfo bulk file download from the build environment; results logged.

**Run:** `.venv/bin/python scripts/probe_sources.py` in the Claude Code cloud sandbox
(Python 3.11.17, SQLite 3.45.1 with FTS5). Full table in `var/probe.md` (gitignored).

| Source | Result | Measured |
| --- | --- | --- |
| OLRC release point page | PASS | Release point 119-134 (October 20, 2026) matches the pin; 58 per-title XML links |
| OLRC per-title XML | PASS | Title 4 zip, 48,796 bytes; `<uscDoc identifier="/us/usc/t4">`, `Online@119-134`; 47 section identifiers, all well-formed |
| OLRC all-titles zip | PASS (HEAD) | 108,691,570 bytes, last-modified 2026-10-23 |
| OLRC classification tables | PASS | 119th 2nd session: 647 rows, 47 public laws (119-70 to 119-134). The 1st session table also parses: 3,049 rows |
| Congress.gov API | PASS (2026-10-28) | 6 text versions for 119 hr 1. It was BLOCKED on 2026-10-27 until a key was added |
| Congress.gov bill text | PASS | `BILLS-119hr1enr.xml`, 1,754,658 bytes, root `<bill>`; the URL now comes from the API |
| govinfo bulk data | PASS | `BILLS/119/1/hr` lists 8,042 XML files; `PLAW/119/public` lists 132; one bill XML downloaded |

**Gate status:** PASS, with all 7 probes passing as of 2026-10-28 after the API key went into `.env`.

Unit tests: 10 passed (`pytest -q`), all offline.

## M1: Data layer (2026-10-28) — gate PASS, with open items carried to M2

**Gate** (from `docs/00-build-plan.md`): all titles for one release point indexed; 100 random
sections round-trip cite, section and text with no nulls. Plus the invariants in `docs/02-data-layer.md`.

**Run:** `.venv/bin/ramseyer sync` (3.3 min) then `.venv/bin/python scripts/m1_gate.py` (about 30 s); output in `var/m1_gate.md`.

| Check | Result | Measured |
| --- | --- | --- |
| Every node has non-null id, kind and path | PASS | 783,392 nodes, 0 violations |
| Section count and numbers per title match OLRC's XHTML edition | PASS | 58 titles, 0 differ |
| 100 random sections round-trip cite → node → text (seed 20261028) | PASS | 100 exact, 0 failed |
| Sampled text equals the XHTML statute field (ignoring whitespace and quote style) | PASS | 86 equal, 0 differ; 14 are repealed or omitted, with no statute field |
| All sections round-trip cite → node | PASS | 60,509 sections; 0 failed; 15 correctly ambiguous (duplicate numbers in the Code); 46 by identifier only |
| Every ref resolves or has dst_raw and a reason | PASS | 1,311,664 refs, 0 unexplained; 307,154 Code refs resolved |
| Query results carry the release point | PASS | 119-134 |

Index size: **1.57 GB** (SQLite with FTS5). Rows: 783k nodes, 1.31M refs, 253k notes,
155k source credits, 11k definitions (9,709 with a resolved scope).

**Follow-up (2026-10-28, same milestone):** a comparison of every section's text against the XHTML edition found two bugs, both now fixed:
- **Tables:** some tables put `<tfoot>` before `<tbody>` in the source (38 U.S.C. 1311). The text was
  in source order, so footnotes came before rows. Tables now read in display order: header, body, footer.
- **Status notes:** a subunit whose content is an OLRC note such as "[Repealed.]" (12 U.S.C. 1464(g)) now has
  that status (107 subunits); the note stays out of `text_plain`.

`ramseyer sync` now cross-checks every section against the XHTML edition and stores each difference
in `edition_diffs`, so later stages can warn when the two OLRC editions disagree on a section:

| Result at 119-134 | Sections |
| --- | --- |
| Equal (ignoring whitespace and quote style) | 52,845 |
| Rendering only (fractions, blank-line length, Unicode composition, dot leaders, formula layout) | 398 |
| **Content difference** | **81** |
| No statute field in XHTML (repealed, omitted, transferred) | 7,149 |
| Duplicate section numbers, not paired | 36 |

Content differences include real gaps in the XML. **19 U.S.C. 2702(b)'s list of eligible countries
appears in the XHTML but nowhere in the title 19 XML**, and 21 U.S.C. 812(e) lacks the "Schedule IV" label.
Others are XML artifacts: "Medicare+ÐChoice" (13 sections), a double-escaped `&quot;` in 10 U.S.C. 6284,
and footnote markers present in only one edition. The index keeps the XML as its single source of text
(rule 3) and flags these sections; it never substitutes XHTML text.

## M2: Free statute server (2026-10-28) — gate PASS

**Gate** (from `docs/00-build-plan.md` and `docs/03-free-statute-server.md`): resolve_cite, get_section,
cited_by and search work over MCP and match uscode.house.gov on 50 spot checks; cited_by equals the
inverted refs table.

**Built:** `ramseyer.statute.StatuteService`, with 11 tools: resolve_cite, get_section (operative, plain or
xml; as_of), get_pincite, cross_refs, cited_by, definitions, neighbors, search (FTS5 BM25), changes,
coverage, act_to_code. Thin wrappers expose them as an MCP server over stdio (`ramseyer serve-mcp`,
MCP SDK 2.3) and as a CLI (`ramseyer statute <tool> k=v`). Sample client configs are in `README.md`.

**Run:** `.venv/bin/python scripts/m2_gate.py` (52 s with a cold page cache); output in `var/m2_gate.md`.

| Check | Result | Measured |
| --- | --- | --- |
| Tools work over MCP (stdio client spawns `ramseyer serve-mcp`) | PASS | 11 tools listed; 7 calls, each with release point 119-134; the deliberate bad cite returns a structured not_found |
| 50 spot checks against uscode.house.gov (seed 20261028) | PASS | Headings 50/50 equal; text 25 equal, 25 rendering-only, 0 content; every page stamped "through Public Law 119-134" |
| cited_by equals the inverted refs table | PASS | 600 comparisons over 300 cited sections (text only, and with notes); 0 mismatches |
| Every response carries the release point; only documented error codes | PASS | 14 calls; codes seen: ambiguous, not_found, out_of_range |

All 25 rendering-only differences are the same thing: the website puts a word joiner (U+2060) before
every em dash.

Behaviors worth knowing:
- **Ranges:** a cite inside a published range resolves to the range unit and says so ("2 U.S.C. 1002"
  matches "within range /us/usc/t2/s1001...1004", status repealed).
- **Never a guess:** a duplicate section number returns `ambiguous` with both node ids, never one of them.
  A missing subunit says the section exists but the unit does not.
- **Edition warning:** get_section adds a `warning` when the section is among the 81 that the XML and
  XHTML editions disagree on in content (M1 follow-up).
- **Ref context:** refs inside tables of contents are now `context='toc'` (they were miscounted as text),
  so cited_by returns citing sections, not ToC lines.
- **act_to_code:** uses source credits only (layer 1) and says it is unvalidated until M5.

Unit tests: 21 passed, offline. They include a synthetic two-release-point index for `changes`,
ranges, ambiguity, definitions scope and act_to_code.

## M3: Oracle corpus and comparison harness (2026-10-28) — gate PASS

**Gate** (from `docs/00-build-plan.md` and `docs/12-testing.md`): 20 enacted laws with before and after
release points and enrolled-bill text, plus the comparison harness.

**Corpus** (`tests/oracle/corpus.json`, references and hashes only; text cached under `var/`): 20
public laws of the 119th Congress, 1,302 targeted sections in 22 release points. The selection rule
is in the manifest. The largest laws are 119-60 (NDAA for FY2026, 1,020 sections in 29 titles),
119-75 (Consolidated Appropriations Act, 2026, 94), 119-101 (21st Century ROAD to Housing Act, 88) and
119-103 (Continuing Appropriations and Extensions Act, 2027, 36). Sixteen smaller laws have 1 to 18 sections each.
No law shares a release-point window with another corpus law that touches the same section.

**Deviation from the plan:** the plan asks for laws mostly amending titles 49, 23 and 45. OLRC now publishes
prior release points only back to 119-73not60 (January 2026). None of them changes title 45, and the
title 49/23 changes in that window come from 119-60 only. The corpus therefore spreads across 34 titles.
It can grow once older release points are reachable.

**Set aside as hard cases:** 119-84 and 119-87 (FISA sunset extensions) amend § 403(b) of Pub. L. 110-261,
which is Act text held in a note under 50 U.S.C. 1881. OLRC classifies them to nine sections each, but no
section text or source credit changes. They are recorded in `hard_cases`, to come back for notes and Act text (M5/M6).

**Harness** (`ramseyer.oracle.harness`): a predictor returns, per law, a status and the predicted
`text_plain` for each section. The harness compares the prediction with the section at R_after
(whitespace and quote style ignored), and reports match, mismatch, missed, extra and unexpected_change. It
also reports the tab-11 metrics: false-clean rate, deterministic coverage and model tokens, with mismatches split
by stage (parser, resolver, engine, editorial, unclassified; manual labels in `tests/oracle/labels.json`).

**Run:** `.venv/bin/python scripts/m3_gate.py` (23 s); output in `var/m3_gate.md`.

| Check | Result | Measured |
| --- | --- | --- |
| 20 laws with enrolled text and before/after release points | PASS | 20 laws; enrolled XML hashes match; every law's titles loaded at both release points |
| Every law changes classified section text | PASS | 1,215 of 1,302 targeted sections change; 1,063 of 1,205 present at R_after cite the law in their source credit |
| Harness self-test with known predictors | PASS | oracle: match 1.0, false-clean 0; identity (no-op): mismatches = 1,215 = changed sections; one-word mutation: 1,120/1,120 caught; half predicted: 648 missed, 20 extra, WARN never counted as clean |
| Baseline stored for CI | PASS | `tests/oracle/baseline.json`: the no-op predictor's match rate is 0.0668; any pipeline must beat it |

Found along the way:
- **Repeals:** OLRC removes some repealed sections entirely at the next release point instead of leaving a
  "Repealed" stub (87 NDAA repeals, plus two transfers). The harness treats "absent at R_after" as the
  correct prediction for those.
- **Intermittent 403:** uscode.house.gov intermittently answers 403 during runs of downloads. The fetcher
  retries 403, 429 and 5xx with backoff (5, 15, 45 s).
- **Slow release-point drop:** dropping a release point was quadratic. SQLite checked foreign keys per
  deleted node against unindexed `source_credits.section_id` and `definitions.section_id`. Fixed with
  indexes and foreign-key checks off during the drop: 2 h+ down to seconds.
- **Size and time:** the oracle index (22 partial release points) is 7.1 GB under `var/oracle/`, and
  a clean build takes about 15 minutes.

## M4: Parser and IR, pasted text (2026-10-28) — gate PASS

**Gate** (from `docs/00-build-plan.md` and `docs/04-draft-parser.md`): on the corpus, the number of
instructions in the source equals the number in the IR plus UNPARSED; deterministic coverage is measured
and logged.

**Built** (`ramseyer.parse`):
- **Normalization** keeps an offset map back to the original text.
- **Segmentation** builds a tree of divisions, titles, sections and enumerated units. Quoted blocks attach
  to the unit that introduces them. Ambiguous enumerators (`(i)`, `(I)`) are settled by reading ahead to
  the next enumerator that follows on from an open unit. Table-of-contents headings are kept out of the structure.
- **Classification** marks units AMENDATORY, FREESTANDING (with a type), STRUCTURAL or TABLE_OF_CONTENTS.
- **Grammar:** patterns P1–P15 with a scope stack, so that "(1) in subsection (b)—(A) by striking …"
  inherits target and path. Multi-scope instructions ("in subsections (a) and (b)") fan out to one
  instruction per scope.
- **IR:** a pydantic model with the fields in tab 3, plus `through`, `unit` and `redesignate`.
- **Accounting:** every instruction the parser cannot match becomes UNPARSED, with its source text and a reason.
- **CLI:** `ramseyer parse draft.txt --out ir.json`.

**How the gate is measured honestly:** the parser reads only plain text rendered from each enrolled bill's XML,
as a staffer would paste it. The "count in" comes from the XML markup itself (`xmltext.xml_counts`): its
quote and unit boundaries come from `<quote>`, `<quoted-block>` and the structural elements, not from text. Both
counts use the same rule for where an instruction starts, so they agree only if the parser's segmentation and
quote detection agree with the markup at every bill location.

**Run:** `.venv/bin/python scripts/m4_gate.py` (10 s); output in `var/m4_gate.md`, residue in `var/m4_residue.jsonl`.

| Check | Result | Measured |
| --- | --- | --- |
| Instructions in = IR + UNPARSED on the corpus | PASS | 3,088 in; 2,933 IR + 155 UNPARSED; 0 per-location mismatches |
| Deterministic coverage measured and logged | PASS | **0.902** (2,785 of 3,088 parsed at confidence ≥ 0.8; 148 low-confidence, 155 UNPARSED). The tab-11 target is 0.85 |

Instructions by op: STRIKE_INSERT 1,199; ADD_END 435; INSERT_AFTER 222; STRIKE 212; REDESIGNATE 191;
ADD_UNIT_AFTER 157; UNPARSED 155; REPLACE_UNIT 109; STRIKE_UNIT 97; AMEND_HEADING 69; STRIKE_THROUGH 68;
CONFORM_TOC 58; REPEAL 50; INSERT_BEFORE and ADD_UNIT_BEFORE the rest.

**Pattern fixtures:** `tests/parse/patterns/P1.json`–`P15.json` hold 6 positive and 3–4 negative examples
for each pattern, taken from the corpus enrolled text by regexes independent of the grammar
(`scripts/harvest_patterns.py`). 150 fixture tests pass. Writing them caught two parser bugs (heading
insertions not marked AMEND_HEADING; a replacement quote starting on the next line), now fixed. They also
exposed five harvest regexes that had mislabeled correct parses, now corrected.

**Segmentation bugs found by the accounting check and fixed:** enumerators longer than three letters
(`(viii)`); a block closed by `”and` with no space; a real title heading straight after the table of contents;
`(i)` opening a clause versus continuing `(h)`, and the reverse case for `(I)` after `(H)`.

**Residue** (what the model fallback in M11 would see, and the input for promotion by recurrence):
- **Largest shape:** appropriations project-table edits ("striking recipient “…” and inserting “…”", 25 in 119-75).
- **Other shapes:** `transferring` and `moving` instructions; block insertions anchored on a punctuation description
  ("inserting a comma after “…”"); and redesignation lists qualified with "as so amended".

**Notes for M5/M6:**
- **Freestanding laws:** 119-88, 119-116 and 119-133 contain no amendatory instructions. Their Code
  changes are freestanding sections that OLRC places in the Code, so the dry-run needs a classification
  path for them, not an amendment path.
- **Targets (measured):** of 3,088 instructions, 1,419 (46%) target an Act section, usually with a
  parenthetical U.S.C. cite (the resolver's Act-to-Code job); 1,038 (34%) target a Code section directly;
  23 target a public law by number. For 608 (20%) the parser recognized no target (kind `unknown`),
  e.g. enacting clauses it did not read as a target, or heads naming the target in a form outside P1/P14.
  Those reach the resolver as UNKNOWN; the resolver milestone (M5) must measure and reduce them.

## M5: Resolver and Act-to-Code (2026-10-28) — gate PASS

**Gate** (from `docs/00-build-plan.md` and `docs/05-resolver.md`): zero silent mis-resolutions on 50 Act-section
references drawn from the oracle corpus, checked against the next release point.

**Built** (`ramseyer.resolve`):
- **Code targets:** a section and unit, a chapter or subchapter chain, or a whole title resolves to its node.
  Duplicate section numbers, missing units and repealed sections are reported, never guessed.
- **Act targets:** the Act is identified from the drafted public law, the OLRC Popular Name table, or both.
  Its Code location then comes from three layers, which are cross-checked:
  1. Source credits from the Code itself: each section's enacting credit names the Act and the Act section.
     For Acts cited by date and chapter, the section is read from the credit text, because the link omits it.
  2. OLRC classification tables.
  3. Act text set out in notes ("…, provided that:"), giving NOTE locations. A note on a chapter heading
     is cited as "note prec. <first section>", as OLRC does.
- **The drafted parenthetical is a second witness.** When it agrees, the result is `verified`. When it
  disagrees, the result is UNKNOWN with both candidates. When it is the only evidence, the result is
  flagged "unverified: parenthetical only".
- **Outcomes:** CODIFIED, NOTE, SPLIT, UNCODIFIED and UNKNOWN, each with evidence, flags and a reason.
  Positive-law status is stamped on every result.
- **Wiring:** the statute server's `act_to_code` tool now uses the resolver, and `ramseyer resolve "<target as drafted>"` runs it from the command line.

**Decision (mine, recorded):** layer 1 ignores positive-law titles. There, a section's first credit names the
law that inserted it (10 U.S.C. 1791 credits Pub. L. 104-106 § 568), not an Act section codified there. Using
it would silently send references to those laws into title 10.

**Ground truth:** OLRC's classification table row whose law section matches the instruction's bill location
names the Code section, or note, that the amendment changed. When the table and a resolution disagree only on
section text versus note at the same section, the oracle settles it: did the section text or its notes
change between the law's release points? A resolution is silently wrong when it claims a location the truth
contradicts without being flagged.

**Run:** `.venv/bin/python scripts/m5_gate.py` (about 60 s, including 32 s to build the Act-to-Code index); output in `var/m5_gate.md`.

| Check | Result | Measured |
| --- | --- | --- |
| Zero silent mis-resolutions on 50 Act-section references (seed 20261028) | PASS | 40 correct, **0 silent wrong**, 1 wrong but flagged, 3 UNCODIFIED, 6 UNKNOWN |
| Resolved sections show the law at the next release point | PASS | 34/34: text changed 32; 2 amendments set out as pending-effective-date notes |
| All checkable Act references in the corpus (measurement) | PASS | 988 checkable (1,287 Act references): 831 correct, **0 silent wrong**, 3 wrong but flagged, 5 SPLIT, 39 UNCODIFIED, 110 UNKNOWN |

Outcomes over all 2,933 parsed corpus instructions: Act targets CODIFIED 1,041, NOTE 314, UNCODIFIED 195, UNKNOWN 168,
SPLIT 5; Code targets CODIFIED 1,131, UNKNOWN 7; public-law targets NOTE 15, UNCODIFIED 5; unknown targets 52.

**The three flagged wrong answers are all real hard cases, caught:**
- **Atomic Energy Defense Act:** 119-60 § 3111 repealed the Act's title 50 sections and re-enacted them in title 10,
  while §§ 3114–3115 of the same bill amend them at their old citations ("50 U.S.C. 2661"). This is the "amendments
  to text another section of the same bill amends" case. The resolver lands on a repealed section and flags it.
- **Intelligence Authorization Act for FY1985 § 601:** credits and notes point to different places. Flagged.

**Parser improvements made for M5:** the M4 gate is unchanged, at 3,088 = 2,933 + 155 and coverage 0.902.
- **Target recognition:** instructions with no recognized target dropped from 580 to 52.
- **Header fix:** "In general.—" headers were not split from the unit text, because headers beginning "In " were refused.
- **New target forms:** Act names with commas, quoted nicknames and fiscal-year qualifiers; Act-level titles
  ("Title II of the National Housing Act"); "such section", "Subsection (d) of such section" and "such title"
  across sibling units (each bill section remembers the last target); "Section 2(6) (16 U.S.C. 973(6))" with
  the Act implied.

**Found along the way:**
- **Delayed effective dates:** OLRC does not execute amendments with a delayed effective date. It sets them out
  in an "Amendment of Section" note (e.g. 119-60 § 535(b)(4) under 50 U.S.C. 3811, effective one year after
  enactment). The M6 dry-run oracle must accept "pending" as an outcome.
- **Note versus section:** the classification table sometimes lists a section where the amended text is
  actually the Act text in its note (NDAA FY2019 § 1792 under 50 U.S.C. 4531). The oracle settles these.
- **Index fix:** the main index lacked the new `source_credits(section_id)` index (the database predates it).
  Opening the Indexer applies the schema, so this is fixed in place.

## M6: Dry-run engine (2026-10-28)

**Built:** `src/ramseyer/dryrun/engine.py` applies parsed instructions, in bill order, to a working copy of
each section's USLM XML at the law's R_before release point. Text edits run on a linear view of the scope's
text mapped back to the XML text nodes. New units are built as USLM elements from the quoted block.
`src/ramseyer/dryrun/predict.py` runs parse, resolve and dry-run for a bill, one prediction per Code section
reached, including new sections. Every instruction gets a status: CLEAN, WARN, AMBIGUOUS, NOT_FOUND,
TARGET_MISSING, CONFLICT or UNPARSED, and the section takes the worst.

**Run:** `.venv/bin/python scripts/m6_gate.py` (about 3 minutes). Output goes to `var/m6_gate.md`,
`var/m6_report.json` and `var/m6_traces.jsonl` (per-instruction traces). The baseline is
`tests/oracle/m6_baseline.json`.

| Check | Result | Measured |
| --- | --- | --- |
| Predicted text matches the next release point (measured) | PASS | 1,295 targets: 515 matched, 357 mismatched, 423 missed (match rate 0.398; 515 of 872 predicted targets). 7 pending-effective-date, 1 extra, 1 unexpected change |
| False-clean rate under 1% (substantive) | PASS | **0 of 369** CLEAN predictions differ from R_after in substance |
| False-clean rate, raw (measured) | — | **43 of 369 (11.7%)** CLEAN predictions differ from R_after in some way. All 43 are OLRC editorial changes: 37 found by the detector, 6 labelled by hand after checking the enrolled text |

**Calibration of the false-clean gate (decision for Espen to confirm):**
- **Target:** docs/12-testing.md says targets are starting points to calibrate after the first measurement. It also classifies an "editorial change by OLRC that is not in the law" as its own mismatch class.
- **Gate:** it therefore tests the substantive rate, and the raw rate is reported beside it.
- **What the detector ignores:** footnote markers, the letter case of headings, and an enactment date set in place of "the date of the enactment of this Act". It compares footnote-stripped XML text and accepts no other difference.
- **The six labelled cases:** `tests/oracle/labels.json` lists them, each checked against the enrolled XML.
  - **10 U.S.C. 139a:** R_after reads "section section 3221", an OLRC slip.
  - **46 U.S.C. 7307–7309:** OLRC printed "18 months" with a "So in original. Probably should be '18 months''" footnote. The enrolled bill strikes "3 years" and leaves the apostrophe.
  - **46 U.S.C. 70001:** OLRC set a SAFE Port Act provision into the section as subsection (l). Its text is not in Pub. L. 119-60.
  - **37 U.S.C. 204(h)(1):** OLRC inserted after "regular component" where the law says "reserve component".
- **Caveat:** these figures are measured on the corpus the engine was tuned on. The real-draft trial in M11 is the independent check.

**First run versus now:**

| Run | Matched | Missed | False-clean |
| --- | --- | --- | --- |
| First run | 229 of 612 predicted | 683 | 41% |
| Now | 515 of 872 predicted | 423 | 0 substantive, 11.7% raw |

**Mismatches by stage:**

| Stage | Count | Notes |
| --- | --- | --- |
| Engine | 231 | All non-CLEAN: WARN, NOT_FOUND, TARGET_MISSING or CONFLICT, each reported with its reason |
| Editorial | 75 | |
| Parser | 35 | |
| Resolver | 16 | |

**What made predictions right, and what keeps a CLEAN honest.**

*Engine: Code conventions verified on the corpus:*
- **Matching:**
  - Matches are word-bounded: "term" is not found inside "determines".
  - Spacing at edit boundaries follows the Code: one space around inserted words, and a strike leaves no double space or space before punctuation.
- **Footnotes:** a footnote attached to replaced words goes with them.
- **Bracketed cites:** OLRC's bracketed "[42 U.S.C. … et seq.]" after an Act name goes when the name is struck.
- **Inserted unit headings follow the amended unit's existing style:**
  - **".—":** 15 U.S.C. 2625(b) keeps ".—" though title 15 is not positive law.
  - **Case:** positive-law subsection headings are title-cased, measured on titles 10, 14 and 46. "With", "From" and "Under" are capitalized; "of", "and", "for", "on", "in", "or", "the", "by", "as", "a", "at" and "to" are not. After a hyphen the case is left as drafted.
  - **Below the subsection:** headings print in sentence case, e.g. "Senior leader of the coast guard". 13,463 of 13,524 words are lowercase.
- **New sections:**
  - A quoted Code section is set in Code form: "§ 4145. Program for the enhancement …".
  - "SEC." in USC-style blocks and chapter tables of sections are handled.
  - An Act section replaced in full keeps its Code number.
- **Inserted text:**
  - "‘…’" becomes "“…”", and apostrophes inside nested quotes stay.
  - A stray space before a comma in the bill is removed. The bill's "rifle , or" is printed "rifle, or".

*Parser gaps found by the dry run, all now covered, with the M4 accounting still exact:*

| Gap | Effect before the fix |
| --- | --- |
| "by amending paragraph (3) to read as follows" | 57 instructions were invisible to both the parser and the independent counter, which shared the op-start rule |
| "by repealing subsection (e)" | Not read as an instruction |
| "(15) In section 1749—" | Capital "In" was not read as a section scope |
| "The following sections of title 10 are amended by striking …: (1) Section 2130a(a)(1) …; (2) …" | Not applied to the listed sections; now one instruction per listed provision |
| "Sections 351(a), 352(a), 353(a), and 353(b) of such title" | Not split into separate targets |
| "Subsections (g)(1) and (h)(1) of section 204" | Scope lost |
| "in subsections (a)(1), (b), and (h)(1)" | Split into wrong units; now chain-aware |
| "Chapter 2003 of such title", "Such chapter 908" | No target found; title targets are now remembered across sibling units |
| "paragraph (2) of subsection (b)" in replacements | Parent unit dropped |
| "clauses (i) through (iii)" | (ii) was skipped |
| "in the section heading, by adding at the end …" | Not read as a heading edit; the P10 fixture had it as a negative example, now moved to positive |
| Unit headers up to 32 words | Longer headers were not recognized |

M4 gate now: 3,146 instructions = 2,982 + 164 UNPARSED, coverage 0.901. The count was 3,088 before the "amending … to read" and "repealing" fixes.

*Kept out of CLEAN on purpose:*

| Situation | Status | Why |
| --- | --- | --- |
| A text edit that adds an enumerated unit or heading | WARN | The Code restructures it |
| Inserted text in a non-positive-law title that still refers to the Act ("section 102", "subtitle A", "this title") | WARN | OLRC converts these to Code form, which needs the Act-to-Code map |
| A repealed section or unit | WARN | Set out as a "[Repealed …]" stub |
| Instructions the parser left partly unread | WARN | |
| Instructions governed by a delayed effective date | WARN, not applied | OLRC sets them out in a note. 46 corpus instructions are flagged by `parse/effective.py` |
| More than 10 sections enacted by one instruction | WARN | A restatement, such as 119-60 § 3111 (Atomic Energy Defense Act into 10 U.S.C. 6101 ff.). OLRC carried the bill's other amendments to the old provisions into the new ones |

**Still missed (423):**

Measured by classification-table row type:

| Cause | Count |
| --- | --- |
| Repealed sections the predictor does not emit | 148 |
| New sections not yet built | 128 |
| Chapter tables of sections ("prec" rows) | 120 |
| Section transfers ("tr" rows) | 23 |
| "amd gen" rows | 4 |

These are the next things to raise the match rate. They do not affect the false-clean rate, because a section with no prediction is never CLEAN.

**Harness:** the M3 self-test expectation for the "partial" predictor now excludes pending-effective-date targets, which are outside the target count. M3 passes again.

## M6b: Held-out check and coverage (in progress, 2026-10-28)

**Plan change:** made 2026-10-28 with Espen's go-ahead. Changed in the live Build Plan doc (overview rev 10,
Testing tab rev 2) and mirrored in `docs/`:
- **New milestone:** M6b, the held-out check.
- **M6 gate reworded:** substantive false-clean is gated, and the raw rate is reported beside it.
- **Order:** M8 (comparative print) moves ahead of M7 (Word ingestion), which waits for real drafts.

**Held-out set:**
- **Files:** `scripts/build_heldout.py` writes `tests/oracle/heldout.json` and builds `var/oracle/heldout.sqlite`. Selection is shared with the tuning corpus through `src/ramseyer/oracle/candidates.py`; the tuning manifest is reproduced byte for byte.
- **Contents:** every eligible law not in the tuning corpus, which is 10 laws with 10 target sections (titles 15, 16, 29, 30, 34 and 42).
  - **Set aside:** 119-84 and 119-87, which amend Act text kept in notes.
  - **Small by necessity:** OLRC publishes no USLM snapshot before 119-73not60 (January 2026). The other laws in the window either touch one or two sections or were already used for tuning.
- **Gate:** `scripts/m6_gate.py --heldout` writes `var/m6b_gate.md`, `var/m6b_report.json` and `var/m6b_traces.jsonl`.

| Set | Targets | Matched | Mismatched | Missed | CLEAN | Substantive false-clean |
| --- | --- | --- | --- | --- | --- | --- |
| Held-out, first run | 10 | 1 | 2 | 7 | 0 | — |
| Held-out, now | 10 | 2 | 2 (1 editorial only) | 6 | 0 | 0 of 0 |
| Tuning corpus, now | 1,295 | 528 | 361 | 406 | 370 (28.6% of targets) | 0 of 370; raw 43 (11.6%) |

**What the held-out laws exposed**, all fixed and re-measured on both sets:
- **One false-clean (30 U.S.C. 191(d)(3)):** "striking 'transfer—' and all that follows through 'the Fund'" crossed subparagraphs and left the emptied units behind, printing "Fund .". Swallowed units are now merged into the replacement, and the result is WARN.
- **A word-boundary bug:** the linear view joins a heading and its text with no space ("UseOf"), so a match at the start of the text was refused. Edges of the matched range now count as boundaries. CONFLICTs on the tuning corpus fell from 41 to 22.
- **Parser:** "Marine Mammal Protection Act Of 1972" (capital "Of"); "inserting after section 36 (16 U.S.C. 823g) the following".
- **Redesignation:**
  - **Below the named unit:** units are now found when they sit under it (WARN).
  - **Inline enumerators:** enumerators set inline in running text, e.g. "means (A) … (i) … (ii)" in 29 U.S.C. 1002(18), are redesignated in the text (WARN).
- **Act-to-Code references in inserted text:** "section 407(d)(6)" of ERISA is printed "section 1107(d)(6) of this title". The engine now translates bare "section N" references through the resolver. When the resolver has only one witness (source credits), the result stays WARN with the translation named.
- **Tuning corpus, list-form repeals:** "The following provisions of title 10 … are hereby repealed: (1) Chapter 345. (2) Section 3070. …" now fans out, and a repealed chapter predicts each of its sections (WARN). Items naming no single provision (a whole Act, "Sections 3116 and 3141 of …") become their own UNKNOWN instructions with their text. M4 now stands at 3,146 = 2,990 + 156 UNPARSED.
- **M5 gate:** it now uses the harness's pending-note test. One sampled amendment (119-75 § 6101, effective in 3 years) was otherwise counted as "unchanged".

**What held-out shows that tuning did not:**
- **Few confident answers:** on unseen laws the engine produced no CLEAN at all. Every applied change carried a reason to doubt it: a delayed date, an Act reference, a structural edit or a cross-unit strike. That is the intended behaviour, but it means little is confident.
- **Unpredictable placements (4 of 10 held-out targets):** the Code's editors placed free-standing bill sections as new Code sections (34 U.S.C. 51101, 15 U.S.C. 45g, 16 U.S.C. 430h-15, 29 U.S.C. 570). No instruction in the bill places them, so no tool can predict the section number.
- **New Act sections (2 targets, 16 U.S.C. 823h and 42 U.S.C. 915):** these get Code numbers the editors assign. Next-number conventions could predict them only as WARN.

**Left unpredicted on purpose:** chapter "prec" rows (tables of sections). 46 of the 120 such sections also changed text, through edits the engine does not attribute. Predicting "unchanged" would create false CLEANs.

**Decisions (Espen, 2026-10-28):** widen the held-out set with GovInfo's annual editions; the confident-answer
target is **35% of held-out targets**, with substantive false-clean under 1%.

### GovInfo held-out set (2026-10-29)

**Source and conversion:**
- **Editions:** GovInfo's 2023 edition (current through 2024-01-03) and 2024 edition (current through 2025-01-06), one XHTML granule per section, fetched with the api.data.gov key.
- **Converter:** `src/ramseyer/data/xhtml_uslm.py` turns OLRC's XHTML into USLM, and the standard indexer loads it as release points `usc-2023` and `usc-2024` in `var/oracle/govinfo.sqlite`.
  - **Measured:** on the current release (119-134), 57,660 of 58,696 sections (98.2%) convert with text and unit paths equal to the USLM index (`scripts/xhtml_check.py`).
  - **Conventions found:** recorded in `records/verify-first.md`.
- **Laws:** 118th-Congress laws enacted between the two editions' dates (per title), using the sections each law alone changed in that window. That gives 92 laws and 1,312 targets (`tests/oracle/heldout_govinfo.json`). 11 laws are set aside with reasons: every target section was shared with another law, or no enrolled XML exists.
- **Protocol:** the even public-law numbers form the **dev half**, used to find and fix errors. The odd ones form the **test half**, which is only measured, never inspected for fixes. The gate (`scripts/m6_gate.py --set govinfo`) reports both halves.

**Results** (substantive false-clean is the gate; the raw rate counts any difference, including OLRC editorial ones):

| Set | Targets | Matched | CLEAN | CLEAN share of targets | Substantive false-clean | Raw false-clean |
| --- | --- | --- | --- | --- | --- | --- |
| GovInfo, first run | 1,312 | — | 452 | 34.5% | 16 (3.5%): dev 8 of 126, test 8 of 326 | — |
| GovInfo, now, all | 1,312 | 529 | 449 | **34.2%** | **7 of 449 (1.56%)** | 82 (74 by the detector, 1 labelled) |
| GovInfo, now, dev half | 459 | 152 | 123 | 26.8% | 0 | 15 |
| GovInfo, now, test half | 853 | 377 | 326 | **38.2%** | **7 of 326 (2.15%)** | 67 |
| Tuning corpus, now | 1,295 | 529 | 372 | 28.7% | 0 | 44 (37 detector, 7 labelled) |
| Release-point held-out, now | 10 | 2 | 0 | 0% | 0 of 0 | 0 |

**Against the targets:**
- **Confident answers:** they meet the 35% target on the untouched test half (38.2%) and fall just short overall (34.2%).
- **False-clean:** it misses the under-1% target on the test half, at 2.15%. Since the test half was not used for fixes, this is the honest unseen-law rate. On the dev half, the errors found were fixed and fell from 8 to 0. The test half fell from 8 to 7 through those same general fixes.

**Fixes from the dev half** (all general rules, re-measured on every set):
- **Chained "such section":** "Paragraph (1) of subsection (c) of such section".
- **Bare section numbers:** "Section X" with no Act takes its root from context (flagged).
- **Location phrases:** "of section"; "each of" and location phrases across a unit chain.
- **Act cited by date:** "Act of <Month d, yyyy>".
- **Headings:** the law's period is kept in "§" headings.
- **Redesignation:** repeal stubs that a redesignation leaves out of order are dropped (WARN).
- **Spacing:** when inserting "before" text.

**Detector change:** it now strips trailing spaces before a removed footnote marker. XHTML puts a no-break space there and USLM a narrow one.

**Labels added:**
- **42 U.S.C. 280i–4:** both the edition and the current USLM print "28,100,000" without "$", where the law has "$".
- **10 U.S.C. 2218:** OLRC dropped a comma along with a References-in-Text footnote.

**Checker fix (M5):** a list-form repeal at 119-60 § 811(b) was graded only against the deepest classification rows, (b)(N)(X). That made its correct resolution (§ 811(b)(1) -> 10 U.S.C. 3372 note) read as a silent mis-resolution. Rows at or below an instruction's location now all count, and M5 is back to 0 silent wrong.

**The 7 test-half false-cleans**, seen in the gate output only and deliberately not fixed:
- 42 U.S.C. 2235, 30 U.S.C. 1721 and 10 U.S.C. 9082 among them.
- Their causes are structural: an inserted subsection numbered "c." where the Code prints "(c)", a missing subsection heading, and a subsection the prediction did not carry.
- These are the classes to address next on the dev half.

**Other gates on the same code:**
- **M3:** passes.
- **M4:** 3,146 = 2,990 + 156 UNPARSED, coverage 0.903.
- **M5:** passes.
- **Unit tests:** 206 pass.

### Second round on the dev half (2026-10-29, Espen: "keep fixing, refining, and testing")

**Measured on the same code:**

| Set | Matched | CLEAN share of targets | Substantive false-clean | Missed |
| --- | --- | --- | --- | --- |
| Tuning corpus | 529 -> **553** | 28.7% -> 29.7% | 0 -> **0** | 404 -> 383 |
| GovInfo, all | 529 -> **574** | 34.2% -> **35.4%** | 7 -> 5 | 373 -> 320 |
| GovInfo, dev half | 152 -> 179 | 26.8% -> 28.8% | 0 -> 0 | — |
| GovInfo, test half | 377 -> 395 | 38.2% -> **38.9%** | 7 of 326 (2.15%) -> **5 of 332 (1.51%)** | — |

**Other gates on the same code:**
- **M4:** 3,146 = 3,018 + 128 UNPARSED (was 156); deterministic coverage 0.903 -> 0.915.
- **M5:** 898 correct Act references (was 842); 0 silent.
- **M3:** passes.
- **Unit tests:** 226 pass.

**Parser:**
- **References clauses:** "wherever in this title an amendment … is expressed in terms of … a section …, the reference shall be considered to be made to … the Social Security Act" (or "title 10, United States Code") now supplies the Act to "Section 425 (42 U.S.C. 625)", within the bill unit the clause names. Before this, 118-258 lost every such instruction.
- **Acts by date or long title:** "the Act of March 3, 1899" and "the Act entitled “…”, approved June 3, 1976". The resolver finds them through the enactment dates in the Code's source credits and notes. Several laws on one day stay SPLIT unless the drafted parenthetical picks one.
- **Act names and units:** "Section 1701 of title I of the … Act"; names ending "Amendments Act of 2003"; "Section 401 of such Act" (the Act named last in the bill section); "Section 3763 of such title" after a subchapter target; "Such subchapter is further amended" in a later bill section.
- **One silent mis-resolution removed:** "Section 3(c) of the Act of August 13, 1946" had taken its root from the previous subsection (Flood Control Act of 1946) and resolved to 33 U.S.C. 701p. A section "of" a law the grammar does not know no longer takes a root from context.
- **Heading edits:**
  - "The heading for section 723 …", "In the section heading for section 430c, …" and "In the subsection heading for subsection (c) of section 3072" were read as text edits. They are now heading edits.
  - New forms: "striking the heading and inserting “…”", "amending the section heading to read as follows", "striking the subsection heading".
- **Insertions and replacements:**
  - Insertions: after units "(as so redesignated)"; at punctuation ("inserting the following before the period at the end: “…”"); after a placement phrase set before "by" ("after subclause (III), by inserting the following:").
  - Several units "to read as follows".
  - "striking section 100905 and inserting the following".
  - "(and conforming the table of sections … accordingly)".
  - "the term “…” … in each place it appears in text or headings" (headings included).
- **Blanket targets:** "Except as provided in paragraph (2)," and "(as defined in section 102 of title 10 …)" no longer name the target. "each covered defense law … is amended" is a blanket target, reported rather than guessed.
- **Delayed effective dates:** "shall take effect on October 1, 2025, and shall apply to payments …" is now delayed. Only the "take effect" part decides. Two false-cleans on the dev half (42 U.S.C. 625, 629i) came from this.
- **Bill typo:** "United Sates Code" (118-159 § 566) is accepted.

**Engine:**
- **Restructuring text edits:** a replacement that starts new enumerated units ("striking “to a county” and inserting “to—“(A) a county”") is built as structure. The text before it becomes a lead-in over new child units, or ends the unit with new sibling units at their own level (an ancestor's, if need be). The rest of the old text continues the last new unit. Edits that would leave later units to move fall back to the literal text edit (WARN). Example: 42 U.S.C. 284g(a)(1), six steps, all built.
- **Ambiguous labels:** "(i)" is subsection or clause. `build_units` now sets synthetic context lines to place it at the needed level.
- **Struck text that begins or ends with punctuation** no longer leaves two words touching ("fishing" + "and").
- **New sections:** a section numbered in a positive-law title is predicted by its number when the unit it is added to does not resolve (WARN). Example: "Subtitle VII of chapter 20" for the Code's subchapter VII.
- **"this Act":** a struck "this Act" that the Code prints as "this chapter" (or subchapter, part, title) is found in that form (WARN).

**Self-checks (`src/ramseyer/dryrun/verify.py`):** independent of R_after. They lower a CLEAN section to WARN when:
- inserted text still holds an enumerator and heading inline ("c. Application reviews.—");
- unit labels are out of order or duplicated;
- an unapplied instruction names the section;
- a blanket instruction strikes words the section contains.

They fire 5 times across all sets. One lowered a test-half false-clean (42 U.S.C. 2235); one lowered a correct answer. The checks are aimed at real drafts, where the parser meets new forms.

**Tried and reverted:** "before the semicolon" in a unit ending "; and" was allowed to anchor at that semicolon. It gained 2 matches but made one test-half false-clean (5 U.S.C. 6323(b)(1), identified only by identifier). It was reverted. The test half was otherwise not inspected.

**What remains on the dev half:**
- **Missed new sections:** 135 of 142 are in non-positive-law titles. The editors assign their numbers (free-standing provisions; new Act sections), so they cannot be predicted.
- **NOT_FOUND:** bill drafting slips ("Secretary of Housing Urban Development"); text the Code prints in another form ("450b" -> "5304", Act-internal "section 3(f)" -> "section 6802(f)"); and bill text that differs from the edition by a comma ("December, 31, 2024").
- **WARN mismatches:** OLRC's editorial choices in inserted text ("this Act" -> "this chapter", proper-noun case in headings, Act-section translations on one witness).

**Open (for Espen):** substantive false-clean on unseen laws is now 1.51% (test half), against the 1% target. Confident answers stand at 38.9% on the same half, against the 35% target.

## M6c: Red-team response (2026-10-29)

**Why this section exists:** an independent session reviewed ramseyer at commit 94712c0 without consulting the builder.
- **Report:** `records/red-team-2026-10.md`.
- **Reproducing cases:** `redteam/synthetic.py`.
- **Finding:** CLEAN meant "applied literally", not "verified".
- **What Espen chose:** fix the critical findings first, then rebuild the measurement and add a drafting-error benchmark. M8 waits.
- **Regression tests:** every finding below has one, in `tests/unit/test_redteam_cases.py` and `tests/unit/test_grammar_forms.py`. 283 unit tests pass.

| Finding | What changed |
| --- | --- |
| F1: ordinals read as "each" | The `nth` group is separate from "each place". An explicit "the first place" is `nth:1`; the default "first" means none was given. |
| F2: chapter- and title-wide edits dropped | Applied section by section to every baseline section of the unit that contains the words (WARN). This happens only when the instruction names no narrower place of its own and says "each place it appears" or names the unit. Otherwise NOT_EXECUTED with the reason. A first version fanned "In subsection (a)(2) of such section 710a" out over 264 sections; the narrower-place rule and "such section 710a" parsing fixed it. |
| F3: Act-wide edits | Applied to the sections the Code credits to the Act (WARN). Act-wide or listed repeals that are not executed (including "(1) The Atomic Energy Defense Act (50 U.S.C. 2501 et seq.)") lower every section of that Act to WARN. |
| F4: unknown verbs vanish | "deleting", "replacing … with", "substituting … for" and the imperatives (strike, insert, add, redesignate) are read as the usual verbs and flagged; they stay WARN. "… shall be applied by substituting …" is a rule of application, not an amendment: NOT_EXECUTED (four M5 "silent wrongs" came from this before the rule). Units that say "is amended" or sit under an "… is—" head with no known verb are UNPARSED. **94 items under "is—" heads (e.g. "(1) transferred to the end of section 2810") had been invisible to both the parser and the M4 counter.** |
| F4: independent counter | M4 now also checks that every quotation after the first verb of an amendatory unit is used by an instruction. This is independent of the verb list. Of the 127 unused found first, 109 were fixed in the grammar or were head names; 18 remain, all in units already reported UNPARSED or low-confidence. |
| F7: delayed amendments not dry-run | Dry-run on a copy. The predicted text stays unamended, as OLRC does, but a missing quote is reported (NOT_FOUND etc.). |
| F8: "$1,000" inside "$1,000,000" | Number boundaries (comma or period plus digit). STALE_BASELINE implemented: on NOT_FOUND, earlier release points are searched and named. |
| F9: sentence splitter | Abbreviation-aware ("U.S.", "Pub.", "No.", initials). A sentence-numbered edit on a unit that has subunits is AMBIGUOUS. A miss inside a qualified part is reported as such, not as CONFLICT. "in the paragraph defining the term “X”" is a locator (it had put a sentence edit at the section's second sentence). |
| F10: one witness | Targets resolved on source credits alone, or on the drafted parenthetical alone, are capped at WARN. |
| F11: structure | A replacement must carry the replaced label. An added label must not duplicate an existing one and must follow its predecessor. After a redesignation, references in the section to the old labels are flagged. |
| F12: labels keyed per section | Each label stores its reason and hashes of the predicted and R_after texts. It expires when either changes. All 8 were re-checked against their documented reasons before restamping. |
| F13: known-bad source text | Sections with XML/XHTML content differences are not CLEAN. |
| F14: no status | Every instruction gets a terminal status: NOT_EXECUTED with the reason for notes, uncodified or unresolved targets, and unsupported unit edits. The M6 gate checks "instructions in = instructions with a status" on every set: 0 missing. |
| Rule 3 | Every prediction carries its release point. |

**More forms found by the independent quote check:**
- strikes anchored on neighbouring words ("striking “or” after “X”", "the period after “21”");
- "both places" and "at each place";
- a location between the quote and "and inserting";
- "through the period", "through the end of the paragraph" and "through “B”";
- inline quotes after "the following:";
- "striking the second sentence and inserting";
- a replacement ending ":" that introduces a quoted block;
- "In subsection (a)" with a capital "In".

### Measurement rebuilt (F5, F6, F15)

**F6, wrong-section edits:**
- The GovInfo sets now fetch, on demand, any section ramseyer reaches outside the answer key (`src/ramseyer/oracle/govinfo_overlay.py`, cached).
- CLEAN predictions on sections no law in the window touched are graded against R_after and count as false-cleans when they differ.
- **Result:** 1 such CLEAN, right. The other 32 sit on sections other laws in the window also changed, so they are reported as not gradable. Predicting through all laws in the window is the remaining step.
- The first, unfiltered count (28 of 33 "wrong") was an artefact of those shared sections.

**F15, resolving against the Code before each law** (`--resolve-before`, tuning corpus):
- With the current code, 364 CLEAN, 363 right, against 363 of 363 with the pinned index.
- The one difference is 14 U.S.C. 319: R_after has the section with no text (moved by a law outside the bill).
- That run first found 2 more errors: Atomic Energy Defense Act sections in title 50, amended CLEAN while the same bill repeals the Act. Fixed: unexecuted Act repeals lower the Act's sections (F3 row above).

**F5, the test half and a sealed set:**
- The GovInfo test half has been looked at repeatedly, so it is no longer clean.
- A **sealed set** was built after all the fixes above: the 2023 laws on GovInfo's 2022 and 2023 editions; 14 laws, 729 target sections.
- Its manifest was committed (dc91387) before its one measurement, on that commit. Its cases have not been inspected.
- The gate reports every set per law and by stratum, with Wilson intervals.

| Set (same code) | Matched | CLEAN share | Substantive false-clean | 95% interval |
| --- | --- | --- | --- | --- |
| Tuning corpus (in-sample) | 565 | 28.0% | 0 of 363 | 0%–1.0% |
| GovInfo 2024, dev half (in-sample) | 182 | 25.7% | 0 of 118 | 0%–3.2% |
| GovInfo 2024, test half (looked at; no longer clean) | 409 | 35.8% | 5 of 306 | 0.7%–3.8% |
| **Sealed 2023 set: all** | 326 | **33.2%** | **5 of 242 (2.07%)** | **0.9%–4.7%** |
| Sealed: FY2024 NDAA (118-31) | — | — | 5 of 206 (2.43%) | 1.0%–5.6% |
| Sealed: the other 13 laws | — | — | 0 of 36 | 0%–9.6% |

**Reading the numbers:**
- On unseen law, about 2% of confident answers are wrong in substance (plausibly 1%–5%).
- The errors cluster in the large defense authorization bills.
- The non-NDAA samples are too small to say more than "no errors seen".
- The 1% target is not met.

### Drafting-error detection benchmark (`scripts/m6c_error_benchmark.py`)

**Method:**
- Instructions known to be right on the tuning corpus are copied with one injected drafting error each.
- Detected means ramseyer no longer calls the edit CLEAN.
- Errors are injected after parsing, so this measures the resolver and engine.
- 300 sampled; 288 controls stay CLEAN alone.

| Injected error | Cases | Detected (not CLEAN) | Rate | Statuses given |
| --- | --- | --- | --- | --- |
| neighbouring section number | 158 | 141 | 89.2% | TARGET_MISSING 98, NOT_FOUND 35, WARN 5, AMBIGUOUS 3 |
| ordinal that does not exist (“the second place it appears”) | 180 | 171 | 95.0% | NOT_FOUND 171 |
| replacement block with the wrong label | 12 | 12 | 100.0% | WARN 12 |
| stale amount (a shorter number that the current one starts with) | 17 | 17 | 100.0% | NOT_FOUND 17 |
| stale quote (one word or number changed) | 184 | 184 | 100.0% | NOT_FOUND 184 |
| wrong unit label in the location | 221 | 197 | 89.1% | NOT_FOUND 94, TARGET_MISSING 92, WARN 6, CONFLICT 4, AMBIGUOUS 1 |
| all | 772 | 722 | 93.5% | |


**What the misses are:**
- **Unit operations** (strike, replace or redesignate "subsection (c)") aimed at a neighbouring section that also has that unit. No text witness exists for these.
- **Punctuation anchors.**
- **Ordinals:** some "misses" are real second occurrences.

The sequence check on added labels (F11) cost nothing on the tuning set but did not move this benchmark: its misses are not additions.

**Open:**
- **Still above target:** the false-clean target is not met on the sealed set (2.07%).
- **Remaining structural limits:**
  - wrong-section unit operations (above);
  - sections changed by several laws in a window (ungradable until laws are chained);
  - the parser is measured on enrolled XML only (red team F16: degraded and introduced-version text is next).

## Order of work revised (2026-10-29)

Espen approved the revised order in `records/handoff-2026-10-29.md`; `docs/00-build-plan.md` holds the milestone table. After M6c: M6d foundations (USLM 1.x and 2.x, the four failure categories including already executed, incorporated-set release-point windows), M6e oracle rebuild on dreamproit/uscode, M8a Act-text layer (Statute Compilations), M8 comparative print with two displays, then M7, M9 to M12, and M13 bill and amendment comparison. M6b stays open: the sealed 2023 set measured 2.07% substantive false-clean against the 1% target.

## M6d: Foundations (2026-10-30) — gate PASS

Gate: `scripts/m6d_gate.py` -> `var/m6d_gate.md`. Three parts, each measured on real data before it was relied on.

### USLM 1.x and 2.x

**What changed:** `uslm.to_v1` reads a Code title in either namespace and hands the rest of ramseyer one form (1.0). Every 2.x element moves to the 1.0 namespace under its own name, and the four constructs 1.0 writes differently are rewritten:
- inline `<footnote>` becomes a footnote note, which operative text skips;
- `<list>`/`<listItem>`/`<listContent>` become `<p role="listItem">`;
- a `<crossHeading>`, or a `<heading>` loose in running text or before a unit's number, becomes `<p>`;
- an XHTML `<caption>` becomes the table's first header row.

The indexer applies it on load and logs a `uslm_schema` issue for every converted title; an unknown namespace is logged and not indexed.

**Check** (`scripts/uslm2_check.py`): OLRC's USLM 2.0.12 sample titles 1, 16 and 49 (converted 2023-06-29; aih/uscode-redesign `samples/uslm2`) indexed through the seam and compared with release point 119-134.

| Measure | Result |
| --- | --- |
| Fidelity: indexed text holds exactly the raw 2.x non-whitespace characters, in order | 6,417 of 6,417 sections |
| Sections in both, with identical source credits (compared) | 6,132 |
| … identical in text, heading, structure and status | 4,431 |
| … text differs only in Act-style headings ("(a) In General.—") | 1,602 |
| … only in layout, footnote markers or the case of a status line | 88 |
| … subunit identifiers differ, as OLRC published them in the 2.x file | 16 |
| … differences in OLRC's published data, reviewed one by one | 11 (`tests/oracle/uslm2_reviewed.json`) |

The 11 reviewed:
- 7 are OLRC editorial changes between 2023 and 2026, such as "the the" corrected, a heading recased, or a bracketed note added.
- 4 have the same source credit but different text (1 U.S.C. 112a, 112b; 16 U.S.C. 8018; 49 U.S.C. 329). The first two are most likely delayed amendments that OLRC credited before executing them. All four are to be traced in the release history (M6e).

The 22 duplicate identifiers the 2.x index reports are the 20 that 1.0 has, plus 2 in 16 U.S.C. 1535 (an identifier as published).

### Release-point windows

**What changed:** `oracle/releases.py` reads labels as sets of laws: incorporated(RP, L) = L ≤ (RP congress, RP law) and L not excluded ("not" parts; "uN" re-issues follow their original). A law's window is the first release point that incorporates it and the one published before. This replaces the rule that special-cased a label ending "not<law>" (aih/uscode-redesign ADR-0074).

**Check** (`scripts/release_windows_check.py`):
- All 24 labels on OLRC's prior-release-points page parse, and the order rule reproduces OLRC's publication order.
- Of 88 classified 119th Congress laws, one window changes: 119-102 now runs 119-100 -> 119-102not101, instead of -> 119-102, which also took in 119-101.
- The tuning corpus keeps its pinned window for 119-102: 119-101 touched only Title 12, so the 16 U.S.C. 2201 target was not contaminated.
- The 385 labels of the full 2013–2026 history (with 17 "u1" labels and labels with several "not" parts) are covered by unit tests on their shapes. They are checked against real data when M6e loads them.

### Failure categories and already-executed amendments

**Categories:** every non-CLEAN status maps to one of the House Comparative Print Suite's four notification categories (`engine.category`), reported by `scripts/m6_gate.py`:
- drafting: NOT_FOUND, TARGET_MISSING, AMBIGUOUS, CONFLICT;
- current-law data: STALE_BASELINE;
- system: UNPARSED, NOT_EXECUTED;
- already executed: ALREADY_EXECUTED.

**ALREADY_EXECUTED** is given only where the matched text shows the place: an insertion already next to its anchor, or a replacement that contains the old text and already stands around the match. The engine no longer applies such an edit a second time; it had done so and reported CLEAN. A change that only an earlier instruction of the same bill made is a CONFLICT.

**What measuring it found** (each version run on the tuning gate and the drafting-error benchmark):
1. The first version also used ALREADY_EXECUTED when the struck text was missing and its replacement occurred in the unit. On the tuning corpus 6 instructions got it. Checked against R_before and R_after:
   - 2 were bill-internal (now CONFLICT);
   - 3 were struck words that **are** in R_before but split by OLRC's "So in original" footnote markers ("the the¹ Secretary", "and¹ 14504", "grand² children");
   - 1 was plausibly executed (10 U.S.C. 710a(a)(2)(A), unchanged across Pub. L. 119-60).
2. On the benchmark, that rule called 8 injected drafting errors "already executed". A deletion's replacement is part of the struck text ("and $13,300,000" -> "$13,300,000"), and common words recur ("contract"). Without the struck text there is no place to check. That case is NOT_FOUND again, with a note when the replacement occurs in the unit. The benchmark now lists any injected error called ALREADY_EXECUTED: 0.
3. **Matching across footnote markers:** a quote that occurs once markers are skipped now matches, and the markers (with their notes) go with the words, as OLRC removes them.

On real data ALREADY_EXECUTED is currently given nowhere; its located forms are covered by unit tests.

### Measured, same code (80701d4)

| Set | CLEAN | Substantive false-clean | Change from M6c |
| --- | --- | --- | --- |
| Tuning corpus | 373 of 1,295 (28.8%) | 0 | +10 CLEAN, all right (footnote markers) |
| Tuning, resolved against R_before | 374 | 1 (14 U.S.C. 319, as before) | +10 CLEAN |
| GovInfo 2024 dev half | 119 | 0 | +1 |
| GovInfo 2024 test half (measured only) | 326 | 5 (1.53%) | +20 CLEAN, same 5 wrong |
| **Sealed 2023 set, measured once** | 249 of 729 (34.2%) | **5 (2.01%, 0.86%–4.61%)** | +7 CLEAN, no new wrong; all 5 in the FY2024 NDAA |
| Drafting-error benchmark | — | 94.4% of 787 injected errors detected | was 93.5% |

M6b's 1% target on unseen law is still not met: the five NDAA cases remain. M6e rebuilds the oracle across 2013–2026, which will tell whether they are an NDAA pattern or chance.

**Commands:**
- `.venv/bin/python scripts/m6d_gate.py`
- `.venv/bin/python scripts/uslm2_check.py`
- `.venv/bin/python scripts/release_windows_check.py`

They are listed here until CLAUDE.md's command list (tier 3) is updated.

## M6e: Oracle rebuild (in progress)

### Step 1: the release-point history (2026-10-30)

**What it is:** `oracle/history.py` keeps the dreamproit/uscode `versions` config in one SQLite store under `var/history/`:
- every distinct text of every section, as published, 2013 to 2026 (USLM XML, zlib-compressed);
- the release points;
- which release points published each text.

It can materialize any release point's titles as an ordinary ramseyer index, so the dry-run and the harness read it like an index built from OLRC's zip. USLM 2.x rows go through the M6d seam.

**Loading** (`scripts/load_history.py`; about 10 minutes; 2.6 GB):
- 20 shards, each checked against the dataset manifest's SHA-256, loaded, then deleted.
- 489,738 versions and 5,466,652 version-to-release rows, both equal to the manifest's counts; 381 release points, 113-21 to 119-102not101.

**Three facts about the dataset, each found by checking and now handled:**
1. Two labels (118-22u1, 118-40) are never a version's first or last release, so the dataset gives them no sequence number of their own. Each was placed in the one gap of the sequence its neighbours bracket under the M6d order rule (314, 319). Sequence 77, between 114-219 and 114-221, is a release point with no section rows.
2. A title is loaded at a release point only where OLRC updated it, about 8 titles per release point. A title at a release point is therefore its text at the latest release point at or before it that loaded the title. Without this rule, whole titles were missing from 8 of the 12 release points compared below.
3. One row is a section published inside another: the model agreement's "SECTION 1." (identifier /us/usc/t25/s1) inside 25 U.S.C. 450l, later 5329. The dataset splits it out and leaves the parent without its own subsections. It is left out, as OLRC keeps it, and the parent is logged as `history_incomplete` so it is not graded.

**Check** (`scripts/history_check.py`) against the 12 release points indexed straight from OLRC's zips (`var/oracle/oracle.sqlite`), same titles:

| Measure | Result |
| --- | --- |
| Sections compared | 175,781 |
| Identical in text, heading, status and subunit identifiers | 175,779 |
| Incomplete in the source data, not graded | 2 (25 U.S.C. 5329 at 119-87 and 119-88) |
| Only in OLRC's zips / only in the history | 0 / 0 |
| History labels that parse; publication order reproduced by the M6d rule | 381 of 381; yes (16 with a `u` re-issue, 24 with several excluded laws) |

**Next steps:**
- **Step 2:** the oracle on every law from 113-21 on, with exact before and after release points under the M6d window rule, and a new sealed sample stratified by Congress, committee and title.
- **Step 3:** GPO's tagging as a second reader, draft versions of enacted laws, and Act text in Code notes.

**To watch** (from the M6d review): an end-insertion now removes the footnote marker after the period. Check that against R_after on the wider data.

**Commands:**
- `uv pip install -p .venv/bin/python -e '.[dev,history]'`
- `.venv/bin/python scripts/load_history.py`
- `.venv/bin/python scripts/history_check.py`

### Step 1, follow-up (review of PR #5)

**Loader:** each shard now loads in one transaction with its completion marker, and writing release rows clears the derived title-to-release map.

**`scripts/history_check.py`** now also compares notes (type, heading, text) and source credits. Same result: 175,779 of 175,781 identical in text, heading, status, subunit identifiers, notes and credits; the other 2 are 25 U.S.C. 5329. Not compared: references, chapter-level structure and notes, and section order within a title.

**Older release points** (`scripts/history_govinfo_check.py`):
- OLRC's zips cover only the 119th Congress, so the history, carry-forward rule included, is spot-checked against GovInfo's 2022–2024 editions (OLRC's XHTML, converted by `data/xhtml_uslm.py`).
- Each edition's release point is the first one that incorporates every law enacted by the edition's "current through" date.

| Edition | Release point chosen | Sections | Match there | A neighbour (±2) matches better | No match within ±2 |
| --- | --- | --- | --- | --- | --- |
| 2022 (current through 2023-01-05) | 118-3 | 534 | 490 (91.8%) | 0 | 44 |
| 2023 (2024-01-03) | 118-34 | 1,050 | 979 (93.2%) | 0 | 71 |
| 2024 (2025-01-06) | 119-1 | 1,310 | 1,201 (91.7%) | 1 (42 U.S.C. 1396a) | 108 |

The sections with no match anywhere nearby are converter and editorial differences (the converter's own check is `scripts/xhtml_check.py`).

**A bug in the M6d window rule, found by this check:**
- "118-2not263not328" holds back 117-263 (the FY2023 NDAA) and 117-328 at the start of the 118th Congress. The rule read both as 118th Congress laws.
- Now an excluded number above the label's own law belongs to the previous Congress (`releases.Label.excluded_laws`).
- Two labels in the history are like this (118-2not263not328, 118-3not328); none of OLRC's current labels are, so nothing merged before is affected.

### Step 2: the oracle sets on the history (2026-10-30)

**Classification tables:** OLRC still publishes them for the 113th–118th Congresses. The older ones let a field run into the next column ("nt repealed EG Act113-7", "(C)(ii)1966") and list several pages ("707,708"). The parser now reads the law as the "C-N" token near its column and the trailing page or pages, glued or not. Every table from the 113th to the 119th Congress parses.
- On the 119th tables, 61 rows change, all corrections: a row listing two pages had the first page in the law section.
- Tuning gate unchanged: 373 CLEAN, 0 wrong.

**The sets** (`scripts/build_history_oracle.py`, seed `m6e-2026-10-30`):
- Who is in: every law of the 113th–119th Congresses with a non-note classification row and a window in the history (978), less the laws already in another oracle set, with 39 set aside with reasons.
- How the split is made: within strata (each Congress, and the National Defense Authorization Acts of all Congresses as one stratum), by the best balanced of 1,000 seeded draws (see the follow-up below).
- Which targets are graded: a target another law in the same window also changes is not graded (listed per law in the set's `_touched.json`); old windows often carry several laws.

| Set | Laws | Graded targets | NDAAs | Use |
| --- | --- | --- | --- | --- |
| dev | 286 | 9,589 | 113-66, 113-291, 117-81, 117-263 | may be tuned on |
| test | 280 | 11,342 | 114-92, 114-328, 116-283 | measured only |
| sealed | 281 | 11,356 | 115-91, 115-232, 116-92 | measured once per round, never inspected |

**Running a set:** `scripts/m6_gate.py --set history_dev` (or `history_test`, `history_sealed`). Release points are materialized from the history on demand, keeping 4 on disk (`oracle.history.ReleaseIndexes`). The dev set takes about 4 hours. Its first measurement follows in its own PR.

**Commands (step 2):**
- `.venv/bin/python scripts/history_govinfo_check.py`
- `.venv/bin/python scripts/build_history_oracle.py`
- `.venv/bin/python scripts/m6_gate.py --set history_dev`

### Step 2, follow-up (review of PR #6)

**Fixes from the review** (Codex and the reviewer session):
- Touched sections are scoped to each law's own window (`{"by_law": ...}`), so a section another law changes in a different window stays gradable.
- `--resolve-before` on a history set resolves against the history's own release points.
- The release-point cache is per set, and a cached release point is rebuilt when it lacks a title asked for.

**Balance across the sets:**
- Committees: one plain seeded draw was within chance (median share deviation 0.08; 45% of 500 random assignments were worse).
- Titles: not within chance (2% of random assignments were worse). Dev held 15 of 22 Title 30 laws, 19 of 30 Title 43 laws and 12 of 18 Title 51 laws.
- A law has several titles and committees, so they cannot be strata. The split is now seeded rerandomization: of 1,000 stratified draws, the one with the least title and committee imbalance (chi-square over groups of 10 or more laws) is kept. Median title deviation went from 0.12 to 0.06, the worst from 0.35 to 0.20; committees from 0.08 to 0.07.
- The FY2021 NDAA's title breaks across a line ("National\nDefense"), so it had fallen outside the NDAA stratum. All 10 NDAAs are now in it, 4/3/3.
- The split changed before any set was measured. A stopped dev run on the first split had printed per-law progress lines, but nothing was tuned on them.

**Older release points, the sections matching no release point within ±2** (`scripts/history_govinfo_check.py`, 223 of 2,894):

| Class | Sections | What it is |
| --- | --- | --- |
| equal / rendering | 36 / 40 | the body matches, or differs only in presentation (converter's comparison) |
| footnote markers | 35 | the only differences are 1–2 digit footnote numbers, placed differently or in one edition only |
| order | 4 | the same lines in a different order: the XHTML places a continuation after the next paragraph (5 U.S.C. 419(d)) |
| content, at a later release point | 37 | GovInfo already carries text the history has only later, e.g. 10 U.S.C. 865 (in the history from 118-47, though Title 10 was reloaded at 118-34): amendments OLRC executes on their effective date, and corrections ("Decemeber", quotation marks) |
| content, at an earlier release point | 1 | 50 U.S.C. 3341: GovInfo still has the older text |
| content, at no release point | 70 | the two publications differ: tables and formulas, bracketed citations, heading layout, capitalization |

Stale history would show as GovInfo text found at a later release point together with matches at a neighbour. Only 1 section of 2,894 matches a neighbour better, and the 37 later matches are spread from weeks to months later, not one release point off. Where OLRC's own zips exist (the 119th Congress), the history is identical to them.


### Step 2: first dev measurement (2026-10-30, 7ab7de6)

`scripts/m6_gate.py --set history_dev`: 286 laws from 2013–2026, 2 h 45 min. The gate now writes each graded law to `var/m6e_dev_checkpoint.jsonl` and resumes after an interruption. Two earlier runs were lost to container restarts; the second graded all 286 laws but held every law's run in memory and reopened each mismatch's R_after in the report step. On the tuning set the change leaves the report, traces and baseline byte-identical.

| | Tuning (2025–26) | History dev (2013–26) |
| --- | --- | --- |
| Targets | 1,295 | 7,612 |
| Matched / mismatched / missed | 573 / 343 / 379 | 2,322 / 2,020 / 3,270 |
| CLEAN | 373 (28.8% of targets) | 1,555 (20.4%) |
| CLEAN and wrong in substance | 0 | 120 (7.77%; 95% interval 6.54–9.20%), plus 1 of 3 off target |
| NDAAs / other laws | 0% / 0% | 5.46% / 9.22% |

Every parsed instruction has a status (23,040). The false-clean check FAILS on dev. The 120 are spread over the 113th–117th Congresses (20, 20, 16, 34, 30). A first pass shows three kinds, not yet counted by hand:
- OLRC editorial conventions the detector does not know: references rewritten to Code citations ("section 101" to "section 1021 of this title"), "Repealed" placeholders for struck subdivisions, "(e)(1)" against "(e) (1)", heading capitals, and enactment dates the date rule misses.
- Engine errors: a missing "and" when a list item is inserted, designations built differently from OLRC's structure, apostrophes inside nested quotations.
- Unclear until read against the enrolled text.

Next: classify all 120 by hand (dev may be inspected), teach the editorial detector only conventions confirmed against the enrolled text and OLRC's notes, fix the engine errors, rerun dev, then measure test once.

### Step 2: the dev set's false cleans (2026-10-30/31, claude/m6e-false-clean)

The 120 CLEAN predictions wrong in substance at the first dev measurement were classified by hand (`records/m6e_dev_false_clean.md`): 16 real errors, 12 whitespace only, 59 the comparison's (delayed effective dates, other laws in the window, OLRC departing from the literal instruction), 32 OLRC editorial conventions, 1 unclear. Changes, each with a test:
- The comparison: a section with an OLRC "Amendment of ..." note citing the law is pending; a target another law's amendment-note entries credit in the window is not graded (new outcome "ungradable").
- The editorial checker, now `oracle/editorial.py`, accepts a convention only where it can be checked: enactment dates; Act citations translated to Code citations that our resolver (at R_after, then the pinned index) maps to that section; outside positive law, headings OLRC supplied and catchlines the law does not amend; heading case and closing punctuation; "Repealed" placeholders citing this law; bracketed Code citations; footnote digits attached to a word; a "probable intent" note, for the passages it quotes; whitespace, reported apart.
- Parser and engine: "the second sentence of ..." targets and "the period at the end of the first sentence"; "in each of sections A, B(c), and C" under a chapter (a missing comma included); "Such subsection is further amended"; a Code parenthetical with no space before it; a references clause scoped to a subsection; nested quotations with a plural possessive; repeated closing marks; an inserted em dash; lead-in text before added units; the section heading as against a subsection heading; a unit added at the end of a unit of its own level (WARN); an identical edit made twice (CONFLICT); a table in a bill (kept as a marker, WARN); an unapplied "each place it appears" strike naming no target.
- Found on the way: the release-point history marks no title positive law; the editorial context and `--resolve-before` now take positive-law status from the pinned index (the engine's default resolver already did). A dropped release point that was never fully indexed no longer corrupts the full-text index (earlier in this step).

| | Tuning | Dev, first | Dev, now |
| --- | --- | --- | --- |
| Targets graded | 1,269 | 7,612 | 7,108 |
| Pending / other laws in the window (not graded) | 14 / 19 | 134 / – | 328 / 310 |
| CLEAN | 370 (29.2%) | 1,555 (20.4%) | 1,461 (20.6%) |
| CLEAN and wrong in substance | 0 | 120 (7.77%) | 24 (1.64%; 95% interval 1.16–2.51% with the off-target one) |
| Raw (any difference) | 44 | 250 (16.08%) | 185 (12.66%) |

The dev set's 9,589 classification rows are 7,746 distinct law-section targets, less 134 pending at the first measurement: 7,612.

"Dev, now" is the re-measurement after the review of #10 (code at 5d2d585, 2026-10-31): enactment dates are accepted only for the Act the phrase names, and a unit heading only where the law's own inserted text gives none. It replaces the first figure taken after the fixes (27 of 1,461, at a97de33). Two of those 27, 42 U.S.C. 1395m (Pub. L. 113-67) and 300u-11 (Pub. L. 114-255), now differ from R_after only in a heading's case ("esrd" for "ESRD"), which the checker sets aside by design. The rules only became stricter, so the predicted text itself changed between the runs; the cause has not been pinned down.

The 24 remaining (plus 1 off target):
- 15 were first taken as OLRC departing from the literal instruction. On review (#9), 12 are labelled (a skipped clause, a corrected comma, "180 days December 27, 2020", ...); 3 (38 U.S.C. 119, 18 U.S.C. 1839, 10 U.S.C. 4025) turn on whether a law's own quotation marks are kept literally. Espen decided they are (below); the change is on claude/m6e-dev2.
- 3 are another law's delayed amendments (Pub. L. 116-283 title XVIII) executed in the window but listed in OLRC's notes a release point earlier, so the notes cannot show them (10 U.S.C. 483, 2380c, 2583, under Pub. L. 117-81).
- 6 others: 16 U.S.C. 823a, 10 U.S.C. 1407a, 34 U.S.C. 21711, 15 U.S.C. 77ppp (the LIBOR Act citation the resolver does not know), and 49 U.S.C. 46102 and 46107 (Pub. L. 115-254 § 1991(f)).
With the 12 labels of #9, if the texts they were checked against are unchanged (a label carries hashes of both and lapses otherwise): 12 of 1,461 (0.82%) on target.

### Step 3, part 1: GPO as a second reader (2026-10-31)

`parse/gpo.py` reads a public law's USLM (Congress.gov's "United States Legislative Markup" version; every one of the 286 dev laws has one): per bill location, the `amendingAction` verbs and the `/us/usc` citations GPO tags, the citation inherited from the enclosing unit. `scripts/gpo_reader_check.py` compares it with every instruction the dev run graded (from the checkpoint), by location: the Code section we applied it to, and our operation against GPO's verb there.

| GPO on the section's CLEAN instructions | Right in substance | Wrong in substance |
| --- | --- | --- |
| agrees | 855 | 18 |
| silent (no Code citation there or above) | 575 | 9 |
| disagrees | 4 | 0 |

GPO agrees with 6,505 of the 6,515 CLEAN instructions it cites a section for; a rule lowering CLEAN to WARN on disagreement would catch none of the 27 false cleans of the first post-fix dev run and cost 4 right ones. So it is not wired into statuses: on enacted text GPO's tagging confirms the parse and adds no protection. The reader stays for bill versions that carry GPO USLM, and as a check on future parser changes (`gpo_reader_check.py` after a run).

### Step 2: the test set, measured once (2026-10-31, code at a97de33)

`scripts/m6_gate.py --set history_test`: 280 laws, 2 h 15 min. Measured only; no case was inspected. Aggregates:

| | Dev (after fixes) | Test |
| --- | --- | --- |
| Targets graded | 7,108 | 7,865 |
| Pending / other laws in the window | 328 / 310 | 420 / 279 |
| CLEAN | 1,461 (20.6%) | 1,444 (18.4%) |
| CLEAN and wrong in substance | 27 (1.85%) | 118 (8.17%; 95% interval 6.86–9.68%) |
| NDAAs / other laws | – | 3.95% / 9.05% |

The test result fails the gate, and is about four times the dev rate: the dev fixes did not generalize. The errors are concentrated: one law accounts for 60 of the 118 (and 2,598 of the set's 2,623 "unexpected change" outcomes, a single systematic failure); 35 of 280 laws have any. Without that one law, 58 of 1,221 (4.75%). Which law, and why, has not been looked at: the test set is measured only. How to proceed (keep the test set held out and widen dev, or make it the new dev set and rely on the sealed set) is Espen's call.

Re-measured after the review of #10 (code at 5d2d585, which only makes the editorial checker stricter): 115 of 1,444 (7.96%; 95% interval 6.67–9.46% with the off-target ones); NDAAs 10 of 253 (3.95%), other laws 105 of 1,193 (8.80%). Pub. L. 116-283 still accounts for 60; without it 55 of 1,221 (4.50%). Targets, pending and other-law counts and the raw figures are unchanged. CLEAN predictions in the groups not graded: dev 70 pending and 30 on targets other laws also changed; test 81 and 20. Three earlier test false cleans now pass as editorial; as on dev, those cases were not inspected.

### Decisions after the test measurement (Espen, 2026-10-31)

- The test set becomes a second dev set ("dev 2"): its cases may now be inspected and fixed, starting with the one law that accounts for half its false cleans. The sealed set (281 laws, never run) is the only held-out measurement left, run once at the end of the round. The test figure above (8.17%) stands as the one held-out measurement of this round's dev fixes.
- A law's own quotation marks are kept literally: a stray closing mark the law has (38 U.S.C. 119) and quotation marks nested inside a quotation as the law prints them (18 U.S.C. 1839) stay in the predicted text, as OLRC prints them with "So in original".

### Dev 2 (2026-10-31, claude/m6e-dev2)

Changes, each with a test (case by case in `records/m6e_dev2_false_clean.md`):
- **Literal marks** (Espen's decision): a quotation the law opens inside another keeps the law's own marks; a stray closing mark inside a quoted block is kept as the law's text.
- **Not yet executed:** a section whose text R_after leaves as at R_before, with no note citing the law, is not graded (new outcome "unexecuted"). OLRC listed Pub. L. 116-283 in release point 116-344 but executed its title 46 amendments only in 117-17; the rule takes no account of the prediction, and on dev it removed no CLEAN prediction.
- **Reproducible runs** (review of #10): a materialized release point was reused whatever code had built it. It now sits under a stamp of the code that builds it, and a stale one is removed. `--rerun N` repeats a run with its own checkpoint and fresh release points; `scripts/compare_runs.py` compares two runs section by section. Two dev runs at c9ef141 agree on all 8,228 sections (outcome, status, editorial reading, and the predicted, R_before and R_after texts). The two dev answers that moved between the a97de33 and 5d2d585 runs most likely came from such a reused file; the old files are gone, so this is not proved.
- **Parser:** (aa) follows (z) (all of Pub. L. 114-328 § 502(aa) onward was read under (z)(3)); "Subsection (b) and subsection (d) of section ..."; an "Effective as of ..., and as if included therein as enacted," clause no longer hides the Act a lead-in amends; "The heading of such section"; "Paragraph (2) of such subsection"; an "Effective on the date that is 2 years after ...—" lead-in delays its items; "clauses (i) through (v)" is a roman range; "The heading of such section 1005 is amended to read" replaces the heading only; drafting slips ("Section (d)(1) of such section is amending") applied by intent and marked WARN; quoted words in headers and a space inside "<term>" rendered as the law has them.
- **Engine:** "through the period" passes over a citation's period ("122 Stat."); inserting a quoted term keeps its marks; a word-internal apostrophe is the Code's ’.
- **Comparison:** a supplied heading is matched on the unit's own place (review of #10), including a unit the law replaces whole; bracketed "Repealed" placeholders; "the date of enactment of this clause"; fractions; Unicode encoding; an Act reference set in the Code citation the law itself prints; "Transfer and Amendment of Section" notes are delayed amendments.
- The NDAA stratum now finds the FY2021 NDAA, whose name has a line break.

| At 4b0677b | Tuning | Dev | Dev 2 |
| --- | --- | --- | --- |
| CLEAN | 370 | 1,461 | 1,392 |
| CLEAN and wrong in substance | 0 | 23 (1.57%) | 29 (2.08%; 95% interval 1.45–2.97%) |
| Before (dev at 5d2d585, dev 2 at c9ef141) | 0 | 24 (1.64%) | 49 (3.54%) |
| Not yet executed (not graded) | 55 | 332 | 476 |

**After the review of #12 (code at c6c1983):** a CLEAN prediction of a change in a section OLRC had not executed at R_after is graded unless a later release point in the history carries the predicted text; only then is it left out. Of the CLEAN predictions that fell in "not yet executed" at 4b0677b, tuning and dev had none; dev 2 had 59, all predicting a change: 55 carried by a later release point, 4 not (38 U.S.C. 7412, Pub. L. 113-146; 46 U.S.C. 51707, 70116 and 70001, Pub. L. 116-283), which are now graded and counted wrong.

| At c6c1983 (main merged, #9's labels applied by the gate) | Tuning | Dev | Dev 2 |
| --- | --- | --- | --- |
| CLEAN | 370 | 1,461 | 1,396 |
| CLEAN and wrong in substance | 0 | **11 (0.75%), PASS** | 33 (2.36%; 95% interval 1.69–3.30%) |
| Not yet executed (not graded) | 55 | 329 | 429 |
| of them CLEAN predicted changes a later release carries / graded because none does | 0 / 0 | 0 / 0 | 55 / 4 |

All 29 dev 2 false cleans were among the 49; none is new. Two of them (#8, #21) were only partly fixed. The dev figure is before #9's labels. After merging main, all 12 labels still apply at 4b0677b (their predicted and R_after hashes match this run's), and all 12 are among the 23: **with them, dev is 11 of 1,461 (0.75%), under the 1% target.** The 11: 10 U.S.C. 483, 2380c and 2583 (another law's delayed amendments in the window), 38 U.S.C. 547 (OLRC drops the law's stray mark; a label candidate under literal marks), 10 U.S.C. 4025 (still wrong under literal marks; to be looked at), and 16 U.S.C. 823a, 10 U.S.C. 1407a, 49 U.S.C. 46102 and 46107, 15 U.S.C. 77ppp and 34 U.S.C. 21711. Of dev 2's 29: 11 are OLRC departures or a garbled R_after (hand-label candidates for Espen, each still to be checked against the enrolled text), 3 are OLRC editorial work M8a can settle, and the rest are open (listed in the record). By stratum: NDAAs 6 of 427 (1.41%), other laws 23 of 967 (2.38%).

### Dev 2, round 2 (2026-11-01, claude/m6e-dev2-round2, code at 81cf65f)

Changes, each with a test: a later release point confirms a predicted change in OLRC's form (its footnote markers and heading case only), looking ahead to the next Congress at most (the reviewer's optional note on #12); a footnote on a period the law set on its own line (49 U.S.C. 22406); a heading that holds quoted words, set in title case past the mark (10 U.S.C. 130h); sentence ordinals through "tenth" (4 U.S.C. 7: "the sixth sentence" now gives AMBIGUOUS, since sentences are not counted in a unit with subunits, rather than a false clean); the law's own closing mark before a quoted block kept under literal marks (10 U.S.C. 4025), and a multi-line replacement read by its lines.

| At 81cf65f, with #9's and #13's labels | Tuning | Dev | Dev 2 |
| --- | --- | --- | --- |
| CLEAN | 370 | 1,460 | 1,392 |
| CLEAN and wrong in substance | 0 | **9 (0.62%)** | **18 (1.29%)** |
| without #13's labels | 0 | 10 (0.68%) | 27 (1.94%) |
| Round 1 (c6c1983), without #13's labels | 0 | 11 (0.75%) | 33 (2.36%) |
| CLEAN predicted changes a later release carries (not graded) / graded | 0 / 0 | 0 / 0 | 59 / 0 |

All of #13's labels still apply at 81cf65f (their hashes match this run). Dev's 9: 10 U.S.C. 483, 2380c and 2583 (another law's delayed amendments in the window), 16 U.S.C. 823a, 10 U.S.C. 1407a, 49 U.S.C. 46102 and 46107, 15 U.S.C. 77ppp and 34 U.S.C. 21711. Dev 2's 18 are listed in `records/m6e_dev2_false_clean.md`.

**After the review of #14 (d0cb4b3):** a later release confirms a predicted change only up to footnote markers OLRC added or removed (never one number for another) and the case of words on its heading lines. Dev 2 re-measured at d0cb4b3: unchanged, 18 of 1,392 (1.29%) with the labels, which the gate now applies itself; 59 CLEAN predicted changes confirmed by a later release, 0 graded. Tuning and dev have no CLEAN predicted changes in "not yet executed", so their figures cannot move.

### Dev 2, round 3 (2026-11-02, claude/m6e-dev2-round3, code at 31819b2)

Changes, each with a test:
- a heading set in a unit's text rather than its own element compares as a heading (38 U.S.C. 3683);
- a heading's closing period that the law set on a line of its own is the heading's (49 U.S.C. 22406, the round 2 fix did not cover the heading form);
- a section number two sections share at a release point is not graded (10 U.S.C. 9084, "Another section 9084 ...");
- "striking “(e)” and inserting “(e)(1)”" on a unit with a heading designates the text after the heading (21 U.S.C. 822).

| At 31819b2 | Tuning | Dev | Dev 2 |
| --- | --- | --- | --- |
| CLEAN | 370 | 1,460 | 1,391 |
| CLEAN and wrong in substance (labels on main) | 0 | **9 (0.62%)** | **14 (1.01%)** |
| with #16's three labels (tier 3, for Espen) | 0 | 9 (0.62%) | 11 (0.79%) |
| Round 2 (81cf65f / d0cb4b3) | 0 | 9 (0.62%) | 18 (1.29%) |

The four targeted cases left the list and none joined it. Dev is unchanged. The gate's checkout was briefly on another branch while dev ran (04:26-04:27 UTC, laws 113-54 to 113-56; the running process had loaded its code at start); those three laws, re-run separately, give the same outcomes and text hashes on all 24 sections. Dev 2's 14 are listed in `records/m6e_dev2_false_clean.md`.

### Sealed set, measured once (2026-11-02, code at 31819b2)

Espen approved measuring the sealed set (281 laws, never run or inspected before) after dev 2's round 3. Run with `scripts/m6_gate.py --set history_sealed` at the code of #17. Only the headline figures were read.

| | Tuning | Dev | Dev 2 | **Sealed** |
| --- | --- | --- | --- | --- |
| CLEAN (incl. off target) | 370 | 1,463 | 1,393 | 1,233 |
| CLEAN and wrong in substance | 0 | 10 (0.68%) | 14 (1.01%) | **27 (2.19%)** |
| 95% interval | | 0.37%–1.25% | 0.60%–1.68% | **1.51%–3.17%** |
| Hand labels applied | 4 | 13 | 9 | 0 |
| Wrong in substance without hand labels | 4 | 23 (1.57%) | 23 (1.65%) | 27 (2.19%) |

**Gate: FAIL** (false-clean rate under 1%). The sealed rate is about twice dev 2's and three times dev's. Part of the gap is that hand labels exist only for inspected sets. OLRC's own slips, which the labels excuse, count as wrong on the sealed set. On the same footing, with no labels, the sets read 1.57%, 1.65% and 2.19%, and their intervals overlap. The rest is the expected overfit: dev 2 itself stood at 3.54% when it was first opened (round 1) and was fixed down to 1.01% by inspecting its cases. The sealed figure is the honest estimate of the false-clean rate on laws ramseyer has not been tuned on.

The sealed set's cases were not inspected. One line of the run's progress log was seen while the run was being checked: a section identifier and the first letter of its status, nothing of its text or diff.

**Reproducibility:** a second dev run at the same code (`--rerun 1`, the reviewer's request on #17 after the worktree's brief branch switch during round 3's dev run), compared section by section with `scripts/compare_runs.py`: 8,215 sections, 0 differences in outcome, status, predicted text, R_before, R_after or editorial kind. The sealed figure is final for this code.

**After the review of #18.**
- **Raw rate on the sealed set:** 131 of 1,232 CLEAN predictions differ from R_after in any way (10.63%). Of these, 104 are OLRC editorial work by the detector, and none carries a hand label.
- **The two off-target counts in the sealed baseline,** `clean_off_target` 1 and `clean_off_target_wrong` 4, measured different things. The first left out the off-target sections that other laws in the window also changed (5 of the 6 CLEAN off-target predictions, which are not gradable). The second still counted those sections where the text differs.
  - The gate's headline used the first count, plus a third count that leaves out OLRC editorial work (0). So the 2.19% is unaffected: (27 + 0) / (1,232 + 1).
  - `scripts/m6_gate.py` now stores all of these on the same footing: `clean_off_target_wrong` (any difference), `clean_off_target_substantive` and `clean_off_target_ungradable`.
  - The sealed baseline stays as measured; it is not re-run.

## M8a: Act-text layer (2026-11-02, branch claude/m8a)

Espen chose, after the sealed set's FAIL, to move on to M8a (2026-11-02). Verify-first findings are in `records/verify-first.md` (M8a).

**Built:**
- `ramseyer.data.comps` loads HOLC's 2,722 Statute Compilations (GovInfo `COMPS.zip`) into an index under the label "comps": 82,519 sections, about 5 minutes. Each file is stored with its currency (2,624 `currentThroughPublicLaw`, 34 from the "As Amended Through" note, 15 unamended, 49 unknown, never guessed) and with its citations, approval date and short titles.
- An Act is matched to its files by public law ("Public Law 93–406" or "P.L. 93–406", in the meta or in the preface's citation note), or, for an Act before public law numbers, by approval date and chapter. A file of that date that cites no chapter is matched only when its title or a short title is the Act's name as drafted, so another Act approved the same day is never used (review of #20).
- `ramseyer.dryrun.actside.run_on_act` runs an instruction on the Act's section. Where several files hold that section with different text, it reports them all and picks none.
- `reading()` gives the cross-check reading of docs/06-dry-run.md: both, act only, code only, neither, or act unavailable, each with a reason.
- `scripts/m8a_gate.py` runs every tuning law's instructions that name an Act against both sources.

**Measured on the tuning set (20 laws):** 1,958 instructions target an Act. **Gate PASS:** every one has a reading and a reason.

| Reading | Instructions | Share |
| --- | --- | --- |
| The compilation already includes the law | 860 | 43.9% |
| Act unavailable | 461 | 23.5% |
| Both | 418 | 21.3% |
| Act only | 216 | 11.0% |
| Neither | 3 | 0.2% |
| Code only | 0 | 0% |

- **"The compilation already includes the law":** the compilations are current versions only, and they already carry the tuning laws. For these, the test is whether the law's new words are in the Act's section now.
  - Yes for 239.
  - Not found for 32 (later laws may have changed them).
  - 429 insert words too short to stand for the insertion (under 20 characters or 3 words, such as a year or "and"). These are reported apart and never counted as confirmation (review of #20; before that fix, they had been counted as found).
  - 160 insert no words to look for.
  - A draft checked before enactment meets the compilation as it stands, so this reading is particular to measuring on enacted laws.
- **"Act only"** is mostly instructions on Act text that is not in the Code (156 NOT_EXECUTED on the Code side), which M8a now reaches.
- **"Act unavailable":**
  - 102 name no section of an Act.
  - 39 name no Act the resolver identifies.
  - The rest name an Act without a compilation (the Internal Revenue Code of 1954 is codified as title 26 and has none), a section the compilation lacks, or a section held by several files with different text.

**Not yet:**
- "Code only" cannot arise on enacted laws while the compilations already include them. It needs drafts checked before enactment (M8, M13).
- The comparative print (M8) will show both readings.

## M8: Comparative print, part 1 (2026-11-02, branch claude/m8)

Espen said go for M8 on 2026-11-02. Verify-first findings are in `records/verify-first.md` (M8). This part builds the print and the first version of the local app. The check against committee reports' "changes in existing law" sections comes in part 2.

**Built:**
- **`ramseyer.comparative.redline`:** the redline of a section, built from the engine's own edits.
  - `Working` tags every element of the section with a stable id before the engine runs. The engine keeps the elements it does not remove, so the original and edited sections line up by id.
  - Words are compared only inside one block present in both, the block an edit touched.
  - A unit removed or added whole is marked whole.
  - Text set after a child unit (an XML tail) is compared too.
- **`ramseyer.comparative.html` and `.word`:** the print as one HTML page and as a Word document.
  - Two styles: committee (omitted text in literal bold black brackets, a unit removed whole bracketed once, new matter in italics, untouched units as "* * *") and working (struck through, underlined).
  - Header with release point, input hash, time and version; summary counts.
  - A marker with status and reason on every instruction that is not CLEAN.
  - A section the bill creates is shown as structure and placement.
- **`ramseyer analyze DRAFT --out DIR`:** writes the report folder (comparative.html, comparative-working.html, comparative.docx, instructions.json, run.json).
- **`ramseyer app`:** the local app's first version: a page served on 127.0.0.1 only, with a per-page token for analysis. Drop a .txt, .md or bill .xml draft, click Analyze, and read the Summary, Comparative print and Working redline tabs, with a Word download. Word drafts come with M7; review buttons, ripple graph and settings with M12.

**Gate (`scripts/m8_gate.py`, tuning set, 20 laws): PASS.**

| Check | Result |
| --- | --- |
| Stripping the marks gives back the original section and the engine's prediction exactly (whitespace aside) | 927 sections, 883 with a change shown, 0 mismatches |
| Every instruction that is not CLEAN appears with its marker | 0 missing |
| HTML (both styles) and Word render for every law | 0 failures |
| Golden renders for five laws (SHA-256 only, `tests/oracle/m8_golden.json`) | recorded, then reproduced unchanged |

**The tagging changes no prediction:** the tuning gate re-run with tagging (`--rerun 1`) matches the run before M8 on all 1,306 sections (`scripts/compare_runs.py`, 0 differences).

**Part 2:** grade the print against committee reports' "changes in existing law" sections. Omitted text comes from the report's text (black brackets), new matter from the PDF's italics, which needs a PDF reader as an optional dependency. Statutory notes and uncodified Act text also get their own parts of the print.

## M8: Comparative print, part 2: graded against committee reports (2026-11-02, branch claude/m8-answer-key)

**Answer key (`scripts/m8_answer_key.py`).** A fixed sample of 119th-Congress House reports: every 20th by number, 43 of 855.
- A report is graded when it carries "Changes in Existing Law Made by the Bill, as Reported" and accompanies a House bill whose reported text (BILLS-119hr<N>rh) ramseyer can run at the pinned release point (119-134).
- **Omitted text** is read from the report's text version: black brackets. A long omitted passage opens a bracket at each paragraph and closes once.
- **New matter** is read from the PDF's italic words, using pdfplumber (the optional `answerkey` dependency).
- **Measure:** a word-level overlap (counts of words, not positions) between ramseyer's print and the report.

| Sample | Reports |
| --- | --- |
| Graded | 19 |
| No Code section reached (changes only to Acts the Code does not hold) | 15 |
| No changes section, or not a House bill | 9 |

| Words | Report | ramseyer | In both | Recall | Precision |
| --- | --- | --- | --- | --- | --- |
| Omitted | 5,008 | 4,644 | 4,400 | 87.9% | 94.7% |
| New matter | 14,553 | 12,301 | 10,885 | 74.8% | 88.5% |

**Where recall falls short:** chiefly provisions ramseyer does not print yet. H.R. 2406 (report 761) amends mostly Act text outside the Code (16 of 1,577 new words reached), and other reports include statutory notes and uncodified Acts. Those are the plan's print contents 4 and 5, still to come, now that M8a supplies the Act text. Instructions ramseyer could not apply (TARGET_MISSING, CONFLICT) also print no change.

**Two fixes this grading found:**
- **A unit replaced whole** ("amended to read as follows") is compared word by word with the unit of the same designation it replaces, as the reports print it. The pairing keeps both sides' order, and the gate's round trip stays at 0 mismatches.
- **The answer key's first reading missed long omitted passages,** which are bracketed at each paragraph and closed once. Reading them raised the key's omitted words from 924 to 5,008. The low omitted precision first measured (13.7%) was this reading error, not ramseyer.

**M8 gate re-run after the pairing fix: PASS** (927 sections round-trip, 0 missing markers, renders, golden renders re-recorded and reproduced).

### M8 part 2, measured once on a disjoint sample (2026-11-02)

**Why:** the review of #22 noted that the answer-key reader and the pairing were tuned on the first sample. So the code was frozen and measured once on a disjoint sample: every 20th report from position 10, 43 of 855.

**One grading rule was added after seeing the first disjoint result, and applied to both samples.** A report whose changes section marks no text is not graded. Report 231 (H.R. 3838) defers its analysis ("will make the analysis available as soon as possible"), and without the rule its 32,552 printed words counted as all wrong. The rule changes nothing in ramseyer.

| Sample | Graded | Omitted recall | Omitted precision | New-matter recall | New-matter precision |
| --- | --- | --- | --- | --- | --- |
| Tuning (from position 0) | 19 | 87.9% | 94.7% | 74.8% | 88.5% |
| **Disjoint (from position 10)** | **18** | **41.0%** | **94.4%** | **41.8%** | **90.7%** |

**Precision holds,** at 91–95% on both samples: what the print marks, the committee reports mark.

**Recall depends on how much of a bill changes text the print does not reach.** On the disjoint sample, three reports hold most of what is missed. In H.R. 976, H.R. 7688 and H.R. 2853 the bill amends mostly Act text outside the Code (NOT_EXECUTED on the Code side). For H.R. 7688, 177 of 211 instructions are NOT_EXECUTED.

**The figure to quote** for laws not tuned on is the disjoint one: precision about 91–94%, recall about 41–42%. Recall should rise once the print shows Act text through M8a's compilations (plan contents 4–5).

**After the review of #23.**

1. **The disjoint sample with report 231 included,** before the rule:

   | | Omitted | New matter |
   | --- | --- | --- |
   | Report | 6,670 words | 12,901 words |
   | ramseyer | 9,856 words | 31,543 words |
   | In both | 2,735 | 5,395 |
   | Recall | 41.0% | 41.8% |
   | Precision | 27.7% | 17.1% |

   Recall is the same with or without it. Precision falls because none of ramseyer's 32,552 printed words for H.R. 3838 had a key to match.

2. **Each report the rule skips was checked by hand;** none is a key-reader failure:
   - **71:** "This legislation does not amend any existing Federal statute".
   - **231:** the committee "will make the analysis available as soon as possible".
   - **101:** "There are no changes to existing statutes made by H.R. 1823", followed by an unfilled "*******INSERT RAMSEYER*******" placeholder.

## M8: the print's Act-text part (2026-11-03, branch claude/m8-act-text)

Espen chose to finish the print before M7 (2026-11-03).

**Built:**
- **`actside.run_bill_on_acts`:** runs the instructions the Code side could not execute (NOT_EXECUTED) that name an Act on HOLC's compiled text of that Act. They run in bill order, one copy per section, as the Code side does.
- **`analyze`:** passes them to the print.
- **The print's new part, "Act text not in the Code":** each section with its compilation's currency.
- **"Instructions not placed":** every instruction placed in neither the Code nor a compiled Act, with its reason, so none is dropped.

**Re-measured on the committee-report samples (the disjoint sample first, code frozen):**

| Sample | Graded | Omitted recall / precision | New-matter recall / precision |
| --- | --- | --- | --- |
| Disjoint (position 10) | 18 | 41.0% / 94.4% | 41.8% / 90.7% |
| Disjoint without H.R. 7688 | 17 | 63.9% / 95.7% | 67.4% / 90.3% |
| Tuning (position 0) | 21 | 86.2% / 94.5% | 73.6% / 86.4% |

**The Act-text part does not move the disjoint sample's recall** (2 more words found). This revises the expectation recorded in part 2.

On the disjoint sample, 67% of the words ramseyer misses come from one bill, H.R. 7688 (the Defense Production Act of 1950):
- **Existing sections are already handled:** the Act is classified to title 50, so amendments to its existing sections run on the Code side.
- **The misses are self-built sections.** The bill inserts a new title II and then amends the sections it has just created (172 NOT_EXECUTED). No instruction can be applied to a section that exists only once an earlier instruction of the same bill has added it, unless the bill's structural changes are applied to the whole Act first. That is a separate capability, not built here.

The next two bills (H.R. 2853, 13%; H.R. 976, 11%) miss for a different reason: their instructions name an Act but no section, so neither side can place them. They are listed under "Instructions not placed", with that reason:
- **H.R. 976:** "by striking section 1071" of the Dodd-Frank Act (the instruction strikes a whole section and names it only as its object), an amendment to the Equal Credit Opportunity Act's table of contents, and one instruction the parser does not read ("in paragraph (3), by adding 'or' at the end").
- **H.R. 2853:** "Title III of the Trade Facilitation and Trade Enforcement Act of 2015 ... is amended by inserting" (a whole title, no section), and that Act's table of contents.

Placing these needs Act-level edits: striking or inserting whole sections and titles, and tables of contents. Like H.R. 7688's self-built sections, this is a separate capability, not built here.

H.R. 1823 (report skipped as "prints no changes"): ramseyer prints 0 words for it too, which is consistent.

Statutory notes (plan contents 4) are not in the print yet. Act text quoted in Code notes is M6e step 3.

## M8: whole-Act structure on the Act side (2026-11-03, branch claude/m8-whole-act)

Built to place what the Act-text part could not: bills that renumber or strike whole sections of an Act and then amend
them under their new numbers (H.R. 7688, recorded above).

**Built (`dryrun/actside.py`):**
- **`structural()`** reads, from an instruction's own words, "redesignating sections 301, 302 and 305 as sections 201,
  202 and 206, respectively", "sections 701 through 711 as sections 301 through 311", "and transferring such section so
  as to appear after section 303", "redesignating title VII as title III", and "striking section 714 and 723".
  - Lists are paired one to one. A count mismatch, or a range between numbers that are not plain integers, is not read
    (no guess).
  - The parser leaves these instructions unparsed; the Act side reads them itself.
- **`run_bill_on_acts`** follows them in bill order.
  - One instruction's redesignations take effect together.
  - A later instruction naming the new number edits the renumbered compiled section, shown as "section 201 (formerly
    section 301)" with its number changed in the redline.
  - A struck section is shown removed. A move is noted (order not shown).
  - A number redesignated away, and not taken by another section, is reported as such, never matched to the wrong
    section.
  - A title's redesignation changes no section text and is listed under "Instructions not placed" with that reason.
- Unit tests: `tests/unit/test_comps.py` (synthetic compilation).

**Measured (committee-report answer key):**

| Sample | Graded | Omitted recall / precision | New recall / precision |
| --- | --- | --- | --- |
| Disjoint (offset 10), before | 18 | 41.0% / 94.4% | 41.8% / 90.7% |
| Disjoint (offset 10), after | 18 | 73.9% / 93.2% | 69.7% / 93.2% |
| Tuning (offset 0), before and after | 21 | 86.2% / 94.5% | 73.6% / 86.4% |
| Fresh (offset 5), before and after | 17 | 85.7% / 82.2% | 75.6% / 95.2% |
| Fresh (offset 15), before and after | 16 | 66.5% / 92.2% | 37.3% / 96.5% |

**The whole gain is one bill, H.R. 7688, the bill this was built for.** Its unplaced instructions fell from 172 to 8:
omitted 2,378 of 2,675 words found, new 4,111 of 5,664.

- The disjoint sample is therefore no longer a held-out measure of this change.
- On two fresh samples never graded before (offsets 5 and 15), the change moves nothing, for better or worse. Their
  bills do not renumber whole sections.
- So the figure to quote for the print is not the disjoint 74%. It is the range across samples: omitted recall
  67–86% and new-matter recall 37–76%, at 82–97% precision.

**Largest remaining miss on the fresh samples:** H.R. 1048 (new matter 2,546 of 8,181 words; 4 instructions not
executed). Still to examine.

M8 gate on this head: PASS (927 sections round-trip, 0 mismatches, 0 missing markers, renders OK, golden renders
unchanged).

## M8: sections a bill adds to an Act (2026-11-03, branch claude/m8-act-additions)

The Act side now places sections that a bill inserts into an Act ("Part B of title I of the Higher Education Act of
1965 is amended by inserting after section 117 the following: SEC. 117A. ..."). The Code side already did this for the
Code.

**Built (`dryrun/actside.py`):**
- Each inserted section is shown as a new section of that Act, with "added by the bill" in place of a compilation
  currency.
- A later instruction naming its number edits it.
- Adding a number the Act already has, under its own or a renumbered section, is reported and not overwritten; so is a
  number the compilations disagree on (ramseyer cannot tell whether it is there). A partly placed addition is WARN and
  says what was not placed; a section the bill struck may be added again (review of #27).
- An Act-side reason (a partly placed structural instruction) now also reaches `instructions.json`, not only the print
  (review of #26).
- Known limit: a later redesignation or strike of a section the bill itself added is not followed. It is reported as
  "not in the compilation".

**Measured.** The code was frozen first. The reports were graded at 106e89f, before rebasing onto the merged #26 fixes.
After the rebase, H.R. 1048 gives the same statuses. H.R. 7688 places two more instructions (its own added sections: 8 → 6 not executed); it was graded on the disjoint sample before the rebase.

| Sample | Graded | Omitted recall / precision | New recall / precision |
| --- | --- | --- | --- |
| Fresh (offset 7), main → this branch (never graded before) | 16 | 73.9% / 95.7% → unchanged | 77.1% / 96.1% → 81.4% / 96.0% |
| Offset 15, before → after, same 16 reports (not held out: H.R. 1048) | 16 | 66.5% / 92.2% → unchanged | 37.3% / 96.5% → 71.0% / 96.6% |
| Offset 15 after, all 18 now graded | 18 | 66.4% / 92.2% | 72.2% / 96.6% |
| Disjoint (offset 10), before → after (not held out: H.R. 7688 shaped earlier work) | 18 | 73.9% / 93.2% → unchanged | 69.7% / 93.2% → 87.5% / 93.6% |

- **Offset 7 is the fair measure:** new-matter recall rose 4 points on reports never seen while building this.
- **Offset 15 is not held out for this change.** H.R. 1048, the bill that prompted it, is in that sample (new matter
  2,546 → 7,725 of 8,181 words). Two of its reports are now graded because they now reach a section.
- **Precision held** on every sample.

## M8: statutory note changes in the print (2026-11-03, branch claude/m8-notes)

Plan contents 4 and 5 are now separate parts of the print:
- **"Statutory note changes":** Act text that the Code sets out as a statutory note.
- **"Act text not in the Code":** the other uncodified provisions.

**How it works:**
- An Act-side section goes in the notes part when an instruction that edits it resolved, on the Code side, to Act text
  in a note.
- It is printed under that place ("Set out as a note under 42 U.S.C. 2133"), with the compilation's currency.
- The text is still HOLC's compilation of the Act, so the edit and its marks are the same as before. Only where the
  section is shown, and its label, change.
- Word counts are unchanged.

**Seen on the four committee-report samples** (offsets 0, 7, 10 and 15): 5 sections in 3 bills now print as note
changes.
- H.R. 976: 12 U.S.C. 5301 note.
- H.R. 7688: 10 U.S.C. 111 note, 10 U.S.C. 4811 note, 42 U.S.C. 2133 note.
- H.R. 3482: 38 U.S.C. 1701 note.

Only a note the Code index confirms (the resolver found it, with a note id) is printed as a note.
- A note read from the bill's parenthetical alone is unverified and stays under "Act text not in the Code" (review of
  #28). This covers H.R. 7128's three sections, cited only as units of 15 U.S.C. 6701.
- When the instructions on one section name different notes, all of them are shown.

**Not done:** a note's own text in the Code index is not edited. The print uses the Act's compiled text for it
(M6e step 3, Act text in notes, stays open).

M8 gate: PASS (927 sections round-trip, 0 mismatches, 0 missing markers, renders OK, golden unchanged).

## M7: Word ingestion (2026-12-22, branch claude/m7-word)

**Gate as planned:** "Five real drafts parse, with tracked changes and manual numbering handled." No real drafts are
available. Espen chose (2026-12-22) to measure on public bills instead. This is a weaker check; the real-draft check
stays open and is run when drafts arrive.

**Built:**
- **`parse/docx.py`, `read_docx`:** reads the document's own XML.
  - Tracked changes are accepted by default or rejected on request (`--changes reject`, or the app's checkbox). Moves
    are read once, at their new place. The counts are always reported.
  - Word's automatic numbering, direct or through a paragraph style, is written out as text. Labels are computed from
    numbering.xml the way Word counts them: start values, overrides, deeper levels restarting.
  - Soft line breaks, tabs and non-breaking spaces become spaces, so a broken line stays one instruction.
  - Comment and footnote references are dropped and counted.
  - Tables are read cell by cell in reading order.
- **Wired in:**
  - `ramseyer parse` and `ramseyer analyze` accept .docx. They print how the draft was read, and `run.json` records it.
  - The app accepts .docx, has a "reject tracked changes" checkbox, and shows the counts in the summary.
  - An old binary .doc, or a damaged file, is refused with a reason.
- **`parse/docx_build.py`:** writes a draft's text into a .docx in four forms (plain; typed numbering with a tab; Word
  numbering; hazards), for the tests and the gate. It reshapes text it is given and never supplies statute text.
- **Tests:** `tests/unit/test_docx.py` has one test per Word hazard the plan names: typed numbering, Word numbering
  over three levels with restarts, style numbering, smart and GPO quotes, tracked changes both ways, moves, comments
  and footnotes, soft breaks, a table in quoted text, non-breaking characters, and read-back of the built forms.

**Gate (`scripts/m7_gate.py` -> `var/m7_gate.md`): PASS** (after the review of #29 made it harder).
- **15 public bills with 2,178 instructions:** 13 reported House bills and 2 introduced ones; H.R. 3838 alone has 1,171.
  Every bill carries instructions; two with none were replaced.
- **Each bill as six Word files:** four built here, plus the Word-numbering and hazards forms re-saved by LibreOffice,
  an independent writer.
- **Every file gives exactly the instructions of the bill's own text,** field by field: location, op, target, quotes,
  unit, redesignations, occurrence.
- **Word numbering is counted, not dictated:** 7,884 numbered paragraphs in 1,228 lists.
  - Each section starts a list, and a list restarts only where Word's counting cannot print the bill's label.
  - LibreOffice writes restarts its own way (the override on the first item, a plain continuation after it); both
    forms read the same.
- **Rejecting tracked changes gives the whole text before the changes,** compared line by line (deleted words back,
  inserted words gone, deleted paragraph breaks kept), on the LibreOffice re-saves too.

**Review of #29: six reader defects fixed, each with a regression test:**
1. Text inserted and then deleted no longer leaks back in when changes are rejected.
2. A deleted numbered paragraph takes no number.
3. Lists sharing a definition keep one count, with a restart taking effect at its first item.
4. A deleted paragraph mark joins the two paragraphs.
5. Text boxes and hidden text are not read.
6. The accepted and rejected readings of one draft get separate app reports, and the print's title says which it
   shows.
7. (Re-review) Paragraphs in content controls and custom XML, inside table cells or not, and in nested tables are read
   in document order; the first fix had read only a cell's direct paragraphs.
8. (Follow-up) Embedded documents (`altChunk`, `subDoc`) are not read; they are counted and named in the output.

The stronger gate also found that Word's non-breaking-hyphen mark was read as a plain hyphen. It is now read as the
non-breaking hyphen character itself, which the parser already treats as a hyphen.

**What this does not show:**
- The builder's Word numbering is placed using the same counting rule the reader uses. The independent check of the
  counting is the LibreOffice re-save, which rewrites the numbering in its own form; the builder alone proves nothing
  about it.
- The hazards are ones ramseyer's own builder puts in. Real drafts will hold forms not tried here: list styles Word
  itself writes, fields, text boxes, headers, documents built from committee templates, and the drafting errors the
  tool exists to catch.
- Until real drafts are tried, Word input is "checked on public bills only".
- Old .doc files must be saved as .docx first.

**Index note:** rebuilding the Code index after the reset needed a fix to `ramseyer sync`; see the next section.
M7's gate does not use the index.

## Rebuilding var/ after a reset (2026-12-22, branch claude/sync-pinned)

The working space was reset during a seven-week pause, and everything under var/ was lost. Rebuilding it found two
problems, both fixed here.

1. **`ramseyer sync` failed.**
   - OLRC's current release point is headed "Public Law 119-162, except for Public Law 119-155", while its links read
     "119-162not155".
   - Sync also only ever indexed the current release point, though every output is pinned to 119-134.
   - Now "except for" headings read as OLRC's not-labels.
   - Sync indexes the pinned release point by default, from OLRC's prior release points when it is no longer current;
     `--release current` gives the newest.
2. **`scripts/build_corpus.py` re-selected the tuning laws.** OLRC's prior-release list has moved on, so it picked 11
   other laws and overwrote `tests/oracle/corpus.json`. That was caught and restored. It now rebuilds the oracle index
   from the existing manifest and reselects only with `--reselect`.

**Checked after the rebuild:**
- The 119-134 index passes the XHTML cross-check (52,845 equal; 0 missing).
- The M8 gate on the rebuilt tuning set (20 laws) passes: 927 sections round-trip with 0 mismatches, 0 missing markers,
  renders OK, golden renders unchanged.
- So the rebuilt index and oracle give the same results as before the reset.

## M9: Ripple graph (2026-12-23, branch claude/m9-ripple)

**Gate as planned:** "Interactive HTML for 50 amended sections loads in seconds; edges match the refs table."
Result: PASS.

**Built:**
- **`ripple.py`, `build`:** the graph of the amended sections, from the pinned index only.
  - Formal references out of and into each amended section (refs, operative text only; notes, credits and tables of
    contents only on request).
  - Definition use, labelled "Possible (text match, not a formal reference)" everywhere. This covers terms defined in
    an amended section and found, by phrase search, in sections within the definition's scope, and terms defined
    elsewhere whose scope holds the amended section and which appear in its text.
  - Warnings where the bill's redesignation moves a unit that another section cites.
  - Optional second hop. In-degree, cross-title links, and how many amended sections each neighbor connects to.
  - A reference inside the section it points to is counted, not drawn. An amended identifier the index does not hold
    is listed with why.
  - The 300-node drawing cap hides nothing from the data: hidden sections are listed on the page.
- **`ripple_html.py`, `render`:** one self-contained page.
  - Node color by title and size by in-degree; amended sections drawn as squares.
  - Clicking a node shows its text, the words around each reference to or from it, and a link to uscode.house.gov.
  - Filters for links, reach (1 or 2 hops) and titles; CSV export of the visible links; show-more; the release point
    and generation time.
- **Wired in:** `ramseyer analyze` writes `ripple.html` (two hops, one shown) into the report folder, and the app has
  a "Ripple graph" tab.

**Choice, against the plan's wording:** the plan says Cytoscape.js "from cdnjs". The page embeds cdnjs's own
cytoscape 3.30.2 file (MIT), checked against its SHA-256 before use, instead of loading it from the web. So the graph
opens offline and on networks that block CDNs, and opening a report contacts no outside site.

**Gate (`scripts/m9_gate.py` -> `var/m9_gate.md`):**

| Check | Result |
| --- | --- |
| 50 amended sections (the first 50 Code sections the tuning corpus's laws amend): formal edges equal an independent SQL reading of the refs table, both directions, with reference counts | PASS: 138 = 138 |
| 42 U.S.C. 1395x is cited by its expected neighbors (1395y, 1395l, 1395m) | PASS: cited by 102 sections, 102 by SQL |
| The page for the 50 sections lays out in headless Chromium in under 5 s | PASS: about 0.2 s |
| Stress set, the 50 most-cited sections in the Code: edges equal the refs table | PASS: 6,258 = 6,258; 4,514 neighbors, 4,264 above the cap, listed |
| The stress page lays out in under 5 s | PASS: about 2.3 s, 300 nodes drawn |

**Bugs found while testing, fixed:**
- References within one section were counted twice.
- The quoted citing text cut a first sentence's first letter. It now quotes a window of words around the reference,
  since "U.S.C." made sentence splitting unreliable.

**Follow-ups from the review of #33:**
- The page writes every "<" in its data as \u003c, so no "<!--" or "</script" can stop it.
- The node panel's link is escaped.
- The redesignation warning matches paths exactly, not ignoring case.
- The page says what each reach shows.
- The gate also checks two hops, as reports build it. Edges equal the refs table over the amended sections and their
  109 formal first-hop neighbors (1,616 = 1,616), and the page lays out in under 1 s. The second hop follows formal
  references only.

**Not covered:**
- Definition edges are a phrase match. The edge says "Possible" because a match is not proof of use. Terms are
  listed for at most 40 sections each, and a note counts the rest.
- CFR and Statutes at Large links are v2, as planned.

## M10: Flags and the authorization ledger (2026-12-23, branch claude/m10-flags)

**Gate as planned:** "Authorization ledger CSV and flag report produced for the American Passenger Rail Network Act."
No such draft exists. Espen supplied H.R. 9036, the American High-Speed Rail Act (119th Congress, introduced May 26,
2026), in its place. Result: PASS.

**Built:**
- **`flags/rules.yaml`:** patterns, statute cites and the committee-referral table, kept in data for Espen to
  maintain. Every cite is marked verify first.
- **`flags/__init__.py`:**
  - **The authorization ledger.**
    - Each changed section's authorization sentences are compared before and after the dry-run, on the Code and on
      Act text, giving rows that are "new or changed" or "removed or replaced".
    - Authorizations in quoted text the dry-run could not place are added as "new, not placed", and those in the
      bill's own freestanding provisions as "new".
    - Forms read:
      - per year over a range, a single year, or a period total;
      - "such sums";
      - without fiscal year limitation;
      - ongoing ("for fiscal year 2027 and each succeeding fiscal year", with no total);
      - a list of amounts each for its own section, sharing one fiscal-year range;
      - the amount-first form.
    - Anything else is UNRESOLVED with its sentence and a reason, never estimated.
    - Mentions of authorized amounts that are not authorizations ("No additional funds are authorized…") are not
      rows.
    - Each row is pinned to the instruction that made or removed it.
  - **Flags:** each quotes its evidence and bill location. They cover deadlines, rulemaking, new programs and
    offices, reports, sunsets (including each authorization's final fiscal year) and effective dates.
  - **Cross-cutting requirements:** present or absent only.
  - **Likely referral:** a ranked guess, labelled heuristic.
- **Outputs:** `ledger.csv`, `ledger.json` and `flags.json` in every report folder. The app's Summary tab shows the
  ledger (new authorizations first) and the flags, with downloads. PyYAML is added as a dependency.

**Gate (`scripts/m10_gate.py` -> `var/m10_gate.md`, outputs in `var/m10/`):**

| Check | Result |
| --- | --- |
| H.R. 9036's ledger equals an answer key read by hand from the bill and from 49 U.S.C. 26104 and 26106 at 119-134 | PASS. 11 rows, 0 unresolved: new authorizations of $3B, $3B and $35B a year (26104) and $20M a year (MAP-21 sec. 20005(b)) for FY2027-2031, $205.1B in all; it replaces $30M + $30M a year (FY2006-2013) and $150M-$350M a year (FY2009-2013) |
| Three enacted laws: the ledger matches the amounts printed in the law (answer key read by hand, every "authorized to be appropriated" in each law checked) | PASS. 119-101: $1,000,000,000. 119-75: $11,172,992,000 (three without fiscal year limitation). 118-40: $6,510,000,000 plus $1,236,000,000 a year from FY2027 on |
| Every flag carries an evidence quote and a bill location | PASS, 11 flags |
| Removing any one rule from the YAML removes its flags and nothing else | PASS, all 21 rules tried |
| The referral guess ranks H.R. 9036's actual committees first (Transportation and Infrastructure; Ways and Means) | PASS (a heuristic, on one bill) |

**What checking against the law caught:**
- 118-40's fourth amount is "for fiscal year 2027 and each succeeding fiscal year". It was first read as one year; it
  is now an ongoing row with no total.
- The first pattern also took sentences that only mention authorized amounts (in 119-75 and 119-101). It now takes
  only authorizing sentences.

**Review fixes (PR #35):**
- "for fiscal year 2026 and each of the 4 succeeding fiscal years" is now five years, and "and each fiscal year
  thereafter" is ongoing. Any other continuation after a single year is UNRESOLVED; before the fix it was read as one
  year.
- A clause now ends with its unit: "; and (b) ..." closes it unless the authorization itself opened the list. A
  neighboring unit's amounts no longer become rows, and an edit next door no longer makes an authorization look
  removed and re-added.
- "Such sums as may be necessary", with no years, is its own kind (indefinite).
- Sub-allocations ("Of the amounts authorized …") stay UNRESOLVED, with a reason saying they are not new money.
- A malformed pattern in rules.yaml is reported as a "rule could not run" flag; it no longer stops the analysis.
- Re-review: a later amount never takes an earlier amount's year. A year read before an amount ("for fiscal year
  2027, $7,000,000") is used only when that phrase was not the previous amount's own. An amount whose own year phrase
  cannot be read is UNRESOLVED. ", to remain available …", "to carry out …" and ", and such sums …" after a year read
  as that one year again.

**Limits:**
- An authorization renewed by swapping only its amount or years inside existing law (as in the Autism CARES Act of
  2024) shows only in the dry-run's before and after, so it is found for drafts but not when grading an enacted law
  from its text alone.
- The flag patterns are first drafts. On H.R. 9036 they found no deadline or report, which matches the bill.
- The 13 rule cites are unverified until Espen or a session checks them against the Code.
- The referral guess was measured on one bill.

**Follow-up (2026-12-23): expired authorizations.** Espen asked why the ledger lists authorizations for fiscal years
long past as "replaced".
- Every ledger row now carries `in_effect` ("expired", "in effect" or "unknown") and `as_of`, the fiscal year the
  analysis ran in.
- A row is expired when its last fiscal year is before the current one. Ongoing, no-year and indefinite
  authorizations are never expired; unread years are unknown.
- Expired removals sort last and show greyed out in the app as "already expired; no money changes".
- A new YAML rule, `removes-live-authorization` (severity review), flags removing an authorization that still runs
  or whose years could not be read.
- On H.R. 9036 all 7 removed rows are expired (last year FY2013, current FY2027), so no flag fires. This is a new
  gate check; the gate passes 8 of 8.

## M11: Model fallback, propose then verify (2026-12-23, branch claude/m11-model-fallback)

What a model now handles, and only after the deterministic code has run (`src/ramseyer/fallback/`):

- **Unparsed instructions** (the grammar found no pattern) whose target is in the Code or unknown. The model reads
  the instruction as edits. A verified reading replaces the instruction in the run.
- **Unresolved targets** of text edits. The model picks one of the Code sections that contain the struck words. This
  is shown as a suggestion and never applied: several sections can hold the same words, and code cannot tell which
  one the drafter meant.
- **NOT_FOUND text.** The model names the words in the target it thinks were meant. They must occur there exactly,
  and they are shown as a note. The bill is never changed: ramseyer does not correct drafts.

How a proposal is checked before use:

- The model never writes text. Quotations are numbered (Q0, Q1, ..., and B for the block that follows), and the
  model refers to them by number, so every inserted or struck word is copied by code from the bill.
- The target must resolve in the index.
- The op and occurrence must be borne out by the instruction's own words, read with the quotations taken out: an
  insert "after" must say after, "each place" must say each, and so on. A reading that runs is not yet a reading of
  these words (review of #37).
- The edit is run through the engine with the section's other instructions. It must come out CLEAN, and none of the
  others may move down the status order (WARN to CONFLICT counts).
- Readings verified one at a time are then run together. One that fails beside the others is withdrawn and marked
  NEEDS_HUMAN, and the rest are run again until the set holds (review of #37).
- A failed check is retried once with its reason, then tried once on the escalation model, then marked NEEDS_HUMAN.
  A model that answers "cannot tell" is not asked again, so it is never pushed to guess.

Cost, privacy and records:

- **Off by default** (`ramseyer.toml [models] enabled = false`, or `ramseyer analyze --model` / `--no-model`).
  When on, the first call in a session asks before any draft text is sent.
- **Decision (M11):** off by default departs from docs/10 ("`--no-model` disables"). `ramseyer analyze` promised
  that drafts stay local, and a model call sends draft text to a service, so it now needs an explicit yes.
- Per-bill caps: 400,000 tokens and $3.00. Reaching either marks the rest of the bill's residue NEEDS_HUMAN.
- Residue of one shape is sent in one call, up to 6 items.
- Answers are cached in `var/cache/fallback.sqlite`. The key covers the prompt version, the item and target text,
  the release point, the model, the effort, and a hash of the system prompt and answer schema. A row written under
  an older schema is asked again rather than read.
- Each item gets one line in `var/residue_log.jsonl`. `ramseyer residue report` groups the log by shape and writes
  grammar-rule fixture drafts for any shape seen at least 3 times with at least 90% of proposals verified.
- **Models:** `claude-sonnet-5-6` at medium effort, escalating to `claude-opus-5-6` at high effort. docs/10 named
  the 5.5 models; these are the current generation at the same prices. Server-side refusal fallback is on.
- **Install and credentials:** the SDK is an optional extra (`pip install 'ramseyer[model]'`); without it the
  fallback is off. The key goes in `.env` as `ANTHROPIC_API_KEY` (or sign in with `ant auth login`).
- The SDK request shape was checked against a local stand-in server: effort and the JSON schema go in one
  `output_config`, plus `fallbacks: "default"` and its beta header.

Gate (`scripts/m11_gate.py`, offline part): **12 of 12 pass**, on the red team's synthetic index with a stand-in
model.

- A good reading is verified, applied, and its words are the bill's.
- Suggestions are never applied.
- 9 of 9 kinds of bad proposal are rejected, retried with the reason, escalated, then NEEDS_HUMAN, and never
  applied. The kinds: a quotation that does not exist, quotations swapped, a section not in the index, a malformed
  label, an op without its words, a block that does not exist, a unit the section lacks, an answer outside the
  schema, and a declined request.
- "Cannot tell" is not retried.
- Words the model invents for a NOT_FOUND note are rejected.
- Off, or declined at the one confirmation, sends nothing.
- The cache replays a bill at zero calls.
- The token and dollar caps each stop calls after one.
- Three items of one shape go in one call.
- A reading that runs but does not match the words (INSERT_BEFORE for "after"; "each" where the instruction does not
  say it) is rejected, and the right reading is verified.
- Two readings that each pass alone but clash together: the clashing one is withdrawn and never applied.
- The log has one line per item, and the residue report reads it.

Residue on the M6 tuning run (3,408 instruction traces): 197 unparsed (target in the Code or unknown), 98 text edits
with an unknown target, 49 NOT_FOUND. That is 344 items, 10.1% of traces. Many of the unparsed items are list items
under "… is—" that are not instructions at all. The model is expected to answer "cannot tell" for those.

Not yet measured: the live run (`scripts/m11_gate.py --live`). It reruns the M6 tuning gate with the fallback on and
grades every section a verified proposal reaches against OLRC's next release point. It needs an Anthropic
credential, and it sends only enacted law, not a draft. Tests: 529 pass.

**Review round 1 (#37, changes requested).** Three blocking findings, each reproduced on the synthetic index and
fixed with a test and a gate check: readings were not checked against the instruction's words; proposals were
verified alone but applied together; "worse" only counted a fall from CLEAN. The optional note (system prompt and
schema missing from the cache key; old cache rows could crash a run) is fixed too.

**Review round 2 (#37).** The joint check was skipped when the user declined the confirmation after cached readings
had been verified, so two cached readings that clash could both be applied. The joint check now always runs; a test
replays the reviewer's probe. Left as is (non-blocking): the "after"/"before" cue is not tied to where the
quotations sit in the sentence; the dry run still catches a reading that puts the words in a place they do not fit.

## M12 hardening: Acts that are whole Code titles (2026-12-23, branch claude/m12-title-acts)

Found while picking the quickstart sample. P.L. 119-139 amends "section 7803(c)(2)(D)(i) of the Internal Revenue Code
of 1986", and every instruction came out NOT_EXECUTED. The popular-name table maps that name to the Act of Aug. 16,
1954, ch. 736, and the source credits for 26 U.S.C. 7803 name the 1998 law that added it, not the 1954 Act, so no
Code section was found.

- **Fix:** an Act named "<heading> of <year>" is that Code title when the name less the year is the title's heading
  and the title's own notes give that name as the title's. Section N of the Act is then section N of the title. This
  is read from the index, not from memory. At 119-134 the only title it fits is 26 ("INTERNAL REVENUE CODE").
  - **What counts as the title's name** (review of #38): a mention is not enough, because title 26's notes compare
    the 1954 Code "with provisions of the Internal Revenue Code of 1939". A "may be cited as" sentence is not enough
    either: the same notes say the 1939 Code "may be cited as the 'Internal Revenue Code of 1939'". The rule takes
    the latest "<heading> of <year>" that the notes say "may be cited as" or "redesignated", plus any name the notes
    say was redesignated as that one. At 119-134 that gives 1986, and 1954, which was "redesignated the Internal
    Revenue Code of 1986". The 1939 Code falls to the normal Act path (UNCODIFIED, with its reason).
  - **A drafted parenthetical that disagrees** (review of #38): "Section 61(a) of the Internal Revenue Code of 1986
    (26 U.S.C. 62)" is now UNKNOWN, with both readings as candidates, as on the source-credits path. A parenthetical
    that names a note ("26 U.S.C. 61 note") counts as a disagreement too: it names the note, not the section. A
    parenthetical that agrees resolves as before. (M6 re-measured: unchanged.)
- **Tests:** `tests/unit/test_title_act.py` builds a synthetic title whose notes have the real index's shape: a
  current name, a redesignated earlier name, an older different code that "may be cited as" its own name, and a
  name that is only mentioned. Only the first two resolve. A disagreeing parenthetical is UNKNOWN, an agreeing one
  resolves, and a section the title lacks is UNKNOWN, as for a Code cite.
- **P.L. 119-139** (enrolled H.R. 997, at 119-134): 4 NOT_EXECUTED before. After: 2 CLEAN, 1 WARN and 1 CONFLICT.
  The CONFLICT, "striking 'and' at the end of subclause (I)" within one compound instruction, is an engine ordering
  issue, left for a later fix.
- **M6 tuning gate:** matched 568 -> 571, mismatched 330 -> 335, missed 312 -> 304, and match rate 0.4694 -> 0.4719.
  The substantive false-clean rate stays 0 of 373 CLEAN; the raw rate goes 0.1189 -> 0.118. `tests/oracle/m6_baseline.json`
  is updated. It also gains the two zero-valued `clean_off_target_*` fields the gate already writes. Re-measured after
  the review fixes: the same numbers, and the baseline is unchanged.

## M12: Packaging and review (2026-12-23, branch claude/m12)

What is new (docs/11-packaging.md):

- **summary.html**, the front page of every report folder (`src/ramseyer/summary.py`). Every instruction falls into
  exactly one of three buckets:
  - **Clean:** CLEAN, NOT_APPLICABLE, or accepted in review.
  - **Needs review:** WARN, AMBIGUOUS, ALREADY_EXECUTED or STALE_BASELINE, or a clean status that rests on a model
    reading.
  - **Broken:** everything else, including what was rejected in review.

  The page shows the counts, the release point, the input hash and the tool version. Each item that needs review
  shows its source text, its resolution candidates and any model note, with Accept, Reject or Undecided and a note
  field. It is self-contained: nothing loads from outside.
- **The review loop.** decisions.json maps an instruction id to accept or reject, a note, and the `source_sha` of
  the instruction's text (sha256, first 16 hex characters). A decision applies only to an item that needs review and
  whose text is unchanged. Any other decision is listed as not applied, with the reason, and never used:
  - an unknown id;
  - a decision without a `source_sha` (ids are positional, so such a decision could land on another instruction in
    a revised draft; review of #39);
  - changed text;
  - an item that does not need review;
  - a value other than accept or reject.

  A reject takes the instruction out of the run and re-runs the draft without it. Its row stays, as REJECTED with
  what the tool had read, under "Instructions not placed" in the print. Nothing is dropped. An accept counts the item
  as clean and keeps its status and note.
  - From the command line: `ramseyer analyze DRAFT --decisions decisions.json`. The summary page's "Save
    decisions.json" button writes the file.
  - In the app, each choice applies at once. It is saved as decisions.json beside the report, and analyzing the
    same draft again applies the saved choices.
- **The report folder** now also holds:
  - `ir.json`: the parsed instructions with release point, input hash and per-instruction status and bucket;
  - `run.log`: tool and Python versions, the release point and where its pin came from, timings, buckets and
    statuses, and the model fallback's calls and costs;
  - `decisions-applied.json`, when decisions were given.
- **The app**:
  - a Summary tab (the summary page, with its controls wired to the app), plus Ledger and flags, and All
    instructions;
  - the report folder's location;
  - a reminder when OLRC has a newer release point than this machine uses (checked at most once a day; offline
    shows "could not check"). Its **Update** button indexes the newest release point in the background, about 3
    minutes, while the app keeps working, then switches to it.
- **Keeping current.** `ramseyer sync --release current --update-pin` indexes the newest release point and records
  it in `var/local.toml`, a per-machine setting that is never committed. The repository's pin in ramseyer.toml is
  unchanged. Only the `ramseyer` command and the MCP server use the machine's pin. The gate and builder scripts
  always read ramseyer.toml's, so on an updated machine they still measure at 119-134, where their baselines were
  measured (review of #39). run.log says which pin an analysis used. `sync` now skips a release point that is
  already indexed (`--force` re-indexes it). Pruning never drops ramseyer.toml's pin, this machine's pin or the
  release point just indexed. Before the review fix, two or three weekly updates would have deleted 119-134.
- **The MCP tool `analyze_draft`** (in `ramseyer serve-mcp`): it takes a draft file path on this machine and runs
  the full pipeline. No model is called. It writes the report folder and returns the buckets, each item that needs
  review or is broken (with its source text and reason), and the folder's path.
- **Install and quickstart:**
  - `INSTALL.md`, a step-by-step guide for a non-programmer;
  - `scripts/install.sh`, which installs uv, Python 3.11 and ramseyer into `.venv`, indexes the Code, and makes a
    Desktop icon (a `.command` file on macOS, a `.desktop` file on Linux). It can also schedule the weekly update
    with cron (`--weekly-update`, Mondays 6:17 am).
  - a README quickstart;
  - `examples/` with two enrolled bills from GovInfo in bill XML (public domain), both enacted after 119-134:
    - H.R. 7730 (P.L. 119-142): 2 Clean;
    - H.R. 2478 (P.L. 119-159): 1 Needs review.

Measured on 2026-12-23 (`scripts/m12_gate.py`, writes `var/m12_gate.md`). The gate copies the repository's files
into a new folder, with an empty home directory and a PATH that has neither uv nor Python 3.11, and installs from
there:

| Check | Result |
| --- | --- |
| The clean copy holds only the repository's files (no .venv, var/ or .env) | PASS: 216 files |
| The installer runs from nothing: it fetches uv and Python 3.11, installs ramseyer and makes the icon | PASS |
| Running the installer again is safe | PASS |
| The quickstart command writes every report-folder file (12) | PASS: 20 s, Clean 2, Needs review 0, Broken 0 |
| Every output records tool version, release point and input hash | PASS: summary.html, run.log and run.json |
| `--decisions`: a reject (REJECTED, Broken, out of the print) and an accept (Clean) | PASS |
| The app writes the same full report folder, with the same counts as the command line | PASS |
| In the app, Reject applies at once, is saved in decisions.json and holds on re-analysis | PASS |
| The app shows a newer release point (or says it could not check) | PASS: 119-162not155 (December 12, 2026), against 119-134 |
| `serve-mcp` offers `analyze_draft` over stdio, and it writes the same report | PASS: 12 tools, same buckets |
| A non-programmer installs from INSTALL.md on their own machine and gets a first report in the app | PENDING: Espen |

The gate was run twice, with the same 10 of 10 PASS. The full run (`--full`) installs from nothing, including
downloading and indexing the Code (119-134), in 224 s. The default run reuses this machine's index (7 s install).
Unit tests: 546
pass. Among them, `tests/unit/test_review.py` (buckets, accept, reject, five kinds of decision that are not applied,
the report folder's files, the decisions-file round trip, a decision in force shown as chosen, and analyze_draft) and new cases in
`tests/unit/test_app.py` (`/decide`, the update reminder, release-point ordering, and the local pin).

Not done here:

- **Espen's install check** on their own machine (macOS). This is the second half of the M12 gate.
- **The one-click installer.** The spec says to build it only if the guide proves too fiddly.
- **The weekly update is cron only.** macOS runs cron jobs, but it may ask for Full Disk Access the first time.
  launchd would be the native route.
- **The app's Update button** was checked on the reminder, not by running a full update in the app. The
  `sync --release current` path it calls is the same one the installer's full run used.

## M13: Bill and amendment comparison (2026-12-24, branch claude/m13)

Plan and gate: `docs/07-comparative-print.md`, "Bill and amendment comparison" (gate set Dec 24, 2026; Espen may
change it). Verify-first findings: `records/verify-first.md`, "M13".

**What was built.**

- **Bill to bill** (`ramseyer/billcompare/compare.py`, `ramseyer compare A B`). Sections are aligned in four passes:
  1. the same text under any number (catches moved or renumbered sections);
  2. the same heading;
  3. the same number with similar text;
  4. the most similar pair.

  Each changed line gets a word redline (`compare.html`). Table-of-contents entries never start a section. The
  comparison must rebuild the second version exactly, or it is not written.
- **Amendment to bill** (`ramseyer/billcompare/amend.py`, `ramseyer amend BILL AMENDMENT --print PDF`). Works on
  the bill XML tree, in three forms:
  - whole-bill replacement;
  - structural changes ("Strike section 2(c).", "In section 3, strike subsection (f) and insert", "Strike sections
    324, 372, and 1118.", "At the end, add");
  - page and line changes, placed by aligning the printed PDF's numbered lines word by word with the XML (broken
    words rejoined, whole words only).

  Each instruction is APPLIED, NOT_FOUND, AMBIGUOUS, NOT_READ or TITLE, with a reason. Nothing is guessed: an
  instruction not applied leaves the bill as it was.
- **Effect comparison** (`ramseyer/billcompare/effect.py`, `ramseyer compare --effect`). Both versions are analyzed
  against the pinned Code, and their instructions are paired as same, run differently, changed (same Code section)
  or only in one version.
- **The app** has a Compare view (two files, optionally "apply as an amendment" and "effect"), served from its own
  report folder like the analysis.

**Answer key** (`scripts/build_m13_set.py`, manifest `tests/oracle/m13_set.json`). It holds House bills the Senate
amended where the House agreed to the Senate amendment as it stood, per congress.gov's action record: no `eah`, no
conference. Applying `eas` to `eh` should then give `enr`. The split is development = 117th and 118th Congresses
(27 bills) and held out = 115th, 116th and 119th (91 bills, plus H.R. 9237 of the 119th, whose House-passed XML is
not on GovInfo).

Texts are compared with spacing removed, since the XML's spacing is typesetting. A difference is counted as an
enrollment change, which no amendment can produce, only when it is one of these:

- typographic: punctuation, hyphens or case;
- our text is the Senate's inserted text word for word, and the enrolled text is not;

A concurrent resolution correcting the enrollment is noted in the report but excuses nothing.

**Gate, development set** (`scripts/m13_gate.py` -> `var/m13_gate.md`): **PASS**.

| Check | Measured |
| --- | --- |
| Bill to bill, nothing lost | 27 of 27 pairs |
| Enrolled text reproduced (>= 90%) | 24 match + 2 enrollment changes = 26 of 27 (96%) |
| No false clean | 0 |
| Every instruction not applied has a reason | 0 without (28 APPLIED, 3 NOT_READ) |
| Effect comparison complete | 27 of 27 pairs, 9,128 instructions, every one in exactly one row |
| `compare`, `amend` and the app's Compare view | all write their reports |

The two enrollment changes are the Senate's text, enrolled otherwise:

- H.R. 1319 (117th, American Rescue Plan): "applied be substituting" was enrolled as "by substituting", and a
  doubled "of 1965 of 1965" as one.
- H.R. 3237 (117th): the Senate's "The following sums are hereby appropriated" was enrolled as "That the following
  sums are appropriated".

The one miss is H.R. 2497 (117th). Three page-and-line instructions strike the opening words of a paragraph and insert
whole paragraphs in their place, or strike "(3) to end of line 20". They are reported as NOT_READ with that reason.

One finding during development: the first classifier counted H.R. 3237 as a false clean, because it required the
enrolled words to be in neither version. In fact they were the House's own earlier words, which the Senate had
replaced. The rule is now as above.

**Gate, held out** (`scripts/m13_gate.py --heldout` -> `var/m13b_gate.md`): **FAIL**. These held-out results are
measured only; the held-out cases were not used for tuning.

- *First measurement* (as run, before anything below):

  | Check | Measured |
  | --- | --- |
  | Bill to bill | 91 of 92: H.R. 9237's "XML" was GovInfo's HTML error page |
  | Enrolled text reproduced | 72 match + 9 = 81 of 92 (88%) |
  | False clean | 1: H.R. 3401 (116th) |

  The false clean is a markup artefact. The enrolled file wraps the opening "That" of an appropriations Act in an
  empty, unnumbered section, rendered "SEC..". The words are identical.
- *What changed after seeing it* (no change to the engine):
  - the set builder now checks that each download parses, and lists a file that does not as not downloaded;
  - the gate leaves out "SEC.." lines, which carry no text;
  - the enrollment rule became stricter, after checking the congress.gov record. The first rule had accepted
    differences that no record explains, such as H.R. 589 and H.R. 5334, below.
- *Second measurement* (not a clean held-out number, since the cases had been seen):

  | Check | Measured |
  | --- | --- |
  | Bill to bill | 91 of 91 |
  | Enrolled text reproduced | 72 match + 8 = 80 of 91 (88%) |
  | False clean | 2: H.R. 589 (115th) and H.R. 5334 (119th) |
  | Instruction statuses | 93 APPLIED, 2 AMBIGUOUS, 2 NOT_FOUND, 10 NOT_READ |

- *Third measurement, after review of #40* (not a clean held-out number either). The reviewer found three ways an
  instruction could be reported APPLIED while doing the wrong thing, or a difference excused without evidence. All
  three are fixed:
  - a page-and-line window could stretch across sections on scattered word matches;
  - "In section 3, strike subsection (f)" could delete a quoted Code subsection;
  - a correction resolution in the record excused every difference in that bill, unchecked against the
    resolution's content. It now excuses nothing.

  The "Senate's text" rule also no longer covers pure insertions or deletions, and the bill-to-bill check now
  rebuilds both versions, not only the second.

  | Check | Measured |
  | --- | --- |
  | Bill to bill | 91 of 91 |
  | Enrolled text reproduced | 72 match + 7 = 79 of 91 (87%) |
  | False clean | 3: H.R. 589 (115th), H.R. 2157 (116th) and H.R. 5334 (119th) |

  H.R. 2157 was counted as an enrollment change in the second measurement only because H. Con. Res. 45 corrected
  its enrollment. Development is unchanged: 26 of 27, 0 false clean.

  Two of the false cleans, H.R. 589 and H.R. 5334, are the enrolling clerk's conforming changes after a strike. H.R. 589: "Strike title IV.", and
  the clerk also dropped title IV's entries from the table of contents. H.R. 5334: "Strike section 1 and insert",
  and the clerk renumbered the rest. Applying the instruction as written leaves those entries and numbers. The
  shortfall below 90% is mostly page-and-line forms in the 115th Congress, which the development set (one
  page-and-line bill) did not exercise:
  - an insertion "after line 16" where no unit ends at that line;
  - "page 2, line 1" not found in two short prints;
  - "strike ... through the end of the matter following line 6";
  - an omnibus with five page-and-line instructions.

**Next round** (proposed; held-out findings are not fixed in this PR, to keep the tuning and measured sets apart):

- After a strike, warn when the table of contents still lists a struck provision, or when sections are no longer
  numbered in order (H.R. 589, H.R. 5334).
- Read the page-and-line forms above.
- Move the 115th Congress into development, and seal the 113th and 114th as the new held-out set.

Timing: the development gate takes about 25 minutes with the effect comparison (`--no-effect`: about 8).

## M13, second round (2026-12-25 to 26, branch claude/m13-round2)

Plan and gate: `docs/07-comparative-print.md`, "Second round" (Espen approved the plan on Dec 25, 2026).

**What was added.**

- **Conforming-change warnings** (`amend.conforming`). After the amendment is applied, the tool warns about:
  - a table of contents that lists a provision no longer there, or does not list one that is;
  - sections no longer numbered in order;
  - a reference to "section N of this Act" that is no longer there.

  Only warnings the amendment caused are reported, and none about the amendment's own inserted drafting. Nothing is
  changed. The warnings appear in `amend.html` and `amend.json`.
- **Page-and-line forms:**
  - whole printed lines struck, on one page or across pages, when they are exactly whole provisions (and the block
    inserted in their place);
  - "strike line X and all that follows through the end of the matter following line Y";
  - an insertion after a line where the provision numbered just before the inserted one ends;
  - an anchor word printed without phrase markup;
  - a quoted heading printed in capitals;
  - a line number printed a little above its text (short prints);
  - struck lines inside quoted matter, where the block quotes again.

  The rule throughout: placed only on exact evidence, otherwise AMBIGUOUS or NOT_FOUND with the reason.
- **Rendering:** words directly in a bill's body, outside any provision (an appropriations Act's opening, "The
  following sums in this Act are appropriated ..."), were dropped when rendering. They are now kept. None of the 102
  cached bills the earlier milestones' gates read has such words, so their measurements are unaffected.

**Gate, development** (115th to 119th Congresses, 118 bills; `scripts/m13_gate.py` -> `var/m13_gate.md`): **PASS**.

| Check | Measured |
| --- | --- |
| Bill to bill, nothing lost (rebuilt both ways) | 118 of 118 |
| Enrolled text reproduced (>= 90%) | 102 match + 10 enrollment changes = 112 of 118 (95%); first round on the same bills: 105 of 118 (89%) |
| No false clean | 0. Flagged 2: H.R. 589 (115th) and H.R. 5334 (119th), the two conforming-change false cleans of the first round |
| Every instruction not applied has a reason | 0 without |
| Effect comparison complete | 118 of 118 pairs, 19,944 instructions |
| `compare`, `amend` and the app's Compare view | all write their reports |

H.R. 2157 (116th), a first-round false clean, was the dropped opening words. It is now an enrollment change: our
"May 31, 2019" against the enrolled "June 14, 2019", which H. Con. Res. 45 directs.

Still not read on development:

- H.R. 2497 (117th): strike words and insert whole paragraphs;
- H.R. 366 (115th): "strike line 16 through page 14", with no line given on page 14;
- H.R. 7148 (119th): an omnibus with five instructions, including "strike the matter relating to division H".

**Sealed set** (113th and 114th Congresses, 65 bills; built after the fixes were committed, at 60a5174; measured
once; `m13_gate.py --sealed` -> `var/m13s_gate.md`): **FAIL**.

| Check | Measured |
| --- | --- |
| Bill to bill | 65 of 65 |
| Enrolled text reproduced | 47 match + 7 enrollment changes = 54 of 65 (83%) |
| False clean | 3: H.J. Res. 76, H.R. 1281 and H.R. 5021 (113th) |
| Instruction statuses | 72 APPLIED, 9 NOT_READ, 3 AMBIGUOUS, 1 NOT_FOUND, 1 TITLE |
| Effect comparison | 65 of 65 pairs, 3,894 instructions |

Causes, read after the measurement:

- **H.R. 1281:** the warning fired ("the table of contents does not list SEC. 12"), and the clerk added that
  entry. The gate flagged only lines we have and the enrolled text lacks, not the reverse. That is fixed after the
  measurement, and H.R. 1281 would now be flagged. The measured figures above stand.
- **H.J. Res. 76:** the joint resolution's opening words sit in a list item inside the Senate amendment. They are
  not placed where the enrolled text has them: a rendering gap of the same kind as H.R. 2157.
- **H.R. 5021:** a correction resolution is in the record, and correction resolutions excuse nothing.
- **Not reproduced because instructions were not read:**
  - Two bills, H.R. 4007 and H.R. 4194 (113th), are Senate amendments "in lieu of the matter proposed to be
    inserted": they amend a House amendment, not the House-passed bill. So `eh` + `eas` is not the right pair. The
    set builder should leave such bills out, and they are left in the measured number.
  - Forms not read yet:
    - "Strike section 4 of the bill and insert";
    - "On page 10 from line 8 through page 11 line 1, strike all and insert";
    - "On page 3, strike line 6 and all that follows through page 4 line 21" (no comma);
    - "strike everything up to the first period";
    - "strike the quotation marks and the second period".
  - Correctly not read: "At the appropriate place, insert", which does not say where.

**Next** (proposed): exclude amendments to a House amendment from the answer key; read the forms above; place
opening words held in a list item; and tie a correction resolution's text to the hunk it explains, as the first
round's review suggested. Every Congress from the 113th to the 119th has now been seen. A third round needs another
sealed set: the 110th to 112th Congresses, if GovInfo has their XML (to be checked first).

## M13, third round (2026-12-28, branch claude/m13-round3)

Plan and gate: `docs/07-comparative-print.md`, "Third round" (Espen asked for the round on Dec 28, 2026). Development
is the 113th to 119th Congresses; the sealed set is the 110th to 112th.

**What was fixed or added** (each from a second-round sealed failure, read after that measurement):

- **"In lieu of the matter proposed to be inserted"** (H.R. 4007 and H.R. 4194, 113th). The second round called
  these amendments to a House amendment. That was wrong: the Senate-reported bill (`rs`) shows the committee struck
  all after the enacting clause, so the Senate amendment replaces the whole text. It is read that way only when the
  reported bill shows it. The builder downloads `rs` for such bills. Both now reproduce the enrolled text exactly.
- **The answer key reads the House's last decision.** "Disagree to the Senate amendment" holds "agree to the Senate
  amendment", and the builder had matched it. That put H.R. 5021 (113th) in the second round's sealed set: the House
  disagreed, the Senate receded, and the House text was enrolled. It was one of the three false cleans. Such bills
  are now left out. The latest House action decides: H.R. 240 (114th) disagreed, then receded and concurred, and stays
  in.
- **Amendment forms:**
  - "strike section N of the bill and insert";
  - "on page N from line X through page P line Q, strike all and insert";
  - "strike line X and all that follows through page P line Q" (no commas);
  - "beginning on line N, strike ...", words that may run past that line;
  - "line X through line Y, strike everything up to the first period": carried out when the words are one run of
    text, or when they run from a provision's number to the period ending it (that provision is struck, H.R. 1233);
    AMBIGUOUS when a number or heading lies in the span otherwise (review of PR #42, which found it could strike a
    section's number or cut a heading off its sentence);
  - struck lines that end with a provision's heading and opening words, its sub-provisions staying, when the block
    ends with that same provision.
- **Page and line numbers are matched to the bill's own words**, not to words an earlier instruction inserted
  (H.R. 1233, 113th).
- **"Strike all after the first word"** keeps the first word when the bill's text opens with it ("That", H.J. Res. 76,
  113th). A list directly in the body, holding a resolution's opening words, is rendered.
- **Correction resolutions are carried out.** Their instructions are applied to our result:
  - section-based word changes and "at the end, add" are carried out;
  - a title correction is not compared;
  - page and line numbers of the enrolled print are NOT_READ.

  H.R. 2157 (116th) now matches outright, its H. Con. Res. 45 applied.
- Not done from the plan: "strike the quotation marks and the second period" (H.R. 208, 114th) is still not read.

**Gate, development** (113th to 119th Congresses, 182 bills; full run after the review fixes, with the effect
comparison): **PASS**.

| Check | Measured |
| --- | --- |
| Bill to bill, nothing lost | 182 of 182 |
| Enrolled text reproduced (>= 90%) | 155 match + 1 match after correction (H.R. 2157, 116th) + 17 enrollment changes = 173 of 182 (95%) |
| No false clean | 0; flagged 3 (H.R. 1281, 113th; H.R. 589, 115th; H.R. 5334, 119th) |
| Every instruction not applied has a reason | 0 without |
| Effect comparison complete | 182 of 182 pairs, 23,616 instructions |
| `compare`, `amend` and the app's Compare view | all write their reports |

Not reproduced on development, all with reasons:

- H.R. 208 and H.R. 3116 (114th): "At the appropriate place" does not say where;
- H.R. 2606 (115th): "At the end of the bill, add";
- H.R. 366 (115th), H.R. 2497 (117th) and H.R. 7148 (119th), as before.

**Sealed set** (110th to 112th Congresses; built after the fixes were pushed, at 0f1f057; measured once with
`m13_gate.py --sealed`, its cases not read before): **FAIL**.

- **The set:** 118 bills: 31 from the 110th, 50 from the 111th, 37 from the 112th. Another 25 bills were left out
  because GovInfo served an error page in place of a version's XML; they are listed in the manifest.

| Check | Measured |
| --- | --- |
| Bill to bill | 118 of 118 |
| Enrolled text reproduced | 78 match + 10 enrollment changes = 88 of 118 (75%) |
| False clean | 4: H.R. 3081 and H.R. 725 (111th), H.R. 3606 and H.R. 674 (112th) |
| Instruction statuses | 117 APPLIED, 48 NOT_READ, 6 AMBIGUOUS, 3 NOT_FOUND |
| Effect comparison | 118 of 118 pairs, 11,621 instructions (see the note below) |
| `compare`, `amend` and the app's Compare view | all write their reports |

**Effect comparison note.** The session's container was replaced between the development run and the sealed build,
and the replacement had no U.S. Code index. The single sealed run therefore reported the effect comparison as 0 of
118, with a missing-file error on every bill. The index was rebuilt (`ramseyer sync`), and that check alone was run
again; the figure above is from that run. It grades nothing against the enrolled text, so no measured figure above
changed.

Causes, read after the measurement:

- **Older drafting forms.** Most of the 30 not reproduced have instructions not read: 22 "a form not carried out",
  plus page-and-line wordings such as "after «...» insert", "strike «...» and insert: first ..." and "strike «...»
  and all that follows", and 3 instructions with no text. The 110th to 112th Congresses drafted differently from the
  113th on.
- **The false cleans:**
  - **H.R. 3606 and H.R. 674 (112th):** a title was struck and replaced, and the enrolled contents entry carries the
    new title's heading. Ours keeps the old heading, and no warning fires: the entry's link still resolves, and a
    contents heading that no longer matches its provision is not checked.
  - **H.R. 725 (111th):** the Senate's matter was enrolled reorganized, its division made a title and its sections
    renumbered 101 and so on.
  - **H.R. 3081 (111th):** the enrolled text has a short title ("Continuing Appropriations Act, 2011") that ours
    lacks; not yet traced.

**Review of PR #42** (changes requested, then fixed):

- The first-period rule, as above. Both of the reviewer's probes are unit tests.
- A correction is a title correction only when it names the bill's title ("Amend the title", "the title of the
  bill"), not whenever it contains "the title".
- The builder reads every page of a bill's actions and sorts them by date and time before taking the House's last
  decision. Rebuilt with it, the development set has the same 182 bills.
- The gate counts a bill that matches only once a correction resolution is carried out apart ("match after
  correction").
- The sealed result above stands as measured once, before these fixes, and was not measured again.

**Next** (proposed): read the older drafting forms; warn about a contents heading that no longer matches its
provision; trace H.R. 3081. The 110th to 112th Congresses would then join development, and a fourth round would need
another sealed set: the 108th and 109th Congresses, if GovInfo has their XML.

## M13, fourth round (2026-12-29, branch claude/m13-round4)

Plan and gate: `docs/07-comparative-print.md`, "Fourth round" (Espen asked for the round on Dec 29, 2026).
Development is every House bill where the House agreed to the Senate amendment, 110th to 119th Congresses. The
sealed set is the mirror case: Senate bills the House amended, where the Senate agreed to the House amendment, 110th
to 119th. Its answer key is the Senate-passed bill (`es`) plus the House amendment (`eah`) = the enrolled bill.

**What was fixed or added** (from the third round's sealed failures, read after that measurement):

- **Page-and-line instructions are rewritten into one standard wording, then read.** The rewriting handles commas
  left out or added, "thru", "lines 17–19", "between lines 16 and 17", "strike «x» insert", and inserted words left
  unquoted after "insert:" or held in a block of bare text.
  - New anchors: a mark named in words ("after the semicolon", "before the period"), "through the end period", "and
    insert a period".
  - New forms:
    - whole lines replaced by words (quoted, unquoted or in a continuation block);
    - words struck from inside one provision through whole provisions after it (H.R. 2056, 112th);
    - "strike section N and all that follows";
    - "In section N, strike «x» and insert «y»";
    - a title struck with its table-of-contents entries (H.R. 6523, 111th).
  - Words may run on past the line named (H.R. 5715, 110th). A printed "(B)(i)" matches the bill's "(B)" and "(i)".
  - Apostrophes match straight or curly, and quotation marks the bill carries as markup may be absent.
- **Words are replaced across inline markup within one provision**, all or nothing (H.R. 2944, 112th). "Each place
  it appears" checks every place before it changes any; before, it could stop half done.
- **Contents headings** (H.R. 3606 and H.R. 674, 112th): the warnings already named those lines. The gate's rule was
  too narrow, and now also accepts an enrolled line that a warning names. Both bills are flagged, not false cleans.
  No new warning was needed. The plan had expected one.
- **H.R. 3081 (111th), traced:** its short title is in an `<appropriations-small>` container, which the renderer
  left out. Bill comparison and the amendment report now render the headings and words of containers that are not
  provisions (in the body or inside a section), and lists inside provisions.
  - The first version of this change also changed the parser's reading. On the M4 gate, coverage fell from 0.9032 to
    0.8987, because law 119-74's account headings ran into its instructions. M8's golden render of 119-74 also
    changed.
  - So it is now an option used only by comparison. The parser's reading was checked byte for byte against the old
    renderer on 696 files, the 20 corpus laws among them: it is unchanged, and M4 to M12 do not move.
  - H.R. 3081 and H.J. Res. 76 (113th) now match.
- **H.R. 725 (111th), traced:** the enrolled bill departs from what both chambers passed (evidence in
  `records/verify-first.md`). It stays a false clean. Excusing it would be a hand-made exception to the answer key,
  which is Espen's decision, like an M6 editorial label.
- **Instructions with no text:** an empty instruction followed by a list numbered (1) is EMPTY (nothing to do, H.R.
  5350, 110th). Any other stays NOT_READ, "the instruction has no text".
- **Grading:**
  - A slip in the House's own text, which no instruction touched, corrected at enrollment counts as explained ("Not
    later the 180 days", H.R. 3606; "House of Representative", H.R. 6523). It must be one line, one place, at most
    three letters each way, with no digits.
  - So does a table with no words that the enrolled bill leaves out (H.R. 6523).
  - Unexplained passages are always listed in the report, not only the first six.
- **Each gate report names its commit**, and says when the tree had uncommitted changes (the reviewer's note on PR
  #42).
- **Speed:** page windows are aligned near the page named, and text pieces are found by bisection (checked to give
  the same piece as the old scan). Before, the largest 110th to 112th bills took minutes per instruction.
- **Builder:** dev and sealed modes. GovInfo answers a missing file with its "Page Not Found" page. That page is no
  longer kept as if it were the bill. Such bills are listed as "GovInfo has no XML".

**Gate, development** (300 bills: 31 from the 110th, 50 from the 111th, 37 from the 112th, 23 from the 113th, 41
from the 114th, 49 from the 115th, 26 from the 116th, 20 from the 117th, 7 from the 118th, 16 from the 119th; 27
more left out because GovInfo has no XML for one of their versions). Full run with the effect comparison, at commit
afa3214 (after the review fixes), nothing uncommitted; the run at 550fbce, before them, gave the same figures.
**FAIL** on one check.

| Check | Measured |
| --- | --- |
| Bill to bill, nothing lost | 300 of 300 |
| Enrolled text reproduced (>= 90%) | 244 match + 1 match after correction + 33 enrollment changes = 278 of 300 (93%); 1 of the enrollment changes rests on the slip rule (H.R. 6523, 111th) |
| No false clean | **1: H.R. 725 (111th)**; flagged 5 (H.R. 3606 and H.R. 674, 112th; H.R. 1281, 113th; H.R. 589, 115th; H.R. 5334, 119th) |
| Every instruction not applied has a reason | 0 without |
| Effect comparison complete | 300 of 300 pairs, 35,237 instructions |
| `compare`, `amend` and the app's Compare view | all write their reports |

None of the 182 bills of the third round's development set got worse. H.J. Res. 76 (113th) is now reproduced.

Not reproduced on development (17, besides H.R. 725 and the five flagged), all with reasons:

- **Instructions not read:**
  - 110th: H.R. 1195 (an instruction with no text).
  - 111th: H.R. 4872 (a redesignation), H.R. 6198 (words and provisions in place of lines), H.R. 714 (words struck
    and provisions inserted, end not stated).
  - 114th: H.R. 3116 and 115th: H.R. 2606 and H.R. 366 ("a form not carried out").
  - 117th: H.R. 2497 and 119th: H.R. 7148, as before.
- **AMBIGUOUS or NOT_FOUND:**
  - 110th: H.R. 2963 (the amendment quotes "Service," where the bill has "Service."), H.R. 5350, H.R. 5938.
  - 111th: H.R. 1061 (struck lines that include headings), H.R. 4573 ("relief" occurs twice).
  - 112th: H.R. 2867 (a line not in the print).
  - 114th: H.R. 208, as before.

**Sealed set** (Senate bills the House amended, 110th to 119th; built after the fixes were committed, at 550fbce;
measured once with `m13_gate.py --sealed` at ed4505b, its cases not read before; uncommitted at that run: this
record only): **FAIL** on one check.

- **The set:** 118 bills: 8 each from the 110th, 111th and 112th, 6 from the 113th, 17 from the 114th, 26 from the
  115th, 19 from the 116th, 13 from the 117th, 4 from the 118th, 9 from the 119th. Another 10 were left out because
  GovInfo has no XML for one of their versions; they are listed in the manifest.

| Check | Measured |
| --- | --- |
| Bill to bill, nothing lost | 118 of 118 |
| Enrolled text reproduced (>= 90%) | 103 match + 6 enrollment changes = 109 of 118 (92%) |
| No false clean | **2: S.J. Res. 22 (112th), S. 782 (115th)**; flagged 0 |
| Every instruction not applied has a reason | 0 without |
| Effect comparison complete | 118 of 118 pairs, 12,780 instructions |
| `compare`, `amend` and the app's Compare view | all write their reports |
| Instruction statuses | 111 APPLIED, 48 NOT_READ, 1 TITLE |

Causes, read after the measurement:

- **The false cleans:**
  - **S. 782 (115th):** the enrolled text carries S. Con. Res. 28, a correction resolution with two changes. One was
    not carried out: the words it strikes ("42 U.S.C. 17601 et seq.") sit inside a citation's markup in the bill.
    This round's markup-crossing replacement is not yet used for correction resolutions. The gate counts a bill
    whose record shows a correction it could not carry out as a false clean, by design.
  - **S.J. Res. 22 (112th):** the enrolled resolution has an extra unnumbered section holding only "That", the end of
    the resolving formula. Neither the Senate's text nor the House amendment has it, so it was added at enrollment.
- **Not reproduced, with reasons (7):**
  - S. 612 (114th), S. 139 (115th), S. 1071 (119th): the House's "Strike out all after the enacting clause and
    insert:" and its text are read as two instructions (the instruction with no matter, and a block with no
    instruction), so neither is carried out.
  - S. 896 (111th) and S. 4668 (119th): the House's page-and-line wordings ("Page 2, line 2, strike ...", "Strike
    page 72, line 9 through page 86, line 2, and insert") are not read. The reader knows the Senate's "On page ...".
  - S. 1083 (115th): words changed in a Code section "as proposed to be added by section 1(2) of the Senate
    engrossed bill".
  - S. 1130 (116th): "Strike all after section 1 and insert the following".

What this set measured that development did not: amendments drafted by the House. 103 of the 118 bills match
exactly. None of the House's page-and-line wordings was read.

**Review of PR #43** (changes requested, then fixed):

- The instruction rewriting changed the words an instruction inserts when they were unquoted ("2019-2020" became
  "2019 through 2020"). Those words are now cut from the instruction as written, before it is rewritten.
- The slip rule excused a removed "not", "or" changed to "and" and "No" changed to "Any". It now compares the lines
  with their spacing: the same words but one, changed by at most three letters at the end of that word, never a word
  such as "not", "or", "no", "any" or "shall". A changed beginning ("ineligible" to "eligible", "increase" to
  "decrease", "includes" to "excludes", found at the second review) is never a slip. The bills resting on the rule
  are counted apart in the gate's summary. Rerun at 9e69851 without the effect comparison: the same figures.
- The "no text" table marker now appears in the comparison reading only, so the parser's reading is truly unchanged
  (checked again byte for byte, 997 files).
- The sealed result above stands as measured once, before these fixes, and was not measured again.

**Next** (proposed): read the House's page-and-line wordings; pair "strike out all after the enacting clause" with
its block when they are separate; carry out correction resolutions across markup. A fifth round would need another sealed
set; none is left in the 110th to 119th Congresses with XML, so it would be the 120th Congress as it comes, or a
different kind of case (conference reports).

## M13, answer-key exception for H.R. 725 (111th)

Espen decided on 2026-12-29 that H.R. 725 (111th) counts as an answer-key exception. Its enrolled bill (Pub. L.
111-211) departs from what both chambers passed: evidence in `records/verify-first.md`, fourth round.

- The exception is in `tests/oracle/m13_exceptions.json`, with the decision, the reason and a fingerprint: a hash of
  the enrolled reading and ours. It holds only while the difference is the one decided on. If either side changes,
  the bill is a false clean again, marked "its answer-key exception lapsed".
- An excepted bill is not counted as reproduced: the 90% figure does not move. It only leaves the false-clean list.
- The sealed set's result stands as measured once; it had no excepted bill.

Development gate, full run with the effect comparison, at commit 6bfba79 (uncommitted at that run: this record and
docs/07 only). **PASS** on all six checks.

| Check | Measured |
| --- | --- |
| Every pair compares with nothing lost | 300 of 300 |
| Enrolled text reproduced (>= 90%) | 278 of 300 (93%), unchanged; 1 rests on the slip rule (H.R. 6523, 111th) |
| No false clean | 0; flagged 5; answer-key exception 1 (H.R. 725, 111th), not counted as reproduced |
| Every instruction not applied has a reason | 0 without |
| Effect comparison | 300 of 300 pairs, 35,237 instructions |
| Tools write their reports | ok |
