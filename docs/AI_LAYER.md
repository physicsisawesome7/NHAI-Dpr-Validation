# AI Layer — Gemini on Vertex AI (ADC), verified against the source

The validation engine stays deterministic: arithmetic, chainages, spans, TCS lengths and
code-clause rules are computed in Python. The language model is used only where reading
is the hard part, and **nothing it says reaches the officer unless the words it quotes are
found in the source document**.

```
             DPR volumes (per-project Qdrant)          IRC / MoRTH / NHAI codes (local hybrid KB)
                         │                                          │
          passages chosen per parameter                 dense bge-small + BM25, RRF,
                         │                              routed to the code the question names
                         ▼                                          ▼
                 ┌────────────────────────── src/llm/gateway.py ──────────────────────────┐
                 │ google-genai · Vertex AI · gcloud Application Default Credentials (ADC) │
                 │ gemini-3.5-flash → gemini-3.8-flash fallback · JSON schema output        │
                 │ temperature 0 · thinking budget · retry on 429/503 · disk cache · usage │
                 └─────────────────────────────────────────────────────────────────────────┘
                         │                                          │
                         ▼                                          ▼
              src/llm/verify.py: quote must be found in the cited passage (normalised
              containment or ≥ 0.86 similarity); every number in the value must be in the quote
                         │                                          │
          rejected → shown in "Rejected model statements"   not verified → answer withheld
          verified → Suite 9 register / Suite 7 AI / scope  verified → answer + clause citation
```

## Setup

```powershell
gcloud auth application-default login
```

`.env` (git-ignored):

```
LLM_PROVIDER=vertex
VERTEX_PROJECT=<your GCP project>
VERTEX_LOCATION=global
VERTEX_MODELS=gemini-3.5-flash,gemini-3.8-flash
LLM_THINKING_BUDGET=1024
```

No API key is stored anywhere; the gateway authenticates with ADC. `OPENCODE_API_KEY`
remains an optional text-only fallback. With no provider the desk runs Suites 1–8 only.

Build the standards knowledge base once (downloads the public IRC/MoRTH/NHAI PDFs listed in
`knowledge-base/00_index/manifest.json`, checks SHA-256, indexes locally):

```powershell
python -m scripts.build_standards_kb
```

## Where the model is used

| Place | What the model does | What is verified before use |
|---|---|---|
| **Suite 9 – Key-parameter register** (`src/dpr_validate/claims.py`) | Reads each volume and states 19 project parameters (length, lanes, ROW, design speed, MSA, CBR, civil cost, TPC, bridges, VUPs, culverts, toll plazas, EIRR …), with the heading that names each figure and what it includes | Quote found on the cited page; every number in the value present in the quote; heading quote found in the same passage (a bare number without a verified heading is rejected) |
| Cross-volume comparison | none – plain arithmetic with per-parameter tolerance | Only whole-project, like-for-like figures are compared; existing-road, new-construction-only and differently-defined figures are kept as context |
| **Ask the codes** (desk lens, `POST /api/desk/standards/ask`) | Answers a codal question from retrieved IRC/MoRTH clauses | Quote found in a retrieved clause; numbers in the answer present in the quote; otherwise the answer is withheld and the clauses are shown |
| Finding lookup (`/api/bridge/chat`) | Explains a finding from DPR and code passages, one sentence per source | Each sentence's quote is checked; unsupported sentences are dropped and counted |
| Suite 7 AI compliance, Suite 1 scope audit | Pairs a DPR statement with a code clause it may breach | Both the DPR quote and the code quote must verify |
| Drawing / chart extraction (`vision_client.py`) | Reads TCS, GAD and lead-chart images to JSON | Values feed deterministic checks, which cite the page |

### Guarding against false contradictions

Verifying quotes stops invented numbers. A second failure mode is more subtle: two *true*
figures that measure different things. Testing on the NH-753B hackathon set surfaced three:

| Figures | Why they are not a contradiction |
|---|---|
| Major bridges 1 (Schedule A) vs 5 (Main Report) | Schedule A describes the existing site |
| Major bridges 3 (PATSC) vs 5 | PATSC counts new construction only |
| Civil cost 840.35 (PATSC) vs 790.08 Cr | 840.35 includes labour cess and utility shifting |

The extractor therefore records a **basis** for every figure (`proposed_total`, `existing`,
`new_construction_only`, `partial_or_subset`, `different_definition`) and the verbatim heading.
A deterministic gate then checks the two headings: different formula references
(`(A+ii+iii+iv)` vs `(B+C+D+E)`) or a qualifier present in one heading only (incl., GST, cess,
utility, existing, new …) downgrade a cost or count mismatch to an **Advisory "confirm basis"**
item instead of a Major contradiction.

## Results

### Standards Q&A (`python -m evals.standards_qa.run_eval`)

25 officer-style questions across IRC:SP:84, SP:73, SP:87, SP:19, SP:13, SP:88 and IRC:37. Each
answer was read from the code PDF, with its page. Two questions have no answer in the codes
(toll rate per km, EV chargers per km) and test that the system declines.

| Metric | Result |
|---|---|
| Retrieval hit@1 / hit@3 / hit@8 (right code and page ±1) | 82.6 % / 100 % / 100 % |
| Grounded answer correct and verified | **23 / 23** |
| Grounded answer wrong | 0 |
| Cited the expected code | 23 / 23 |
| Declined the 2 unanswerable questions | 2 / 2 |
| Same model, closed-book (no retrieval) | 15 / 23 (65 %), and it invented a toll rate and an EV norm |

Routing retrieval to the code the question names or implies (2-lane → SP:73, 4-lane → SP:84,
6-lane → SP:87) raised hit@1 from 47.8 % to 82.6 %: the three manuals repeat many clauses almost
word for word, and without routing a correct figure was often cited from a sibling manual.

Caveat: 25 questions written while reading the PDFs is a small set and favours clauses with clear
numeric answers. It shows the mechanism works; it is not a measure of coverage of every code.

### Suite 9 on the hackathon data (NH-753B, all 15 files ingested)

| | |
|---|---|
| Statements extracted / verified / rejected | 73 / 72 / 1 (98.6 % verified; 5 of them are table cells verified by label-and-value on the same row or column) |
| Cross-volume finding (Minor) | **Pavement design period** – Pavement Design Report p.42 main-carriageway analysis "Design Period (years) 30" vs Main Report p.30 "designed for 20 years design life" and Schedule B p.24 "minimum design period of 20 years". The p.42 analysis uses BUC/TDC fatigue checks (rigid pavement), so the engineer must confirm the adopted pavement type and correct whichever volume is wrong. |
| Same-volume findings (Advisory) | **Project length** – the Main Report states 56.355 km (p.10), 56.228 km (p.26) and 56.23 km (p.56); PATSC states 56.355 km (slide 2) and 56.23 km (slide 13). |
| Major/Critical false positives | 0 |
| Run time | ≈ 30–60 s for all volumes (4 parallel calls); cached re-runs are instant |

Cases found while testing that are **not** contradictions, and the rule that now handles each:

| Figures | Rule |
|---|---|
| Major bridges 1 (Schedule A, existing site) vs 5 (proposed) | basis `existing` – kept as context |
| Major bridges 3 "(New Construction)" (PATSC) vs 5 | basis `new_construction_only` |
| Civil cost 840.35 "incl. Labour Cess & Utility Shifting" vs 790.08 Cr | heading qualifier differs → not compared |
| TPC 1064.34 "(A+ii+iii+iv)" vs 1252.58 "(B+C+D+E)" | formula references differ → Advisory "confirm basis" |
| Subgrade CBR "minimum 8 %" and "maximum 10 %" | min/max range |
| VUP 07 and LVUP 12 | distinct items (headings share no word); parameter split into VUP and LVUP+SVUP |
| Design speed "80-100 kmph" | values from one quote are a printed range |

**Recall check** (`python -m evals.param_register.seeded_test`): four contradictions planted in a
copy of the extracted volumes (pavement design period 20 → 15 years in Schedule B, minor bridges
26 → 28 and toll plazas 1 → 2 in PATSC, 4-lane → 6-lane in the TCS schedule). **4 / 4 caught**:
for each, the planted figure itself was extracted, verified and raised as a MISMATCH.

### Full audit on the hackathon data (Suites 1–9, through the desk API)

98 findings across 15 documents (34 Critical, 37 Major, 23 Minor, 4 Advisory), 13/17 deliverables
present. The 95 deterministic findings match the earlier verified NH-753B baseline exactly; the
other 3 are the verified Suite 9 items above. Two further safeguards came out of this run:

- **No duplicates.** The AI scope audit (Suite 1) and AI compliance pairing (Suite 7) found real
  issues — the PATSC slide header copied from the Bijni–Mandi NH-20/NH-154 project, Schedule D
  citing both the 2-lane and 4-lane manuals, TCS shoulder widths below IRC:SP:84 Table 2.3 — but
  deterministic rules had already raised each one, so the AI copies are dropped.
- **Interpretation is capped.** A verbatim quote can still be misread: one AI pairing read "30" in a
  header-less table row as a 30 mm BC layer. AI compliance findings are therefore capped at Minor,
  and at Advisory when the DPR quote is only a row of numbers; AI scope findings now carry the
  page found for each quote.

### Second DPR: Bharatmala Jaipur–Kishangarh–Ajmer–Jodhpur feasibility report (different consultant, expressway)

Volume III (cost estimate, 99 pages) and Volume I pages 1–120 (main report) were ingested without
any code change.

| | |
|---|---|
| Statements extracted / verified / rejected | 32 / 30 / 2 (93.8 %); both rejections were bare numbers with no verifiable heading |
| Contradictions raised | none |
| What it read correctly | design speed 120 km/h, ROW 90 m, depressed median 15 m (Vol I p.34); per-section lengths and costs (Jaipur–Beawar incl. spur 175.37 km, Pali–Balotra 117.66 km, 6-lane 161.28 km + 4-lane spur 14.10 km) tagged as *segment*; Vol I's all-corridor totals (360.602 km, ₹8,087 Cr "including utility shifting") tagged as differently defined |

This package exposed the main gap: it has several sections, and the register compares whole-project
figures only, so section figures are listed as context rather than matched section-by-section
across volumes. Section-aware matching is the next step.

## Limits

- The model can still miss a parameter (reported as *not stated*) when the passage that states it
  is not among the passages selected for that volume; the register never fills a gap by guessing.
- Run-to-run variation exists even at temperature 0 when the prompt or the passages change (for
  example after another volume is ingested): which figures are extracted, and so which Advisory
  items appear, can differ between fresh runs. The cache makes a given input reproducible, and only
  verified, like-for-like figures can raise a finding.
- Multi-section packages are not yet compared section by section (see the Jaipur–Jodhpur test).
- Docling on a 426-page report needed > 11 GB RAM; long volumes should be ingested in page ranges
  (`--pages`), which keep the original page numbers.
- Six scanned NHAI/MoRTH circulars in the manifest have no text layer and are not yet in the
  local KB (they need OCR); three references could not be downloaded from the publisher.
- The embedded Qdrant store admits one process at a time: run the KB build or the evaluation
  with the desk server stopped, or point `QDRANT_URL` at a shared Qdrant server.
