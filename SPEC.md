# SPEC — Pre-seed AI screening set, Germany

As-of date: **2026-12-09**. Gates compare `founded_on` with this pin, not with the wall clock. A rebuild recomputes every gate and every score from the committed inputs. The committed set is that run, and only that run. Moving the pin is a new set.

Audience: a principal or partner reviewing a work sample for a Senior Investment Manager seat on Digital Tech & AI at High-Tech Gründerfonds. They should be able to audit a name, a gate, and a score without trusting the author.

This repository is a screening notebook. It is not a product, a fund CRM, or a sourcing platform.

## Question the set answers

Which AI software companies, with a German HQ, were founded in the last 24 months, have not announced an equity round, and still have fewer than 10 people — and of those, which are worth a first call from this team?

The target is formation, not announcement. A company that already has a press release for a round is out of the set, even if the round was small. A company that is quietly building, or that says it is raising but has not announced a close, stays in.

## What a reviewer can do

Read the committed set, the rejection log, the memos, and `eval.md` on GitHub with no account, no API key, and no install.

Run the tests with no key and no network. They recompute every gate and every score from the committed analyst YAML and fail if the published numbers differ.

Run the local browser. It is German only, reads the committed files, does not fetch sources, and does not call a model.

Drafting a YAML does call a model. That step is the author's, before commit. Reviewers do not run it.

## Hard constraints

- Public sources only. No paid APIs. No Apify. No Crunchbase, Dealroom, or PitchBook, including their free tiers and cached pages.
- `score.py` drafts `data/analyst/{slug}.yml` from the row's evidence. The author corrects that file. Tests and the browser recompute and display the committed YAML only. The draft key stays in the author's environment and is not committed.
- HQ in Germany only. Founded on or after **2024-12-09** and on or before **2026-12-09**. No announced equity round. Headcount evidenced and **at most 9**.
- The memo is German. One English one-liner sits at the top. The browser chrome is German.
- The repository is public. Evidence is a short quotation plus a URL, not a scraped archive of someone else's site.

## Scope line for this team

In scope: software companies whose product is, or depends on, machine learning. B2B is the default fit. A consumer product can pass the gates and still score poorly on fit.

Out of scope, reason `out_of_sector`, with the explanation in `detail`: life science, medical devices and regulated diagnostics, semiconductors and other hardware-primary businesses, energy assets, and funds. There is no reason code `other_htgf_team`. A robotics or industrial company stays in only when the investable claim is the software. The memo says so in one sentence.

## Definitions

**Venture.** One company or one pre-registration project. A founder's older personal GitHub account is not a venture.

**German HQ.** The registered seat (Satzungssitz) is in Germany, or, if there is no registration yet, the company site or Impressum states a German operating address and the founders present it as the HQ. A missing `hq_country` fails `hq_unknown`. A country string other than `DE` fails `hq_not_germany`. A letterbox seat with the team and product elsewhere fails the same gate.

**City.** `city_registered` is the city of that seat. Marketing copy ("born in Berlin", a sales office) is not the city. `city_verified` is true only when `city_source` shows the seat. An unverified city cannot ship a memo unless **Offene Fragen** contains a line that the seat is unverified. The build fails otherwise.

**Founded on.** The earliest dated public evidence that this venture exists:

- Handelsregister date of registration (Eintragung), or
- start date of an EXIST or equivalent public grant for this venture, or
- creation date of the venture's own GitHub organization, Hugging Face organization, or company site.

`founded_on_basis` is `register`, `grant`, or `artifact`. `founded_source` is the URL. A register date is a proxy for founding, not the day the idea started. `eval.md` says so. A personal account, a university course repo, or a pivot of an older company does not reset the date. An older company that started doing AI inside the window fails `founded_too_early`.

**Announced equity round.** A public page states that an equity financing has closed, or names an investor and an amount or instrument for a completed investment. This includes a seed round, a pre-seed round, and an announced convertible or SAFE that has closed.

These are not announced rounds: EXIST, other public grants, prize money, a research contract, accelerator admission with no equity, revenue, and a statement that the company is raising. "We are raising" is stored as `raising = true` and stays in the set. Rumors are ignored. Only a citable URL counts.

**Headcount.** People on the venture, founders included. Evidence, in this order: a named team on the company's own site; Impressum managing directors plus a team page that does not imply a larger staff; a count the company states in its own words. GitHub organization membership can corroborate. It cannot be the only evidence. LinkedIn ranges are not used. If a defensible count cannot be made, the venture fails `headcount_unknown`. If the evidenced count is 10 or more, it fails `headcount_over_limit`.

## Gates

Before any gate runs, a row is keyed twice: normalised name plus `city_registered`, and registrable domain. Normalised name is lower case, with the legal form and punctuation stripped. A row whose name-city key or whose domain matches an earlier row is `duplicate` and does not reach the later gates. The first failure after that is the rejection reason. Later failures are not recorded. `detail` is free text. `pipeline/pipeline/schema.py` checks the fields those keys and gates read: Bundesland codes, the sector enum, A–E letters, and decimals on the closed range 0 to 1.

| Order | Reason | Rule |
| --- | --- | --- |
| 1 | `duplicate` | Same venture as a row already accepted or rejected in this run |
| 2 | `insufficient_public_evidence` | No citable page that says what the company does |
| 3 | `hq_not_germany` | `hq_country` is a string other than `DE` |
| 4 | `hq_unknown` | `hq_country` is missing |
| 5 | `founded_unknown` | No admissible `founded_on` |
| 6 | `founded_too_early` | `founded_on` before 2024-12-09, or after the as-of date |
| 7 | `announced_round` | Announced equity round as defined above |
| 8 | `headcount_unknown` | No admissible headcount |
| 9 | `headcount_over_limit` | Headcount ≥ 10 |
| 10 | `out_of_sector` | Outside Digital Tech & AI software. `other_htgf_team` is not a code |

A row that passes all ten is in `data/screened.json`. Everything else that was considered is one line in `data/rejections.jsonl`: `slug`, `name`, `reason`, `detail`, `evidence_url`.

## Sources

Positive sources are formation signals. Press excludes announced rounds and corroborates a fact. It is not how the set is discovered.

GitHub and Hugging Face stay in the funnel. They are not the funnel. Both bias the set toward founders who publish code or models. `eval.md` and the README say so.

Tier 1, collected beside GitHub and Hugging Face, from public pages only:

| Source | Role |
| --- | --- |
| Startupdetector | Newly visible German startups. Public pages only, no paid API |
| SPRIND | Challenges and teams funded or staged by SPRIND |
| EXIST | Gründerstipendium and related public cohort lists |
| University spin-off and AI-cluster pages | TUM and UnternehmerTUM, KIT, RWTH, TU Berlin, HPI, TU Dresden, and the cluster page a row actually cites |
| Accelerators | APX, Entrepreneur First, Antler, Techstars Berlin, SpinLab, Merantix |
| de:hub | Hub cohort and member pages that name a venture |
| HTGF portfolio alumni | Founders now on a new venture. The portfolio page is a lead, not a pass |
| `linkedin_google` | `site:` dorks against public Google results. German and English query strings live in the docstring of `pipeline/pipeline/collect/linkedin_google.py`. LinkedIn coverage is non-reproducible and skewed to people who post. That limit is stated in `eval.md` |

Also used:

| Source | Role | Access |
| --- | --- | --- |
| GitHub REST search | Venture orgs and repos inside the window; technical trail of named founders | Public API. A token is optional and only for a refresh |
| Hugging Face Hub | Orgs and models that are the venture's own | Public read, no key |
| Company site and Impressum | Seat, legal form, managing directors, product, team count, logo, team photo | Public page, short quote, URL |
| Handelsregister notice | Registration date and court when a public notice can be cited | Cite the notice. No bulk dump, no paid register API |
| Hacker News Algolia, and public RSS from Deutsche Startups, t3n, EU-Startups, TechCrunch | Exclusion of announced rounds | Public, no key |

Not used, on purpose: Crunchbase, Dealroom, PitchBook, Apollo, the LinkedIn API, the X API, OpenRegister, North Data's API, Apify, and any other paid or login-gated database.

The source catalog, with the retrieval note for this run, lives in the README. There is no `data/sources.json`.

Each screened row carries at least three `https` URLs. The committed evidence stores the URL, the retrieval date, and a short quotation. Raw response bodies are not committed. `data/raw/` is gitignored.

## Logos and photos

`pipeline/pipeline/photos.py` fills `logo_path` and `photo_path` under `data/assets/{slug}/`. It fails soft: a missing image does not fail the build.

Logo order: `og:image`, then `apple-touch-icon`, then `favicon`, then initials rendered as the logo. `logo_source` is one of `og:image`, `apple-touch-icon`, `favicon`, `initials`.

Photos come from the team page. `photo_source` is the page URL, or empty when none was found. At most two people are shown. `python -m pipeline.photos --review` writes `data/photo_review.md` (slug, path, source, `photo_checked`). `photo_checked` stays false until the author has looked at the file.

## Analyst file, draft, score

`score.py` drafts `data/analyst/{slug}.yml` from the row's evidence; the author corrects it; the committed YAML is what the tests recompute. The draft writes `reviewed: false`. Only the author sets `reviewed: true`. The build fails on any analyst file that is missing `reviewed: true`.

The draft command calls a model and needs a local key and network. `python -m pipeline.build` does not call a model. The browser does not call a model. The score bands are the tables in `score.py`. There is no `rubric.yaml`.

The YAML holds levels, not points. Each scored component is one object: `level`, `justification`, `evidence_url`. `defensibility_score` also has `wrapper`. `score.py` maps each level to one integer, applies the wrapper cap, and sums. `schema.py` rejects a file that does not match this shape.

```yaml
slug: example-gmbh
drafted_by: model
drafted_on: 2026-12-09
reviewed: false
reviewed_on:
team:
  level: named
  justification: …
  evidence_url: https://example.com/team
wedge:
  level: named_workflow
  justification: …
  evidence_url: https://example.com
timing_score:
  level: loose
  justification: …
  evidence_url: https://example.com
distribution:
  level: path
  justification: …
  evidence_url: https://example.com
defensibility_score:
  level: early
  justification: …
  evidence_url: https://example.com
  wrapper: true
fit:
  level: plausible
  justification: …
  evidence_url: https://example.com
htgf_fit:
  grade: C
  anchor: …
  justification: …
timing:
  grade: C
  anchor: …
  justification: …
defensibility:
  grade: C
  anchor: …
  justification: …
risk:
  grade: C
  anchor: …
  justification: …
pos_asset_light: 0.5
pos_moat: 0.5
fazit: beobachten
fazit_reason: …
next_step: …
```

`drafted_by` on the draft commit names the model. The author does not change it when reviewing. `reviewed_on` is the date the author sets `reviewed: true`. The block above is the shape, not a company in the set.

| Component | Max | Levels → points |
| --- | --- | --- |
| `team` | 25 | `none` 5, `named` 12, `shipped` 19, `deep_pair` 25 |
| `wedge` | 20 | `horizontal` 5, `named_workflow` 12, `system_of_work` 20 |
| `timing_score` | 15 | `none` 4, `loose` 9, `dated` 15 |
| `distribution` | 15 | `none` 3, `path` 8, `pull` 15 |
| `defensibility_score` | 15 | `none` 5, `early` 10, `costly_to_leave` 15 |
| `fit` | 10 | `poor` 3, `plausible` 7, `clear` 10 |

`wrapper: true` caps the defensibility points at 5 after the level mapping. The total is the six integers, from 0 to 100.

Levels, in words:

- **Team.** `none`: no technical founder on a citable page. `named`: named, thin trail. `shipped`: relevant repo, paper, or product. `deep_pair`: that trail is deep and a second founder covers the gap.
- **Wedge.** `horizontal`: "AI for X" with no workflow. `named_workflow`: a buyer and a workflow, wrapper risk remains. `system_of_work`: narrow workflow, real cost, software can become the place the work lives.
- **Timing score.** `none`: no specific clock. `loose`: a plausible clock, loosely tied to this buyer. `dated`: a clock with a date that this product is built for. "AI is a large market" is `none`.
- **Distribution.** `none`: no path. `path`: founder access, a community, or a public program. `pull`: a named design partner, a stated waitlist count, meaningful open-source use, or a paid pilot. EXIST is a path, not revenue, and not an equity round.
- **Defensibility score.** `none`: no mechanism, or a thin wrapper. `early`: one mechanism, early. `costly_to_leave`: a buyer would feel it if they tried to leave.
- **Fit.** `poor`: consumer, a project, or a business this team does not finance. `plausible`: B2B software, thin evidence. `clear`: B2B software, pre-seed scale, this team's sector. Fit does not override a failed gate.

Grades are separate from those integers. They are what the memo's four boxes show. The model may draft them. The author corrects them. Tests check that each letter is A–E. They do not derive the letter from the points.

`risk` does not feed the score. On that grade, A is low risk and E is high.

`htgf_fit`, `timing`, `defensibility`, and `risk` are each `{grade, anchor, justification}`. `grade` is A–E. `anchor` is one word. The justification is part of the box's 12-word budget.

`pos_asset_light` and `pos_moat` are decimals from 0 to 1. They place the quadrant. `fazit` is `call`, `kein_call`, or `beobachten`.

## Memo

`data/memos/{slug}.md` is German, at most two pages, at most **850 words**. The build fails above 850, and fails if a section exceeds its budget. The English one-liner and the URL list at the end do not count toward the 850 or the section budgets. `samples/{slug}.md` is a hand copy of the same memo. The build fails if the two differ.

Every factual claim ends with a marker `[n]` that resolves to the URL list. A fact that is not known is the exact string `unbekannt`, not a guess.

| Order | Section | Budget |
| --- | --- | --- |
| 1 | Masthead: logo at 48px, name, `city_registered`, founding year | 25 words |
| 2 | Four boxes: HTGF Fit, Timing, Defensibility, Risiko. Each is a letter A–E, an anchor word, and a justification. Risiko: A = low, and it is not in the score | 12 words each |
| 3 | Positionierung: the quadrant from `pos_asset_light` (x) and `pos_moat` (y), plus one line | 30 |
| 4 | These | 70 |
| 5 | Markt und Größe. Bottom-up only. Assumptions inline. Arithmetic shown | 100 |
| 6 | Wettbewerb. At most four rows and these four columns: Name, Fokus, Finanzierung, Abgrenzung | table, inside the 850 |
| 7 | Team. At most two people. Photo, plus a 12-word caption with role and one verifiable credential | 80 |
| 8 | Warum jetzt | 50 |
| 9 | Risiken | 70 |
| 10 | Offene Fragen, bullets. If `city_verified` is false, one bullet says the seat is unverified | 40 |
| 11 | Was den Deal killt. One falsifiable condition | 40 |
| 12 | AI-Act. A `:::` callout that holds the flag and nothing else, then the reasoning | 50 |
| 13 | Mögliche Co-Investoren. Named from `context/coinvestors.yaml` only | 25 |
| 14 | Fazit. A `:::` callout that holds `call`, `kein_call`, or `beobachten` and nothing else, then one sentence and one next step | 40 |

The English one-liner is the first line of the file, before the masthead.

## Record shape

`data/screened.json` is a JSON array sorted by `score` descending, then `slug` ascending. Collected candidate rows live in `data/candidates.jsonl`, committed, one JSON object per line, the same shape as Record without the analyst fields. Candidates are what was considered; `data/rejections.jsonl` is what failed a gate.

```json
{
  "slug": "example-gmbh",
  "name": "Example GmbH",
  "aliases": ["Example"],
  "legal_form": "GmbH",
  "legal_status": "registered",
  "city_registered": "Leipzig",
  "city_verified": true,
  "city_source": "https://example.com/impressum",
  "bundesland": "SN",
  "hq_country": "DE",
  "founded_on": "2025-11-02",
  "founded_on_basis": "register",
  "founded_source": "https://example.com/register",
  "register": "Amtsgericht Leipzig, HRB …",
  "headcount": 3,
  "headcount_evidence_url": "https://example.com/team",
  "raising": false,
  "announced_equity_round": false,
  "sectors": ["vertical-software"],
  "one_liner_en": "…",
  "logo_path": "assets/example-gmbh/logo.png",
  "logo_source": "og:image",
  "photo_path": "assets/example-gmbh/photo.jpg",
  "photo_source": "https://example.com/team",
  "photo_checked": false,
  "score": 0,
  "score_components": {
    "team": 0,
    "wedge": 0,
    "timing_score": 0,
    "distribution": 0,
    "defensibility_score": 0,
    "fit": 0
  },
  "htgf_fit": {"grade": "C", "anchor": "…", "justification": "…"},
  "timing": {"grade": "C", "anchor": "…", "justification": "…"},
  "defensibility": {"grade": "C", "anchor": "…", "justification": "…"},
  "risk": {"grade": "C", "anchor": "…", "justification": "…"},
  "pos_asset_light": 0.5,
  "pos_moat": 0.5,
  "fazit": "beobachten",
  "evidence": [
    {"url": "https://example.com", "retrieved_on": "2026-12-09", "quote": "…"}
  ],
  "memo": "memos/example-gmbh.md"
}
```

The object above is a shape, not a company in the set. `legal_status` is `registered` or `pre_registration`. `bundesland` is the Federal Statistical Office code (BB, BE, BW, BY, HB, HE, HH, MV, NI, NW, RP, SH, SL, SN, ST, TH). `sectors` is a non-empty subset of: `applied-llm`, `vertical-software`, `infrastructure-ml`, `computer-vision`, `speech`, `robotics-software`, `developer-tools`, `security`, `industrial-ai`, `climate-software`, `fintech-ai`, `legal-ai`, `health-software`.

`score_components` uses the same keys as the bands table: `team`, `wedge`, `timing_score`, `distribution`, `defensibility_score`, `fit`. Those values are the integers. `timing` and `defensibility` on the record are the grade objects.

German labels for the sector keys, used by the browser: Angewandte Sprachmodelle, Branchensoftware, ML-Infrastruktur, Bildverstehen, Sprache, Robotik-Software, Entwicklerwerkzeuge, Sicherheit, Industrielle KI, Klima-Software, Finanz-KI, Legal-KI, Gesundheitssoftware. The query is a case-insensitive substring over name, aliases, `city_registered`, the sector key, that German label, the English one-liner, and the memo. There is no synonym file.

## Co-investors

`context/coinvestors.yaml` lists 15 German pre-seed funds. Each entry has `name`, `stage`, `sector`, `ai_relevant`, and `route`. The file is context for the memo section. It is not a score input and not a directory of who to email.

## Delivered set

- **7** screened ventures, all passing every gate, in at least **4** Bundesländer, with at least **2** in `pre_registration` and at least **2** outside Berlin.
- **15** rejections, including at least one each of `announced_round`, `founded_too_early`, `hq_not_germany`, `headcount_over_limit`, and `out_of_sector`.
- A memo, a sample copy, and an analyst file for every screened venture, and at least three evidence URLs on each.
- Scores that the test suite recomputes from the analyst files.

`data/memos/` holds every scored record. `samples/` holds exactly those seven memos, hand-copied, plus `samples/SELECTION.md`. SELECTION.md states the sector spread and names the one or two deliberately weak entries. They still pass the gates.

Names are real ventures and real URLs. Nothing in `data/` is a placeholder company. If a fact cannot be cited, the memo says `unbekannt` and, where a gate needs the fact, the venture is rejected.

The seven are a sample with a stated sector spread, not a ranking of German AI. The method page says that in one sentence.

## eval.md

At the repo root. It records, for this run:

- False positives, with real record ids.
- Sector bias.
- Cases the rubric misjudges.
- What breaks above 1,000 rows.
- The grade distribution across the run. At n=7 this is anecdotal, not a distribution worth reading. The file says that in one sentence.
- The register date is a proxy for founding.
- LinkedIn coverage is non-reproducible and skewed to people who post.

## Browser

A local, read-only Next.js app. German chrome. Plain Tailwind. Dense and tabular. No account, no database, no marketing page.

- **Screen** (`/`): the seven rows. Columns: score, name, city, legal status, founded, headcount, sectors, English one-liner. Sort by score, founded date, or name. Filter by Bundesland, sector, legal status, and a minimum score. One text query.
- **Memo** (`/company/[slug]`): the German memo in the section order above. The six score integers and the total are visible. Evidence quotes sit next to their URLs. The logo is 48px. Team photos use `photo_path` when it exists.
- **Rejections** (`/rejections`): the log, filterable by reason.
- **Method** (`/method`): as-of date, the sentence that this committed set is the 2026-12-09 rebuild only, the gate table, the score bands, the source list, and the sources not used.

Empty and error states say what failed: no matching row, or a data file missing.

The app reads only the committed JSON, JSONL, memos, and co-investor file. It has no write API. The README carries the one sentence on refusing a cross-site state-changing request. This spec does not.

The screen is usable at 390px. That is the width a reviewer gets opening the link from LinkedIn. The method page, the memo, and the rejection log wrap at that width. Nothing requires a horizontal scroll to read a name, a score, or a gate.

## Deploy

Vercel. Framework preset Next.js. Build command `npm run build`, run from `web/`. `data/assets/` is committed. It is not listed in `.gitignore`. The deployment reads the same JSON and memos as a local run. No environment variable is required to render the set.

## Pipeline

Python 3.12. Dependencies pinned in `pipeline/pyproject.toml`.

`score.py` drafts `data/analyst/{slug}.yml` from the row's evidence; the author corrects it; tests recompute from the committed YAML.

Each slug is two commits, in this order, and nothing else rewrites them: `analyst: <slug> draft`, then `analyst: <slug> reviewed`. The first is the model draft with `reviewed: false`. The second is the author's correction with `reviewed: true`. The diff between them is the audit trail. Those commits are not squashed, not rebased, and not amended.

`python -m pipeline.build` reads the corrected YAML, rejects a file `schema.py` does not accept, dedupes on normalised name plus city and on domain, applies gates, scores, checks memo budgets, markers, the unverified-city line, and the sample copies, and writes `data/screened.json` and `data/rejections.jsonl`. It exits non-zero if a screened row is missing a memo, three evidence URLs, or the English one-liner, or if any analyst file lacks `reviewed: true`. It does not call a model and does not use the network.

Refresh commands live in `pipeline/pipeline/collect/`. One module per source: `startupdetector.py`, `sprind.py`, `exist.py`, `university.py`, `accelerator.py`, `dehub.py`, `alumni.py`, `linkedin_google.py`, re-exported from `collect/__init__.py`. They write under `data/raw/`, which is not committed. `data/assets/` is committed. A reviewer does not need a refresh.

Tests, with no network:

- Every gate, including the boundary dates 2024-12-09 and 2024-12-08, and headcount 9 and 10.
- The wrapper cap of 5 on defensibility, and the score sum.
- Committed `screened.json` equals a fresh build.
- Every rejection reason is in the allowed set. Screened slugs and rejected slugs do not overlap.

## Files

Tool and documents, 40 files. The collector package is what pushed the tree past 28. The seven ventures add 21 more: seven analyst files, seven memos, seven sample copies. Image files under `data/assets/{slug}/` are committed when `photos.py` finds one, and are not part of either count. `data/assets/` is not gitignored. `SPEC.md` is already here. `README.md` is replaced.

```
README.md
LICENSE
.gitignore
eval.md
context/coinvestors.yaml
data/candidates.jsonl
data/screened.json
data/rejections.jsonl
data/photo_review.md
samples/SELECTION.md
pipeline/pyproject.toml
pipeline/pipeline/__init__.py
pipeline/pipeline/schema.py
pipeline/pipeline/gates.py
pipeline/pipeline/score.py
pipeline/pipeline/build.py
pipeline/pipeline/photos.py
pipeline/pipeline/collect/__init__.py
pipeline/pipeline/collect/startupdetector.py
pipeline/pipeline/collect/sprind.py
pipeline/pipeline/collect/exist.py
pipeline/pipeline/collect/university.py
pipeline/pipeline/collect/accelerator.py
pipeline/pipeline/collect/dehub.py
pipeline/pipeline/collect/alumni.py
pipeline/pipeline/collect/linkedin_google.py
pipeline/tests/test_gates.py
pipeline/tests/test_score.py
pipeline/tests/test_build.py
web/package.json
web/tsconfig.json
web/next.config.ts
web/postcss.config.mjs
web/app/globals.css
web/app/layout.tsx
web/app/page.tsx
web/app/company/[slug]/page.tsx
web/app/rejections/page.tsx
web/app/method/page.tsx
web/lib/data.ts
```

Venture files, after the names are cited:

```
data/analyst/{slug}.yml          ×7
data/memos/{slug}.md             ×7
samples/{slug}.md                ×7
```

Not in the tree: shadcn, `components.json`, `web/components/ui/`, `web/lib/i18n.ts`, a locale switch, `data/synonyms.json`, `pipeline/synonyms.py`, `test_synonyms.py`, `test_build.py`, `data/sources.json`, `rubric.yaml`, a single `collect.py`.

## Out of scope

Outreach, a watchlist, user accounts, saved views, a database, email alerts, maps, and charts of the German AI market. Comparison with HTGF's existing portfolio is not a ranking in this set. Alumni appear only as a Tier 1 lead source.

## Acceptance

A reviewer who clones the public repo can:

1. Read why a row is in or out without running code.
2. Run the pipeline tests with no network and no key, and see the committed scores match `score.py`.
3. Open the German browser, query a name or the English one-liner, and open that memo.
4. See a memo within 850 words, with markers on the factual claims, the four grades, a bottom-up market with the arithmetic, kill criteria, the AI-Act flag, co-investors taken from the YAML, and a Fazit of `call`, `kein_call`, or `beobachten`.
5. Read `eval.md` and the method page and see the as-of pin, the sources that were not used, the GitHub and Hugging Face bias, and that LinkedIn dorks are not reproducible. The grade tally is labelled anecdotal.
6. Open the history of any screened slug and see `analyst: <slug> draft` against `analyst: <slug> reviewed`, with no squash hiding the diff.
7. The app renders on a 390px viewport.
