# SPEC — Pre-seed AI screening set, Germany

As-of date: **2026-12-09**. Every date gate in this file is computed from that day and does not move unless this line is edited and the set is rebuilt.

Audience: a principal or partner reviewing a work sample for a Senior Investment Manager seat on Digital Tech & AI at High-Tech Gründerfonds. They should be able to audit a name, a gate, and a score without trusting the author.

This repository is a screening notebook with a deterministic pipeline. It is not a product, a fund CRM, or a sourcing platform.

## Question the set answers

Which AI software companies, with a German HQ, were founded in the last 18 months, have not announced an equity round, and still have fewer than 10 people — and of those, which are worth a first call from this team?

The target is formation, not announcement. A company that already has a press release for a round is out of the set, even if the round was small. A company that is quietly building, or that says it is raising but has not announced a close, stays in.

## What a reviewer can do

Read the committed set, the rejection log, and the memos on GitHub with no account, no API key, and no install.

Run the tests. They recompute every gate and every score from the committed inputs and fail if the published numbers differ.

Run the local browser to filter the same committed set in German or English. The browser does not fetch sources and does not call a model.

## Hard constraints

- Public sources only. No paid APIs. No Apify. No Crunchbase, Dealroom, or PitchBook, including their free tiers and cached pages.
- No model calls in the pipeline or the browser. Qualitative judgment is written into committed analyst files. Arithmetic is code.
- HQ in Germany only. Founded on or after **2025-06-09** and on or before **2026-12-09**. No announced equity round. Headcount evidenced and **at most 9**.
- German and English both work for queries, field labels, descriptions, and memos.
- The repository is public. Evidence is a short quotation plus a URL, not a scraped archive of someone else's site.

## Scope line for this team

In scope: software companies whose product is, or depends on, machine learning. B2B is the default fit. A consumer product can pass the gates and still score poorly on fit.

Out of scope, rejected as `out_of_sector` or `other_htgf_team`: life science, medical devices and regulated diagnostics, semiconductors and other hardware-primary businesses, energy assets, and funds. A robotics or industrial company stays in only when the investable claim is the software. The memo has to say so in one sentence.

## Definitions

**Venture.** One company or one pre-registration project. A founder's older personal GitHub account is not a venture.

**German HQ.** The registered seat (Satzungssitz) is in Germany, or, if there is no registration yet, the company site or Impressum states a German operating address and the founders present it as the HQ. A German founder building a company seated elsewhere fails `hq_not_germany`. A letterbox seat with the team and product elsewhere fails the same gate.

**Founded on.** The earliest dated public evidence that this venture exists:

- Handelsregister date of registration (Eintragung), or
- start date of an EXIST or equivalent public grant for this venture, or
- creation date of the venture's own GitHub organization, Hugging Face organization, or company site.

Whichever date is used is stored as `founded_on`, with `founded_on_basis` set to `register`, `grant`, or `artifact`. A personal account, a university course repo, or a pivot of an older company does not reset the date. An older company that "started doing AI" inside the window fails `founded_too_early`.

**Announced equity round.** A public page states that an equity financing has closed, or names an investor and an amount or instrument for a completed investment. This includes a seed round, a pre-seed round, and an announced convertible or SAFE that has closed.

These are not announced rounds: EXIST, other public grants, prize money, a research contract, accelerator admission with no equity, revenue, and a statement that the company is raising. "We are raising" is stored as `raising = true` and stays in the set. Rumors are ignored. Only a citable URL counts.

**Headcount.** People on the venture, founders included. Evidence, in this order: a named team on the company's own site; Impressum managing directors plus a team page that does not imply a larger staff; a count the company states in its own words. GitHub organization membership can corroborate. It cannot be the only evidence. LinkedIn ranges are not used. If a defensible count cannot be made, the venture fails `headcount_unknown`. If the evidenced count is 10 or more, it fails `headcount_over_limit`.

**Agency.** A services business with no software product fails `agency_no_product`. A product company that also does pilots does not.

## Gates

Evaluated in this order. The first failure is the rejection reason. Later failures are not recorded, so the log stays stable.

| Order | Reason | Rule |
| --- | --- | --- |
| 1 | `duplicate` | Same venture as a row already accepted or rejected in this run |
| 2 | `insufficient_public_evidence` | No citable page that says what the company does |
| 3 | `hq_not_germany` | HQ definition not met |
| 4 | `founded_unknown` | No admissible `founded_on` |
| 5 | `founded_too_early` | `founded_on` before 2025-06-09, or after the as-of date |
| 6 | `announced_round` | Announced equity round as defined above |
| 7 | `headcount_unknown` | No admissible headcount |
| 8 | `headcount_over_limit` | Headcount ≥ 10 |
| 9 | `subsidiary_or_institute` | Subsidiary, university institute, or other non-venture |
| 10 | `agency_no_product` | Services, no product |
| 11 | `out_of_sector` | Outside Digital Tech & AI software, including other HTGF teams' sectors |

A row that passes all eleven is in `data/screened.json`. Everything else that was considered is one line in `data/rejections.jsonl`.

## Sources

Positive sources are formation signals. Press is used to exclude announced rounds and to corroborate a fact, not to discover the set.

| Source | Use | Access |
| --- | --- | --- |
| GitHub REST search | Venture orgs and repos created inside the window; technical trail of named founders | Public API. A token is optional and only for a refresh. The committed set does not require one |
| Hugging Face Hub public API | Orgs and models that are the venture's own | Public read, no key |
| EXIST and other public grant lists | BMWE / PTJ and university pages naming a cohort | Public HTML or PDF, cited per row |
| University and venture-arm pages | TUM and UnternehmerTUM, KIT, RWTH, TU Berlin, HPI, TU Dresden, and the same kind of page when a row needs it | Public HTML, cited per row |
| Company site and Impressum | HQ, legal form, managing directors, product, team count | Public page, short quote, URL |
| Handelsregister notice | Registration date and court when a public notice or register search result can be cited | Cite the notice. No bulk register dump, no paid register API |
| Hacker News Algolia API, and public RSS from Deutsche Startups, t3n, EU-Startups, TechCrunch | Exclusion of announced rounds; occasional corroboration | Public, no key |

Not used, on purpose: Crunchbase, Dealroom, PitchBook, Apollo, LinkedIn, the X API, OpenRegister, North Data's API, Apify, and any other paid or login-gated database. Commercial-register aggregators that resell the register are out even if a page looks free.

Each screened row carries at least three `https` URLs. Each URL is fetched once while the set is built. The committed evidence stores the URL, the retrieval date, and a quotation short enough to be fair use. Raw response bodies are not committed. `data/raw/` is gitignored and is only a local cache for a refresh.

## Analyst inputs and score

The pipeline does not invent judgment. For each screened venture the author commits `data/analyst/{slug}.yml` with structured fields. `pipeline/score.py` is a pure function from those fields to points. The browser shows the points already stored in `data/screened.json`. A test recomputes them and fails on any mismatch.

Component scores are integers. The total is their sum, from 0 to 100.

### Team — 0 to 25

Public trail of the named founders. Titles the site gives them are not evidence.

| Points | What is true |
| --- | --- |
| 0–5 | No technical founder evidenced on a citable page |
| 6–12 | A technical founder is named, and the public trail in this problem is thin |
| 13–19 | A technical founder has shipped relevant work: a repo, a paper, or a product in the same problem |
| 20–25 | That trail is deep, and a second founder covers the gap the first one does not (commercial, domain, or second technical seat) |

### Wedge — 0 to 20

| Points | What is true |
| --- | --- |
| 0–5 | Horizontal "AI for X", no named workflow |
| 6–12 | A buyer and a workflow are named. Wrapper risk remains |
| 13–20 | The workflow is narrow, the status quo is a real cost, and software can become the place the work lives |

### Timing — 0 to 15

Why a company founded in this window has an opening: a capability that crossed a threshold, a regulatory clock (EU AI Act, sector rules), or a cost or labor shift in the buyer's operations. "AI is a large market" scores in the bottom band. The memo names the clock in one sentence.

| Points | What is true |
| --- | --- |
| 0–4 | No specific clock |
| 5–9 | A plausible clock, loosely tied to this buyer |
| 10–15 | A clock that is dated and that this product is built for |

### Distribution — 0 to 15

A way to the first ten customers that does not assume paid acquisition.

| Points | What is true |
| --- | --- |
| 0–3 | No path on the page |
| 4–8 | A credible path: founder access to the buyer, a community, or a public program |
| 9–15 | Evidence of pull: a named design partner, a stated waitlist count, meaningful open-source use, or a paid pilot |

EXIST and similar grants count as a path, not as revenue, and they are not an equity round.

### Defensibility — 0 to 15

Data the company can accumulate, a workflow that is costly to rip out, an evaluation harness, or a regulatory position. A thin wrapper over a general model API is capped at 5, whatever the other facts are.

| Points | What is true |
| --- | --- |
| 0–5 | Wrapper, or no mechanism named |
| 6–10 | One mechanism, early |
| 11–15 | A mechanism a buyer would feel if they tried to leave |

### Fit — 0 to 10

Fit to a first Digital Tech & AI check: B2B, software margins, German HQ, a round that can still be a first institutional check rather than a late seed story.

| Points | What is true |
| --- | --- |
| 0–3 | Consumer, or a project, or a business this team does not finance |
| 4–7 | Plausible B2B software, evidence still thin |
| 8–10 | Clear B2B software entry, pre-seed scale, this team's sector |

Fit does not override a failed gate. It only ranks rows that already passed.

### What the memo contains

One file, `data/memos/{slug}.md`, with both languages in the same file. Sections, in this order, each in English and then German:

1. What they do, in two sentences, with no adjectives that are not on the source page.
2. Why it is in the window.
3. Score table: component, points, one-line reason, evidence URL.
4. Open questions for a first call. At most five.
5. Kill criteria: what fact, if true, would end the look.
6. What would have to be true to spend real time.

No market-size slides, no TAM arithmetic, no "excited to". Unknowns stay unknown.

## Record shape

`data/screened.json` is a JSON array sorted by `score` descending, then `slug` ascending. Field names stay English. Prose fields exist in both languages.

```json
{
  "slug": "example-gmbh",
  "name": "Example GmbH",
  "aliases": ["Example"],
  "legal_form": "GmbH",
  "legal_status": "registered",
  "hq_city": "Leipzig",
  "bundesland": "SN",
  "hq_country": "DE",
  "founded_on": "2025-11-02",
  "founded_on_basis": "register",
  "register": "Amtsgericht Leipzig, HRB …",
  "headcount": 3,
  "headcount_evidence_url": "https://example.com/team",
  "raising": false,
  "announced_equity_round": false,
  "sectors": ["vertical-software"],
  "one_liner_en": "…",
  "one_liner_de": "…",
  "score": 0,
  "score_components": {
    "team": 0,
    "wedge": 0,
    "timing": 0,
    "distribution": 0,
    "defensibility": 0,
    "fit": 0
  },
  "evidence": [
    {"url": "https://example.com", "retrieved_on": "2026-12-09", "quote": "…"}
  ],
  "memo": "memos/example-gmbh.md"
}
```

The object above is a shape, not a company in the set. `legal_status` is `registered` or `pre_registration`. `bundesland` is the two-letter code used by the Federal Statistical Office (BB, BE, BW, BY, HB, HE, HH, MV, NI, NW, RP, SH, SL, SN, ST, TH). `sectors` is a non-empty subset of: `applied-llm`, `vertical-software`, `infrastructure-ml`, `computer-vision`, `speech`, `robotics-software`, `developer-tools`, `security`, `industrial-ai`, `climate-software`, `fintech-ai`, `legal-ai`, `health-software`.

`data/rejections.jsonl` has one JSON object per line: `slug`, `name`, `reason`, `detail`, `evidence_url`. `reason` is one of the gate names.

## Languages

The browser has two locales, `en` and `de`. Locale switches labels, the method page, empty states, and which prose field is shown. It does not machine-translate.

Search tokenizes on whitespace and matches, case-insensitively, against name, aliases, city, sector labels in both languages, both one-liners, and both memo bodies. `data/synonyms.json` adds a closed set of equivalents so that `Fertigung` matches a record tagged manufacturing, and `Gründung` matches founding fields. Synonyms are exact lookups, not stemming and not a model.

Sector labels:

| Key | English | German |
| --- | --- | --- |
| applied-llm | Applied LLM | Angewandte Sprachmodelle |
| vertical-software | Vertical software | Branchensoftware |
| infrastructure-ml | ML infrastructure | ML-Infrastruktur |
| computer-vision | Computer vision | Bildverstehen |
| speech | Speech | Sprache |
| robotics-software | Robotics software | Robotik-Software |
| developer-tools | Developer tools | Entwicklerwerkzeuge |
| security | Security | Sicherheit |
| industrial-ai | Industrial AI | Industrielle KI |
| climate-software | Climate software | Klima-Software |
| fintech-ai | Fintech AI | Finanz-KI |
| legal-ai | Legal AI | Legal-KI |
| health-software | Health software | Gesundheitssoftware |

## Delivered set

The first committed set contains:

- **10** screened ventures, all passing every gate, in at least **4** Bundesländer, with at least **2** in `pre_registration` and at least **2** outside Berlin.
- **30** rejections, covering at least **8** distinct reasons, including each of `announced_round`, `founded_too_early`, `hq_not_germany`, and `headcount_over_limit`.
- A memo and an analyst file for every screened venture, and at least three evidence URLs on each.
- Scores that the test suite recomputes from the analyst files.

Names are real ventures and real URLs. Nothing in `data/` is a placeholder company. If a fact cannot be cited, the field is omitted and, where a gate needs it, the venture is rejected instead of guessed.

Diversity of sector is a selection rule for the sample, not a claim about the German market. The method page says that in one sentence so a reviewer does not read the ten as a ranking of the country.

## Browser

A local, read-only Next.js app. Dense and tabular. No account, no database, no marketing page, no illustrations of founders.

- **Screen** (`/`): the ten rows. Columns: score, name, city, legal status, founded, headcount, sectors, one-liner in the active language. Sort by score, founded date, or name. Filter by Bundesland, sector, legal status, and a minimum score. One text query.
- **Memo** (`/company/[slug]`): both languages' section titles follow the memo order. Score arithmetic is visible: six numbers and the total. Each evidence quote is next to its URL. Open questions and kill criteria are on the page.
- **Rejections** (`/rejections`): the log, filterable by reason. This page is how a reviewer checks that the gates bite.
- **Method** (`/method`): as-of date, the gate table, the score bands, the source list, and the list of sources not used.

Empty, loading, and error states say what failed (no matching row, data file missing). They do not ask the user to sign up or try a demo company.

The app reads only the committed JSON, JSONL, memos, and synonym file. It has no write API. A state-changing request is out of scope; if one is ever added, it must refuse a browser `Sec-Fetch-Site` value other than `same-origin` or `none`.

## Pipeline

Python 3.12. Dependencies pinned in `pipeline/pyproject.toml`. Entry point `python -m pipeline.build` reads `data/analyst/*.yml`, applies gates, scores, and writes `data/screened.json` and `data/rejections.jsonl`. It exits non-zero if a screened row is missing a memo, a required evidence URL, or a bilingual one-liner.

Refresh commands for GitHub, Hugging Face, and the press RSS live in `pipeline/sources/`. They are not required to review the set. They write under `data/raw/`, which is not committed. The README tells a reviewer to run tests and the browser, and treats a refresh as optional.

Tests:

- Every gate, including the boundary dates 2025-06-09 and 2025-06-08, and headcount 9 and 10.
- Score bands, the wrapper cap of 5 on defensibility, and the sum.
- Committed `screened.json` equals a fresh `build` with no network.
- Synonym lookup both directions, German query to English tag and the reverse.
- Rejection reasons are in the allowed set, and the screened slugs and rejected slugs do not overlap.

## Files to add

Nothing below exists yet, except this `SPEC.md` and the current `README.md`. `README.md` will be replaced. No other existing file changes.

```
README.md                         reviewer path: tests, browser, how to read a row
LICENSE                           MIT
.gitignore                        Python, Node, data/raw, env files
data/README.md                    how to audit one row
data/screened.json
data/rejections.jsonl
data/synonyms.json
data/sources.json                 source catalog and retrieval notes
data/analyst/{slug}.yml           ten files
data/memos/{slug}.md              ten files
pipeline/pyproject.toml
pipeline/pipeline/__init__.py
pipeline/pipeline/__main__.py
pipeline/pipeline/schema.py
pipeline/pipeline/gates.py
pipeline/pipeline/score.py
pipeline/pipeline/synonyms.py
pipeline/pipeline/build.py
pipeline/pipeline/sources/github.py
pipeline/pipeline/sources/huggingface.py
pipeline/pipeline/sources/press.py
pipeline/tests/test_gates.py
pipeline/tests/test_score.py
pipeline/tests/test_synonyms.py
pipeline/tests/test_build.py
web/package.json
web/tsconfig.json
web/next.config.ts
web/next-env.d.ts
web/postcss.config.mjs
web/components.json
web/app/globals.css
web/app/layout.tsx
web/app/page.tsx
web/app/company/[slug]/page.tsx
web/app/rejections/page.tsx
web/app/method/page.tsx
web/lib/types.ts
web/lib/data.ts
web/lib/i18n.ts
web/lib/query.ts
web/components/screen-table.tsx
web/components/filters.tsx
web/components/locale-switch.tsx
web/components/score-table.tsx
web/components/memo-view.tsx
```

shadcn primitives (button, input, select, table, badge, separator) are added under `web/components/ui/` by the CLI when the app is scaffolded. Those filenames follow the CLI and are not pinned here.

## Out of scope

Outreach, a watchlist, user accounts, saved views, a database, email alerts, maps, charts of "the German AI ecosystem", and any write-up that ranks funds or other investors. Comparison with HTGF's existing portfolio is not in this set.

## Acceptance

A reviewer who clones the public repo can:

1. Read why a row is in or out without running code.
2. Run the pipeline tests with no network and no key, and see the committed scores match the rubric.
3. Open the browser, switch to German, search a German synonym, and land on the same venture an English query finds.
4. Open one memo and see points, evidence URLs, open questions, and kill criteria.
5. Confirm from the method page that Crunchbase, Dealroom, PitchBook, Apify, and any runtime model call are not part of the tool.
