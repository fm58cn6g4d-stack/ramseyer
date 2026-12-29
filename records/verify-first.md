# Verify-first findings

Each item flagged "verify first" in `docs/`, checked against the live source before use.

## M0 (checked 2026-10-27, release point 119-134)

| Item | Finding | Source |
| --- | --- | --- |
| Per-title XML zip URL pattern | `download/releasepoints/us/pl/{congress}/{law}/xml_usc{NN}@{congress}-{law}.zip`, relative to `https://uscode.house.gov/`. `NN` is a zero-padded title number with an `a` suffix for appendices (`05a`, `11a`, `18a`, `28a`, `50a`). All titles: `xml_uscAll@{label}.zip` (108.7 MB at 119-134). Other formats swap the `xml_` prefix for `htm_`, `pcc_`, `pdf_`. 58 per-title XML links at 119-134 (no title 53). | https://uscode.house.gov/download.html |
| Release point page location | The plan's old `download/download.shtml` path now returns 404. The page is `download.html`; the root `/` redirects to `browse.html`. The label is in `<h3 class="releasepointinformation">Public Law 119-134</h3>`; the date is in `p.releasepointdescription` ("current through Public Law 119-134 (October 20, 2026)"). Prior release points: `priorreleasepoints.html` (not yet parsed; needed in M3). | same |
| USLM identifier format | Confirmed as expected: sections carry `identifier="/us/usc/t4/s1"`; title root `<uscDoc identifier="/us/usc/t4">` in namespace `http://xml.house.gov/schemas/uslm/1.0` (schema USLM-1.0.15). Chapters use `/us/usc/t4/ch1`. `meta/docPublicationName` is `Online@119-134`, which gives a second, in-file release point stamp. Each zip holds one member (`usc04.xml`). | `xml_usc04@119-134.zip` |
| Classification table structure | Index at `classification/tables.html` (not `.shtml`) links `tbl119pl_1st.html`, `tbl119pl_2nd.html` (Public Law order) and `tbl119cd_*` (Code order). The rows are fixed-width text in a `<PRE>` block, not an HTML table. Columns: Title, Section, Description, Pub. L., Sec., Stat. page. Quirks found: the Stat. page can be a range (`762-764`), and a quoted new-section label can run into the page column with no space (`7201(c)(1) "Subchapter I"1677`). The parser takes column starts from the header line and raises on any line it cannot fit. 119th 1st session: 3,049 rows; 2nd session: 647 rows, PL 119-70 to 119-134. | https://uscode.house.gov/classification/tables.html |
| Temporary site format | Every OLRC page carries "currently operating in a temporary format" (2026-10-27). Fetchers are small and pinned by fixture tests in `tests/unit/test_olrc.py`. | all OLRC pages |
| Congress.gov API | Needs an api.data.gov key. The shared `DEMO_KEY` returns 429 OVER_RATE_LIMIT, and a missing key returns 403. Verified with a key on 2026-10-28: `/bill/119/hr/1/text` lists 6 text versions. Each version offers `Formatted XML` (GPO bill DTD, root `<bill>`), and some also offer `United States Legislative Markup` (`*_uslm.xml`, namespace `http://schemas.gpo.gov/xml/uslm`). The Public Law version has only the USLM form (`PLAW-119publ21_uslm.xml`). `congress.xml_urls` picks a format by name, never by position. | https://api.congress.gov/v3/ |
| Congress.gov bill text files | Downloadable without a key at `https://www.congress.gov/{congress}/bills/{type}{number}/BILLS-{congress}{type}{number}{version}.xml`. The same file is at `https://www.govinfo.gov/content/pkg/BILLS-.../xml/BILLS-....xml` (byte-identical size for 119 hr 1 enr: 1,754,658). | direct fetch |
| govinfo bulk data | JSON listings at `https://www.govinfo.gov/bulkdata/json/{collection}/{congress}/{session}/{type}`, no key. Each entry has `link`, `size`, `fileExtension`. `PLAW/119/public` lists 132 entries. | direct fetch |

## M1 (checked 2026-10-28, release point 119-134)

| Item | Finding |
| --- | --- |
| All-titles XML zip | 58 members, 698 MB uncompressed. Member names mix case: `usc05A.xml`, but `usc11a.xml` |
| Appendix titles | 5a, 11a, 18a, 28a and 50a use a top-level `<appendix identifier="/us/usc/t5a">` in place of `<main>`. Court rules use identifiers such as `/us/usc/t18a/courtRules/Crim/rule1`, and some 11a rules have no title in the identifier (`/us/usc/ptI/rule1002`). 18a compiled Acts use `/us/usc/t18a/pl/91/538/s1` (no U.S.C. citation form) |
| Section-number dashes | 5,416 section identifiers use an en dash (`s136a–2`); none use an ASCII hyphen |
| Multi-section and range identifiers | A single `section` element can carry several identifiers separated by spaces (`/us/usc/t2/s3 /us/usc/t2/s4`) or a range (`/us/usc/t2/s1001...1004`). The index stores every identifier. Ranges are not expanded, so "2 U.S.C. 1002" returns not_found; the resolver (M5) must check ranges |
| Unidentified sections | Sections quoted inside notes have no identifier and are not Code sections. The repealed or transferred stubs of appendix compiled Acts (5a, 18a) also have none. The index gives them synthetic identifiers marked `~` (`synthetic=1`) |
| Markup error | 25 U.S.C. 5329 contains a model agreement whose "SECTION 1." is marked up as a real section claiming `/us/usc/t25/s1`. Sections nested inside sections are not indexed; their text stays with the enclosing section (`load_issues`) |
| Duplicate section numbers | 15 section identifiers occur twice (e.g. 10 U.S.C. 130g). Lookups return `ambiguous`, never one of them |
| Status values | current 51,009; repealed 5,131; omitted 2,037; transferred 1,911; renumbered 368; vacant 17; reserved 16; unknown 1 (sections) |
| Ref hrefs | `/us/pl/{congress}/{law}/[dX/][tX/]s{sec}/...`, `/us/stat/{vol}/{page}`, `/us/act/{date}/ch{n}/s{sec}`, `/us/usc/...`. Footnote markers are `<ref class="footnoteRef">` with no href |
| Soft hyphens | The XML contains U+00AD ("Psycho\xadtropic"). `text_plain` strips them; the stored section XML keeps them |
| XHTML edition | Independent per-title listing via `<!-- itempath:... -->` comments: "Sec. N", "Secs. 3, 4", "[Sec. 2" for repealed, "130g_2" for duplicates. One section can span two documents (18a § 2). Three files contain GPO locator escapes (`\xffAE1`) that are not valid UTF-8 |

## M2 (checked 2026-10-28)

| Item | Finding |
| --- | --- |
| Section pages on uscode.house.gov | The site is still in its temporary format. A section lives at `https://uscode.house.gov/us/usc/{release point}/t{title}/s{section}/`, e.g. `/us/usc/119-134/t4/s1/`; the unversioned `/us/usc/t4/s1/` is the current one. The section number uses an ASCII hyphen (`s1395w-22`); an en dash returns 404. Multi-section stubs live at their first number (`/t2/s3/` shows "§§3, 4"). The old `view.xhtml?req=granuleid:...` links return 404 |
| Page structure | `<span class="lawsInEffect">Text contains those laws in effect through Public Law 119-134 (October 20, 2026).</span>`, `<h3 class="section-head">`, body in `statutory-body*` elements, then `<p class="source-credit">`, then notes. The page inserts U+2060 (word joiner) before em dashes |
| MCP Python SDK | Version 2.3.0: `FastMCP` is now `mcp.server.mcpserver.MCPServer`, and `CallToolResult.structured_content` is snake_case. Tools run in a worker thread, so the read-only SQLite connection uses `check_same_thread=False` |

## M3 (checked 2026-10-28)

| Item | Finding |
| --- | --- |
| Prior release points | `https://uscode.house.gov/priorreleasepoints.html` lists 24, from 119-134 back to 119-73not60 (January 23, 2026). Each entry is `<a class="releasepoint" href="download/{label}.html">Public Law {label} ({date}), affecting titles ...</a>`. Older labels (e.g. `download/118-158.html`) return 404. A release point page has the same layout as `download.html`, with zips under `download/releasepoints/us/pl/{congress}/{law}/` |
| "Except" release points | `119-73not60` (through 119-73 except 119-60) and `119-102not101` exist. The label carries the exception, and so do the zip names (`xml_usc49@119-73not60.zip`). The "not" release point comes before the plain one, which is the first to include the held-back law |
| Newer release point | 119-136 (October 22, 2026) is now current. The pin stays at 119-134 until a deliberate re-index |
| Congress.gov law endpoint | `/v3/law/{congress}/pub/{number}` returns `bill.type`, `bill.number` and `bill.title`; e.g. 119-75 is H.R. 7148 |

## M5 (checked 2026-10-28)

| Item | Finding |
| --- | --- |
| Popular Name tool | `https://uscode.house.gov/popularnames/popularnames.html` is one 8 MB page with 13,661 names. Each entry is `div.popular-name-table-entry` > `p.popular-name` plus one or more `p.popular-name-information[content-type=cite]`, whose `t3searchkey` is a public law ("107-188") or year:chapter ("1944:373"), with `datekey` the enactment date. Each entry also has a `release-point` attribute (119-136 on the day fetched) |
| Positive-law titles | The browse page marks positive-law titles with "*" ("This title has been enacted as positive law. However, any Appendix to this title has not been enacted"). Its 27 titles (1, 3, 4, 5, 9, 10, 11, 13, 14, 17, 18, 23, 28, 31, 32, 35, 36, 37, 38, 39, 40, 41, 44, 46, 49, 51, 54) are exactly the titles whose XML has `is-positive-law = yes` |
| Source-credit links | For Acts cited by date and chapter, the credit link is `/us/act/1944-07-01/ch373` with no section. The Act section appears only in the credit text ("title III, §317U, as added …"). Links for public laws carry the full path (`/us/pl/116/94/dN/tI/s404/b`) |
| Act text in notes | Statutory notes that carry an Act section's text open with its citation and "provided that:" ("Pub. L. 116–283, div. A, title V, § 589, Jan. 1, 2021, …, provided that:"). Notes on a chapter heading are what OLRC cites as "note prec. <first section>" |
| Delayed amendments | An amendment with a delayed effective date is not executed at the next release point. It appears as an "Amendment of Section" note ("provided that, effective one year after Dec. 18, 2025, this section is amended as follows: …") |

## M6 (checked 2026-10-28 on the oracle corpus)

| Item | Finding |
| --- | --- |
| Heading ".—" | Follows the amended unit's existing style, not the title. 15 U.S.C. 2625(b) (title 15, not positive law) keeps ".—"; other subsections of the same section have none |
| Heading case | In positive-law titles, subsection headings are title case. Prepositions such as "With", "From" and "Under" are capitalized. The part after a hyphen is lowercase in 210 of 378 cases, so it is left as drafted. Paragraph and lower headings are sentence case: OLRC printed "Senior leader of the coast guard" for the bill's "Senior leader of the Coast Guard". In non-positive titles, OLRC also fixes case editorially ("Sunshine act", "PDP sponsors"), which is unpredictable |
| Footnotes | Two markups: `<ref class="footnoteRef">n</ref><note type="footnote">…` and ` <sup>n</sup>`. OLRC removes a footnote attached to words an amendment replaces (10 U.S.C. 139a, "section 2334"). It adds "So in original" footnotes where an amendment leaves an odd result |
| Bracketed cites | OLRC's "[42 U.S.C. 5121 et seq.]" after an Act name disappears when the Act name is struck (42 U.S.C. 5306, 5321) |
| Delayed effective dates | 119-60 § 6404(g) delays § 6404(c) by 180 days. At R_after, 50 U.S.C. 3025 shows an "Amendment of Subsection (c)" note, while the same section's immediate amendment (§ 6402(c)(2)(A)(i)) is executed |
| Codification | 119-60 § 3111 enacts the Atomic Energy Defense Act as 10 U.S.C. 6101 ff. OLRC's text differs from the bill's quoted text: some paragraph headings are absent ("(1) Not later than …" where the bill has "(1) Initial briefing.—"), and later amendments in the same bill to the AEDA's title 50 sections are carried in |
| OLRC deviations from the enrolled text | "section section 3221" (10 U.S.C. 139a); "18 months" without the apostrophe (46 U.S.C. 7307–7309); an insertion at "regular component" where the law says "reserve component" (37 U.S.C. 204(h)(1)); a SAFE Port Act provision placed in 46 U.S.C. 70001 as subsection (l). These are labelled editorial in `tests/oracle/labels.json` |

## M6b (checked 2026-10-28)

| Item | Finding |
| --- | --- |
| Older Code snapshots | OLRC's prior release points start at 119-73not60 (January 2026). Guessed URLs for annual archives (`download/annualhistoricalarchives/...`, `download/annualtitlefiles.shtml`) return 404, and `download.html` links only "Prior Release Points" |
| govinfo annual editions | `api.govinfo.gov/packages/USCODE-{year}-title{N}/summary` exists (e.g. `USCODE-2024-title49`, dateIssued 2024-12-31), with txt, pdf, zip, mods and premis links but no USLM link. The title 49 zip is 265 MB; the download through the proxy cut off at 202 MB |
| Free-standing provisions | The Code's editors classify free-standing bill sections as new Code sections (classification row "new", no amending instruction): 119-94 § 2 -> 34 U.S.C. 51101, 119-129 § 2 -> 15 U.S.C. 45g |
| New Act sections | A new Act section gets an editor-assigned Code number: Federal Power Act § 37 "after section 36 (16 U.S.C. 823g)" -> 16 U.S.C. 823h; Social Security Act § 714 -> 42 U.S.C. 915 |

## Held-out sources suggested by Espen (checked 2026-10-28)

| Source | Finding |
| --- | --- |
| uscode.ecfr.io (`/api/v1/titles`, `/search`, `/section`; MCP at `/mcp`) | Free, no key. It serves only its current OLRC release: 119-134 on 2026-10-28, ingested the same day. There is no date or release parameter (OpenAPI: `path`, `offset`, `length` only), so it gives no history. Section text is flattened ("(a) In generalAll money …"). Usable only as a second current-text cross-check |
| github.com/CourtGPT/us-code | A JSON mirror of OLRC, flattened to section `text`. Its history is 4 commits, with one data snapshot (release 119-100, 2026-07-13), so it has no earlier versions |
| GovInfo USCODE collection (api.govinfo.gov with the api.data.gov key) | 1,552 packages, annual editions from 1994. Title 49's 2023 edition has 1,761 granules, one per section (e.g. `USCODE-2023-title49-subtitleV-partC-chap243-sec24301`), with htm, pdf, mods and premis links but no USLM. The htm is OLRC's XHTML: `documentid`, `itempath`, `currentthrough` comments, `field-start:statute`, and `p.statutory-body`, `-1em`, `-2em` with the enumerators inline. Currency: 2023 edition `currentthrough:20240103`, 2024 edition `currentthrough:20250106` |
| GovInfo bulk data (github.com/usgpo/bulk-data; `www.govinfo.gov/bulkdata/{json,xml}/...` with an Accept header) | 15 collections: CFR, FR, BILLSTATUS, CBD, PPP, SCD, BILLS, GOVMAN, BILLSUM, PAI, ECFR, HMAN, PLAW (USLM beta, Congresses 113–119), STATUTE (USLM beta) and COMPS (USLM beta). **No USCODE**: `bulkdata/json/USCODE` returns 404. COMPS is one file per compiled Act (e.g. `COMPS-10282.xml`) plus `COMPS.zip`, current versions only. None of these gives a dated Code snapshot |
| Internet Archive | The Wayback CDX index lists 51 archived 118th-Congress release-point zips from OLRC (URLs kept in `records/heldout-downloads.txt`). From this environment, `web.archive.org` resets the connection and the availability API returns 429, so they could not be used |
| GPO USLM repo (github.com/usgpo/uslm) | `USLM.xsd` 1.0.18 declares namespace `http://xml.house.gov/schemas/uslm/1.0`, which is the one OLRC's release XML uses. The converter's output uses the same elements (`section`, `subsection` … `subitem`, `num`, `heading`, `chapeau`, `content`, `continuation`, `quotedContent`, `ref class="footnoteRef"`, `note type="footnote"`, `sourceCredit`) |

## M6b: GovInfo XHTML conventions (checked 2026-10-29 on 119-134 XHTML against the USLM release)

| Item | Finding |
| --- | --- |
| Chunking | One `<!-- documentid:… -->` chunk per section, with `itempath` giving the hierarchy. Fields are marked `field-start:head`, `statute`, `sourcecredit`, `*-note`, `footnote`, `repealedhead`, `omittedhead` |
| Indentation | The `statutory-body-Nem` class does not reliably give depth: "(b)(1)" chains sit flush, and an "(A)" can sit at the same class as its parent "(1)". The converter places units by enumerator sequence, and uses indentation only to break the "(i)" (subsection or clause) and "(I)" ties |
| Headings | Positive-law titles print subsection headings inline (`cap-smallcap`). Other titles use `h4.*-head` lines, often followed by the unit's first child on its own line |
| Footnotes | Markers are `&#160;<sup><a …>n</a></sup>`, where USLM has ` <ref class="footnoteRef">n</ref>`. The no-break space before the marker differs between the two forms; the false-clean detector strips trailing spaces before a removed marker |
| Repeal stubs | "[(c) Repealed. …]" with the bracket before the enumerator, matching USLM's `<num>[(c)</num>` |
| "§" spacing | XHTML prints "§12" where USLM prints "§ 12" |
| Measured | 57,660 of 58,696 sections (98.2%) convert with text and unit paths equal to the USLM index (`scripts/xhtml_check.py`) |
| Source errors in an edition | 42 U.S.C. 280i–4: the 2024 edition (and the 119-134 USLM) print "appropriated 28,100,000" without "$"; the enrolled law has "$". Labelled editorial |
| OLRC punctuation at a removed footnote | 10 U.S.C. 2218(c)(1)(D): 119-60 strikes "section 11 of the Merchant Ship Sales Act of 1946 (50 U.S.C. 4405)" and inserts "section 57100 of title 46". The comma after the parenthesis is not struck, but OLRC removed it together with the References-in-Text footnote. Labelled editorial |

## Landscape check (2026-10-29; details in records/landscape-2026-10.md)

| Item | Finding |
| --- | --- |
| Older OLRC release points | `download/releasepoints/us/pl/113/21/xml_usc01@113-21.zip` and `.../118/158/...` return 404; `.../119/73not60/...` returns the zip. uscode.house.gov runs "in a temporary format"; priorreleasepoints.html lists 119-73not60 onward only |
| dreamproit/uscode (Hugging Face, CC0) | 381 release points 113-21 → 119-102not101, verbatim USLM XML per section version; `versions` config 489,738 rows in 20 Parquet shards (2.98 GB); manifests with source URL and zip SHA-256 in github.com/aih/uscode-redesign `data/manifests/` |
| USLM schemas | Main branch: USLM.xsd 1.0 (namespace `http://xml.house.gov/schemas/uslm/1.0`) and USLM 2.0.0–2.1.0 (namespace `http://schemas.gpo.gov/xml/uslm`); proposed branch: 2.1.1 (committee and conference reports, `changesInExistingLaw`), 2.1.2 (CBO cost estimates) |
| Amendment tagging in published USLM | `amendingAction` types: enact, add, amend, substitute, redesignate, repeal, repealAndReserve, insert, delete, conform, noChange, unknown. Samples use `@type` only — no `@pos`/`@posText`/`@posCount`/`@portion`. A false positive is visible ("adding" in findings prose tagged in H1000_IH) |
| OLRC move to USLM 2.x for the Code | Cited in aih/uscode-redesign ADR-0002 (OLRC note `currency/uslmv2.html`, now 404 under the temporary site); sample titles 1, 16, 49 in USLM 2.0.12 are in that repository |

## M8a: Statute Compilations (checked 2026-11-02)

| Item | Finding |
| --- | --- |
| Path and count | `https://www.govinfo.gov/bulkdata/json/COMPS` (with `Accept: application/json`) lists 2,722 XML files (`COMPS-<fileId>.xml`) plus `COMPS.zip` (85 MB; 2,722 files, 634 MB unzipped) and a `resources` folder. The plan's "about 2,710" holds. |
| Format | USLM 2.x (namespace `http://schemas.gpo.gov/xml/uslm`, schema 2.0.10), root `statuteCompilation`. Sections carry identifiers such as `/us/sComp/95/617/s1/a` (Congress, law number, section, subunits). |
| Versions | Current versions only (last modified 2021–2026; 1,617 files unchanged since the October 2021 load). No dated history, so a past draft cannot be checked against the compilation as it then stood. |
| `currentThroughPublicLaw` | Stated in 2,654 of 2,722 (97.5%). Of the 68 without it: 15 say "[This law has not been amended]" (current through the Act itself); 4 state their currency only in the "As Amended Through ..." edition note (for example "P.L.115–141, Enacted March 23, 2018"); 49 state no currency anywhere. Those 49 are loaded with currency "unknown" and every output from them says so; none is guessed. |
| Acts in several files | 38 Acts are split across files (the Social Security Act, "Chapter 531 of the 74th Congress", in 16). Indexing by file and section identifier keeps them apart; an Act is matched to its files by `citableAs`. |
| Citation forms | `citableAs` is "Public Law N–M" (or "P.L. N–M") for most files, in the meta or only in the preface's citation note (ERISA, Pub. L. 93-406); "Chapter N of the Mth Congress" (147) or a Statutes at Large page for older Acts. 190 files cite nothing. An Act before public law numbers is matched by its approval date with the chapter it cites; a file of that date citing no chapter is matched only when its title or a short title is the Act's name as drafted (review of #20). A file with neither a citation nor that name is not matched, and the instruction is reported as having no compilation. |
| `currentThroughPublicLaw`, as loaded | Read from the file's meta in 2,624; inside the preface's "As Amended Through" note (the same tag, outside meta) in 30, and as plain text of that note in 4 (34 "edition note" in all); "[This law has not been amended]" in 15; none in 49 ("unknown"). |
| Repeated identifiers | 804 section identifiers occur in more than one file (for example the Social Security Act's file 88888888 beside per-title files). 742 of them carry identical text; 62 differ. A lookup that finds an identifier in several files compares their texts: identical, either is used and both files are named; different, both are reported with their currency, never one picked. Within single files, 1,585 identifiers repeat (malformed ones such as `/us/sComp//tIII/...`); reported as load issues. |
| Load | `ramseyer.data.comps.load_compilations`: 2,722 files, 82,519 sections, about 4½ minutes, into `var/comps/comps.sqlite` under label "comps". |

## M8: comparative print conventions and the committee-report answer key (checked 2026-11-02)

| Item | Finding |
| --- | --- |
| Committee report convention (House Rule XIII, clause 3(e)) | Confirmed on a current report: H. Rept. 119-46 (National Taxpayer Advocate Enhancement Act of 2025), section "Changes in Existing Law Made by the Bill, as Reported": "existing law proposed to be omitted is enclosed in black brackets, new matter is printed in italics, and existing law in which no change is proposed is shown in roman", with "*  *  *" for omitted unchanged text and the enclosing title, chapter and subchapter headings above each section. The plan's committee style stands. |
| Rules Committee comparative prints | Different convention: the Rules Committee's own comparative print (rules package, 118th Congress) shows omitted text stricken and new matter in underlined italics, close to the plan's "working redline". |
| Answer-key formats on GovInfo (CRPT) | Each report is HTML/text and PDF; `xml/` and `uslm/` paths redirect (no XML). The text keeps the black brackets, so struck text can be read from it, but loses the italics, so new matter can be read only from the PDF's italic fonts. Grading new matter needs a PDF reader: an optional dependency for the answer key only (M8-3), not for the print. |
| DOCX | python-docx is already a declared dependency. |

## M13: an answer key for amendment-to-bill comparison (checked 2026-12-24)

| Item | Finding |
| --- | --- |
| Senate amendments on GovInfo | The BILLS collection, version `eas` (engrossed amendment, Senate), lists 1,340 packages, from the 103rd Congress on. 1,141 of the bills also have an enrolled version (`enr`); 70 of those are from the 117th to 119th Congresses. URL pattern: `https://www.govinfo.gov/content/pkg/BILLS-<congress><type><number>eas/xml/BILLS-…eas.xml`. |
| Forms (40 sampled, 117th–119th) | 34 replace the whole bill ("strike all after the enacting clause", or "after the first word" for reconciliation bills); 2 are section-based ("In section 2 … strike … and insert"); 4 are other: numbered page-and-line amendments ("On page 8, line 14, strike …"), and a Senate amendment to a House amendment. |
| Which bills the House concurred in | "No `eah` published" is not enough: H.R. 2670 (118th, the FY2024 defense authorization) went to conference, which publishes no `eah`. congress.gov's action record (`api.congress.gov/v3/bill/<congress>/hr/<n>/actions`, the same api.data.gov key; it refuses requests with no User-Agent) shows the concurrence: "On motion that the House agree to the Senate amendment Agreed to" (action code 19500, "Resolving differences -- House actions"). Of 164 bills with `eas` and `enr` from the 115th to 119th Congresses, 28 have an `eah` and 17 more have no concurrence action (conference or further amendment). That leaves 119 bills, one of which (H.R. 9237, 119th) has no House-passed XML on GovInfo: the URL returns an HTML error page. |
| Enrollment corrections | A concurrent resolution can change the enrolled text after both chambers pass the bill. The action record says so ("Pursuant to the provisions of H. Con. Res. 149, enrollment corrections on H.R. 4174 have been made"; "Correct Enrollment" for H.R. 1551, 115th). The set records these actions per bill. |
| Conforming changes at enrollment (second round, checked 2026-12-25) | Seen in the enrolled texts, not in any rule text consulted: when an agreed Senate amendment strikes a provision, the enrolled bill drops its table-of-contents entries (H.R. 589, 115th: "Strike title IV.", and the enrolled contents no longer list title IV or sections 401 and 402) and renumbers what is left (H.R. 5334, 119th: the remaining "SEC. 2." is enrolled as "SEC. 1."). The amendment's text says neither. So the tool warns and never makes the change. The 113th and 114th Congresses (the second round's sealed set) are on GovInfo: 35 and 60 House bills with an `eas`, 11 and 12 with an `eah` (listing from 2013-01-01). |
| Third round (checked 2026-12-28) | **Sealed set available.** GovInfo lists, from 2007-01-01, 87, 87 and 52 House bills with an `eas` in the 110th, 111th and 112th Congresses, 14, 14 and 4 with an `eah`, and 324, 267 and 205 `enr`. For the first `eas` bill of each Congress, the `eas` XML, `eh` XML and `eh` PDF answer 200 (checked by status only, before the fixes, without reading them). **"In lieu of the matter proposed to be inserted"** (H.R. 4007 and H.R. 4194, 113th): the Senate-reported bill (`rs`) of each has the action "Strike out all after the enacting clause and insert the part printed in italic", and two bodies, every provision of one marked `changed="deleted"`, of the other `added`. So the matter proposed to be inserted was the whole text, and the Senate amendment replaces it: with that, both reproduce the enrolled text exactly. The second round's record called them amendments to a House amendment; that was wrong. **"Disagree"** (H.R. 5021, 113th): the action record has "On motion that the House disagree to the Senate amendment Agreed to" and "Senate receded from its amendment", so the House text was enrolled. The set builder matched "agree to the Senate amendment" inside "disagree"; it is fixed, and such bills are excluded. **Correction resolutions:** H. Con. Res. 45 (116th) and H. Con. Res. 108 (113th) give section-based instructions and "at the end, add"; H. Con. Res. 149 (115th) names pages and lines of the enrolled print; S. Con. Res. 53 (114th) corrects the title. All four are published on GovInfo as `enr` resolutions. |
| Fourth round (checked 2026-12-29) | **The 108th and 109th Congresses have no XML.** The GovInfo package summaries of H.R. 5441 (109th) `eas`, `eh` and `enr` and of H.R. 1 (108th) `enr` list text, PDF, MODS, PREMIS and zip links but no `xmlLink`; the content XML URL of all 84 (108th) and 73 (109th) House-bill `eas` packages returns no XML. H.R. 1195 (110th) `eas` has an `xmlLink`. The text form is preformatted plain text. **The mirror set is available.** GovInfo lists, per Congress from the 110th to the 119th, 23, 14, 12, 7, 25, 30, 22, 16, 10 and 12 Senate bills (`docClass=s`) with an `eah`, and one Senate joint resolution (112th); counted only, no case read. **How the record words the Senate's concurrence** (for the mirror set's builder), read on 109th-Congress Senate bills, which are in neither set: "Senate agreed to House amendment by Unanimous Consent" (S. 655, S. 214, S. 203, S. 707), "Senate agreed to House amendments" (S. 1235, S. 895), "Senate agreed to House amendment and title amendment" (S. 1713); excluded, "Senate concurred to House amendments with an amendment" (S. 3525, where the House then agreed to the Senate's amendments) and "Senate disagreed to House amendments, agreed to request for conference" (S. 250, a conference report). **H.R. 725 (111th) departs from what both chambers passed.** The Senate amendment, in its XML and in its printed PDF, adds at the end a "DIVISION B—TRIBAL LAW AND ORDER" whose sections are numbered 1 to 6 and on by title; the House agreed to it by a suspension vote with no further amendment; the record shows no correction resolution. The enrolled bill (Pub. L. 111-211) is instead in two titles, the House's text renumbered as title I (sections 101 to 103) and the Senate's as title II ("This title may be cited as"). Applying the amendment as passed cannot give the enrolled text; it stays counted as a difference. **A slip in the House's own text corrected at enrollment:** H.R. 3606 (112th) "Not later the 180 days" and H.R. 6523 (111th) "House of Representative", each in the House-passed XML, in no amendment and corrected in the enrolled XML. |
| Does `eh` + `eas` give `enr`? | For the 34 whole-bill replacements: the enrolled text is word for word the Senate's replacement in 24 cases, where the House agreed unchanged. The other 10 differ, where the bill went back to the Senate with further House changes. So the key holds where the House concurred, and those cases can be found without hand labels. |
| Page and line numbers | Not in the bill XML. The printed PDF of the House-passed bill has them: pdfplumber reads each line's number at its left margin, and page 8, line 14 of H.R. 8730 (eh) holds "20 percent", the words the Senate amendment strikes there. Words split across lines are hyphenated in print ("ar- rangements"), so matching the struck words to the line must join them. |

