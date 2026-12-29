# 6 Comparative print

The print shows existing law with the bill's changes marked. It is rendered directly from the dry-run edit list, so it cannot disagree with the analysis.

## Two styles

- **Working redline.** Struck text and underlined new text, for your own review.
- **Committee convention.** The House (Ramseyer) and Senate (Cordon) comparative prints show omitted text in black brackets and new text in italics, with unchanged existing law in roman type. Verify the current rule text (House Rule XIII, clause 3(e); Senate Rule XXVI, paragraph 12) against a recent committee report before claiming compliance.

## Contents

1. Header: bill identifier or file name, input hash, release point, generation time, tool version
2. Summary box: counts of CLEAN, WARN and unresolved instructions, with links
3. Each changed section: heading, citation, and either the full section or the changed unit plus N units of context (configurable)
4. Statutory note changes, shown separately
5. Uncodified provisions, listed at the end with the Act text they amend
6. A visible marker on every instruction that is not CLEAN

## Rendering

- Build from the edit list (span operations), not from a text diff; use a diff only to render REDESIGNATE reflow
- HTML with CSS for screen and print
- DOCX through python-docx with real strike, underline, italic and bracket formatting, so staff can paste it into a committee document

## Tests

- Stripping the markup recovers exactly the pre-amendment text, and applying the changes recovers exactly the post-amendment text
- Golden-file renders for five corpus laws
- A non-CLEAN instruction always appears with its marker

## Two displays (added Oct 29, 2026)

Each provision gets the display that fits it. Most bills mix both, so the choice is made per provision, not per bill.

| Provision | Display | Shows |
| --- | --- | --- |
| Amends existing text | Redline in context | The existing law with struck and inserted text, Ramseyer style |
| Creates new statute (a new section, chapter or free-standing program) | Structure and placement | The new provisions as structure; where they would sit (after section X of chapter Y, or an estimated classification, labelled as an estimate); the existing law they lean on (definitions used, cross-references, conforming amendments) |

**Answer key.** Committee reports carry a "changes in existing law" print (Ramseyer in the House, Cordon in the Senate) for reported bills that are not yet law. It is published on GovInfo (CRPT) as PDF and text. Collect a sample, extract the redlines and grade ramseyer on those bills before building the print. USLM 2.1.1 proposes `changesInExistingLaw` with `deletedText` and `addedText`; use it as the model for the output format.

**Closest analog.** The House Comparative Print Suite (compare.house.gov, House staff since October 2022) shows how a bill changes current law, bill-to-bill differences and how an amendment changes a bill. Bill-to-bill and amendment-to-bill comparison is M13.

## Bill and amendment comparison (M13, scheduled Dec 24, 2026)

Two more views, after the House Comparative Print Suite:

- **Bill to bill.** Two versions of a bill, for example as introduced and as reported, or as passed by the House and
  as amended by the Senate. Sections are aligned between versions, including renumbered and moved sections, with a
  word-level redline inside each section, and added and dropped sections listed. Beside it is the **effect
  comparison**: what each version does to current law, Code section by Code section (the same instruction run in
  both, or only in one, or run differently).
- **Amendment to bill.** An amendment applied to the bill it amends, giving the bill as amended with each
  amendment instruction's status: applied, not found, ambiguous or not read. Three forms:
  - a whole-bill replacement ("strike all after the enacting clause and insert");
  - section-based changes ("in section 2(b), strike ... and insert ...", "strike section 4", "insert after section
    3 the following");
  - page-and-line changes ("on page 8, line 14, strike ..."), placed using the printed bill's own page and line
    numbers.

  As for the Code, nothing is guessed: an instruction that cannot be placed exactly is reported with its text and a
  reason, never dropped.

**Answer key.** GovInfo publishes, for a House bill the Senate amended, the House-passed text (`eh`), the Senate
amendment (`eas`) and the enrolled text (`enr`). When the House agreed to the Senate amendment unchanged, `eh` with
`eas` applied must equal `enr` word for word. Those cases are found automatically, with no hand labels: the
enrolled text equals the amended text, or the record shows concurrence. Bills that went back and forth need the
House amendment to the Senate amendment (`eah`) too, and are used only when every step is published.

**Gate (set Dec 24, 2026; Espen may change it):**

1. **Bill to bill:** on every version pair in the set, the comparison loses nothing. Rebuilding the second version
   from the first plus the comparison gives the second version exactly, and every section of each version appears
   once (matched, added or dropped).
2. **Amendment to bill:** on the development set (117th and 118th Congresses), applying `eas` to `eh` reproduces
   `enr` in at least 90% of the concurred cases. **No false clean:** a case where every amendment instruction is
   marked applied but the result differs from `enr` must not happen (0 cases). Every instruction that is not
   applied carries a reason.
3. **Held out:** the same, measured once on the 119th Congress and on the 115th and 116th, not used for tuning.
4. **Effect comparison:** every instruction of both versions appears in it (never drop).
5. **One command and the app:** `ramseyer compare A B` and `ramseyer amend BILL AMENDMENT` each write a report
   folder, and the app has a Compare view.

### Second round (set Dec 25, 2026; Espen approved the plan; Espen may change it)

The first round's held-out Congresses (115th, 116th, 119th) were looked at, so they join development. A fresh set is
sealed: the 113th and 114th Congresses. It is downloaded only after the fixes are finished, measured once, and its
cases are not read before measuring. Its result is reported as it comes.

What is added:

- **Conforming-change warnings.** After a strike, an insertion or a redesignation, the tool warns about:
  - a table of contents that still lists a struck provision, or does not list an inserted one;
  - section numbers no longer in order;
  - a reference in the bill to a provision that is no longer there.

  It does not make those changes, because the amendment's text does not say to.
- **More page-and-line forms**, the ones the first round could not read:
  - an insertion after a line that ends inside a paragraph;
  - "strike line X and all that follows through the end of the matter following line Y";
  - page and line numbers in short prints;
  - striking a paragraph's opening words and inserting whole paragraphs.

**Gate, second round:**

1. Bill to bill, as before: nothing lost on any pair, rebuilt both ways.
2. Development (115th to 119th Congresses): at least 90% reproduced and no false clean.
   - A difference that a warning names counts as **flagged**: not reproduced, and not a false clean, because the
     tool told the reader.
   - A difference that no warning names, in a bill where every instruction was applied, is a false clean.
   - A correction resolution still excuses nothing.
3. Sealed set (113th and 114th Congresses): the same bar, measured once.
4. and 5. As before: the effect comparison drops no instruction, and the commands and the app write their reports.

### Third round (set Dec 28, 2026; Espen approved going ahead; Espen may change it)

The second round's sealed Congresses (113th, 114th) were looked at after measuring, so they join development:
development is now the 113th to 119th Congresses. A fresh set is sealed: the 110th to 112th Congresses (GovInfo has
their XML and PDF, checked first; see `records/verify-first.md`). It is downloaded only after the fixes are committed,
measured once, and its cases are not read before measuring. Its result is reported as it comes.

What is fixed or added, from the second round's sealed failures:

- **"In lieu of the matter proposed to be inserted."** The second round took this for a Senate amendment to a House
  amendment. It is not: the Senate committee's amendment struck all after the enacting clause, and the Senate's own
  amendment replaces the committee's matter (the Senate-reported bill shows it). It is read as a whole-text
  replacement only when the reported bill shows that; otherwise it stays NOT_READ.
- **The answer key reads the House's last decision.** "Disagree to the Senate amendment" no longer counts as
  agreeing, and the latest House action on the Senate amendment decides (a House that disagreed and later receded
  and concurred has agreed).
- **More amendment forms:**
  - "strike section N of the bill and insert";
  - "on page N from line X through page P line Q, strike all and insert", and the same without commas;
  - "strike everything up to the first period";
  - "strike the quotation marks and the second period".
- **Opening words held in a list item** (a joint resolution's "the following sum is appropriated") are rendered where
  the enrolled text has them.
- **Correction resolutions.** When a concurrent resolution directs the clerk to correct the enrollment, its
  instructions are applied to our result, the same way as the amendment's. A difference that the corrected result
  then reproduces counts as reproduced. A correction resolution that is not read still excuses nothing.

**Gate, third round:** the same as the second round's, with development = 113th to 119th Congresses and the sealed
set = 110th to 112th Congresses: at least 90% reproduced and no false clean on each, the sealed set measured once.

### Fourth round (set Dec 29, 2026; Espen asked for the plan; Espen may change it)

The third round's sealed Congresses (110th to 112th) were looked at after measuring, so they join development:
development is now every House bill the House agreed to the Senate's amendment to, 110th to 119th Congresses (300
bills).

**The fresh sealed set is the mirror case.** The 108th and 109th Congresses were the plan, but GovInfo has no XML
for any of their bill versions, only text and PDF (checked first; see `records/verify-first.md`). Measuring them
would need a separate text reader. That is a different tool, and the result would measure that reader, not this
one. The sealed set is instead **Senate bills the House amended and the Senate agreed to the House amendment**,
110th to 119th Congresses. The answer key is the same equation with the chambers swapped: the Senate-passed bill
(`es`) plus the House amendment (`eah`) equals the enrolled bill. GovInfo lists about 170 House amendments to Senate
bills in those Congresses, all with XML. None of them has been read. These cases test something new: amendments
drafted by the House, whose page and line numbers name the Senate's print. As before, the set is downloaded only after
the fixes are committed, measured once, and its cases are not read before measuring. Its result is reported as it
comes.

What is fixed or added, from the third round's sealed failures:

- **Page-and-line instructions read by grammar, not by a list of wordings.** Most of the sealed set's 30 failures are
  page-and-line instructions in wordings the reader did not have, for example:
  - "strike «x» and insert: words" with the inserted words unquoted;
  - "after «x» insert:" and "before the period insert";
  - "after line N insert:";
  - "strike lines N and N";
  - "line N through page P line Q strike and insert".

  One reader will take an instruction apart: the place (page, line or lines, through page and line), the anchor (a
  quoted phrase, the period, the comma, "all that follows"), the verb (strike, insert, strike and insert) and the
  matter. It replaces the separate wording patterns, which stay as its tests.
- **A contents heading that no longer matches its provision is a conforming-change warning.** In H.R. 3606 and
  H.R. 674 (112th), a title was struck and replaced, and the enrolled table of contents carries the new heading. Ours
  kept the old one, and no warning fired, because the entry still pointed to a real provision.
- **H.R. 725 and H.R. 3081 (111th) are traced** before anything is built for them. In H.R. 725 the Senate's matter
  was enrolled reorganized (its division made a title, its sections renumbered); H.R. 3081 has a short title in the
  enrolled text that ours lacks.
- **Instructions with no text** (three in the sealed set) are looked at: an instruction carried as an image, a
  table or a form not rendered stays NOT_READ, with its reason named.
- **The record names the commit of each measured run** (the reviewer's note on PR #42).

**Gate, fourth round:** at least 90% reproduced and no false clean on development (110th to 119th House bills) and,
separately, on the sealed set (Senate bills, 110th to 119th), the sealed set measured once. The other M13 checks
stay as they are.

**What was done in the fourth round** (Dec 29, 2026; measured results in `records/milestones.md`):

- The page-and-line reader first rewrites each instruction into one standard wording (commas, "thru", "lines
  17–19", "between lines 16 and 17", "strike «x» insert", unquoted words after "insert:" or in a block of bare text),
  then one set of patterns takes apart place, anchor, verb and matter. New anchors: a mark named in words ("after
  the semicolon"), "through the end period", "and insert a period". New forms: whole lines replaced by words;
  struck words running from one provision through whole provisions after it; a title struck with its contents
  entries; "strike section N and all that follows".
- Words are replaced across inline markup inside one provision (a quoted term inside the struck words), all or
  nothing. "Each place it appears" checks every place before changing any.
- The contents-heading case (H.R. 3606 and H.R. 674, 112th) needed no new warning: the warnings already named the
  lines. The gate's rule was too narrow; it now also counts an enrolled line that a warning names. Both bills are
  now flagged, not false cleans.
- H.R. 3081 (111th) was traced: its short title sits in an `<appropriations-small>` container, which the renderer
  left out. Bill comparison and the amendment report now render the headings and words of such containers (and
  lists inside provisions). The parser's reading is unchanged, checked byte for byte on 696 files, so M4 to M12 do
  not move. H.R. 725 (111th) was traced: the enrolled bill departs from what both chambers passed (evidence in
  `records/verify-first.md`). Espen decided (2026-12-29) to count it as an answer-key exception: not reproduced,
  not a false clean, pinned to the exact difference (`tests/oracle/m13_exceptions.json`).
- An instruction with no text before a list numbered (1) is EMPTY: nothing to do. Any other empty instruction stays
  NOT_READ ("the instruction has no text").
- Two grading rules were added. A slip in the House's own text, which no instruction touched, corrected at
  enrollment (one line, one place, at most three letters, no digits: "Not later the 180 days"). And a table with no
  words that the enrolled bill leaves out.
- Every gate report names the commit it ran at, and says when the tree had uncommitted changes.
- Speed: page windows are aligned near the page named, and text pieces are found by bisection. The largest
  110th to 112th bills took minutes per instruction before.
