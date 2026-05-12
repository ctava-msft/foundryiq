# Specification — Agentic Retrieval for Prior Authorization with Foundry IQ

Status: Draft v0.1
Owner: ctava
Last updated: 2026-05-11

## 1. Purpose

Showcase **agentic retrieval** in **Azure AI Search** orchestrated by **Azure AI Foundry IQ** for a regulated, multi-source **Prior Authorization (PA)** decisioning workload. The system must demonstrate that a Foundry IQ knowledge base (KB) with multiple knowledge sources (KS) and iterative agentic retrieval beats a single-shot vector or hybrid search baseline on answer quality, citation precision, and policy compliance.

A working hypothesis we will validate with evals:

> Iterative, planner-driven retrieval across a private policy index plus a public regulatory source yields a measurable lift (target +25–40% answer score, in line with the published Foundry IQ retrieval study) over directly searching either source alone.

## 2. Scope

In scope:

- One reference PA scenario — **MP.PA.133 Knee Arthroplasty** — modeled as PDF policy plus structured metadata (procedure codes, lines of business, denial classifications).
- Foundry IQ **knowledge base** with two **knowledge sources**:
  - **KS1 — `pa-policies` (Azure AI Search index)**: chunked + vectorized PA policies, semantic configuration enabled.
  - **KS2 — `cms-gov-bing` (Bing grounding)**: scoped to US federal payer / coverage sources (`cms.gov`, `medicare.gov`, `medicaid.gov`, `hhs.gov`, `ncbi.nlm.nih.gov`).
- End-to-end scripts: `create.py` (index), `ingest.py` (crack + chunk + embed + upload), `setup_kb.py` (KB + KS wiring in Foundry IQ), `query.py` (baseline vs. agentic retrieval with evals).
- Infra-as-code in `infra/` provisions the Foundry account, project, AI Search service, embedding + chat model deployments, and Bing grounding resource, plus RBAC for the workload identity.

Out of scope (for this spec):

- MCP server, AKS deployment, APIM gateway (already present in the repo but not exercised here).
- Fabric / OneLake facts memory.
- Production-grade UM (utilization management) workflow, EHR integration, member privacy review.

## 3. Reference data

### 3.1 PA policy (mock) — MP.PA.133 Knee Arthroplasty

| Field | Value |
| --- | --- |
| Policy ID | `MP.PA.133` |
| Title | Knee Arthroplasty |
| Type | `MEDICAL_PA` |
| Prior Authorization | Required |
| Effective date | 09/25 |
| Revision date | 06/25 |
| Lines of business | `COMMERCIAL_HMO`, `COMMERCIAL_PPO`, `MEDICARE_PA`, `MEDICAID_HEALTH_CHOICES_PH`, `CHIP`, `MEDICARE_DSNP`, `CHC_MLTSS`, `FEHBP`, `PSHBP` |

Procedure codes (all `COVERED`):

| Code | Description |
| --- | --- |
| 27438 | Arthroplasty, patella; with prosthesis |
| 27446 | Arthroplasty, knee, condyle and plateau; medial OR lateral compartment |
| 27447 | Arthroplasty, knee, condyle and plateau; medial AND lateral compartments with or without patella resurfacing (total knee arthroplasty) |
| 27486 | Revision of total knee arthroplasty, with or without allograft; 1 component |
| 27487 | Revision of total knee arthroplasty, with or without allograft; femoral and entire tibial component |

Denial classifications (excerpt):

- `ACTIVE INFECTION CONTRAINDICATION` — active joint infection or systemic bacteremia (27438/27446/27447).
- `ACTIVE INFECTION CONTRAINDICATION` — active skin infection or open wound at planned surgical site.
- `CONTRAINDICATION PRESENT` — progressive neurologic disease as etiology for pain, instability, or disability.
- `CONTRAINDICATION PRESENT` — allergy to specific implant components.
- `BMI INSUFFICIENT` — BMI > 50.
- `CONTRAINDICATION PRESENT` — end-stage renal disease (dialysis).
- `CONTRAINDICATION PRESENT` — Stage IV cancer or active cancer treatment, with named exceptions.
- `FDA OFF LABEL` — prosthetic devices without FDA approval (all listed codes including revisions).
- `CONDITIONAL COVERAGE` — active tobacco / vape / recreational cannabis use without counseling + cessation referral.
- `LIMITATION DUE TO BODY HABITUS` — BMI > 40, expectation of weight-management efforts; documentation required.

The PDF rendition of the above (`inputs/MP.PA.133-knee-arthroplasty.pdf`) is the canonical KS1 document for this spec.

### 3.2 Public regulatory source (KS2)

Bing grounding restricted to US government and federal payer sites for cross-checking coverage rules:

- `cms.gov` — NCDs, LCDs, coverage manuals.
- `medicare.gov` — beneficiary-facing coverage summaries.
- `medicaid.gov` — federal Medicaid coverage policy.
- `hhs.gov`, `ncbi.nlm.nih.gov` — secondary regulatory / clinical evidence.

The Bing grounding connection is provisioned by `infra/core/ai/foundry.bicep` and connected at the Foundry project level.

## 4. Architecture

```text
                +---------------------------+
                |  Foundry IQ Agent (chat)  |
                |  - planner / retrieval    |
                |  - reasoning effort: med  |
                +-------------+-------------+
                              |
                +-------------v-------------+
                |  Foundry IQ KnowledgeBase |
                |   pa-knowledge-base       |
                +---+-------------------+---+
                    |                   |
       +------------v---+        +------v-----------+
       | KS1 AI Search  |        | KS2 Bing ground. |
       | pa-policies    |        | cms.gov scope    |
       +------------+---+        +------+-----------+
                    |                   |
      +-------------v-+              (web)
      | Azure AI      |
      | Search index  |  <-- ingest.py (PyMuPDF + embeddings)
      +---------------+
```

Core Azure resources (provisioned by `infra/main.bicep`):

- `Microsoft.CognitiveServices/accounts` (kind `AIServices`) — Foundry account `cog-<token>` with default project `proj-default`.
- `Microsoft.CognitiveServices/accounts/deployments` — `gpt-4o-mini` (chat) and `text-embedding-3-large` (3072-dim).
- `Microsoft.Search/searchServices` — basic SKU, `semanticSearch=standard`, local auth disabled, RBAC for the workload identity.
- `Microsoft.Bing/accounts` (kind `Bing.Grounding`, SKU `G1`) — connected at the project level via `Microsoft.CognitiveServices/accounts/projects/connections`.

## 5. Index design (KS1)

Index name: `pa-policies` (overrides `AZURE_AISEARCH_CREATE_INDEX`).

| Field | Type | Notes |
| --- | --- | --- |
| `id` | `Edm.String` (key) | UUID per chunk |
| `policy_id` | `Edm.String` (filterable, facetable) | e.g., `MP.PA.133` |
| `policy_title` | `Edm.String` (searchable) | e.g., `Knee Arthroplasty` |
| `policy_type` | `Edm.String` (filterable, facetable) | e.g., `MEDICAL_PA` |
| `lines_of_business` | `Collection(Edm.String)` (filterable, facetable) | tags |
| `procedure_codes` | `Collection(Edm.String)` (filterable, facetable) | CPT codes |
| `denial_classifications` | `Collection(Edm.String)` (filterable) | denial category tags |
| `effective_date`, `revision_date` | `Edm.String` (filterable) | `MM/YY` strings |
| `page_num`, `chunk_num`, `chunk_begin`, `chunk_end` | `Edm.String` | provenance |
| `chunk` | `Edm.String` (searchable, en.microsoft analyzer) | chunk text |
| `url` | `Edm.String` | source URL |
| `embeddings` | `Collection(Edm.Single)` | 3072-dim, HNSW + exhaustive KNN profiles |

Semantic configuration `default-semantic-config`:

- title field: `policy_title`
- prioritized content fields: `chunk`
- keywords fields: `procedure_codes`, `denial_classifications`

## 6. Pipelines

### 6.1 `scripts/create.py`

Creates or updates the AI Search index using the schema above. Reads `AZURE_AISEARCH_ENDPOINT`, `AZURE_AISEARCH_ADMIN_KEY` (or `DefaultAzureCredential`), `AZURE_AISEARCH_CREATE_INDEX`, `AZURE_EMBEDDING_DIMENSIONS=3072`.

### 6.2 `scripts/ingest.py`

- Iterates PDFs in `inputs/`.
- Extracts text per page with PyMuPDF; chunks by token count (~700 tokens, overlap 100).
- Calls `text-embedding-3-large` on the Foundry endpoint.
- Uploads documents with policy metadata to the AI Search index.

### 6.3 `scripts/setup_kb.py` (new)

- Uses the `azure-ai-projects` SDK against `FOUNDRY_PROJECT_ENDPOINT` with `DefaultAzureCredential`.
- Creates / updates KB `pa-knowledge-base`.
- Adds KS1 `pa-policies` pointing to the AI Search connection (search service connection created at the project level).
- Adds KS2 `cms-gov-bing` using the Bing grounding connection, with allow-list scoped to the US gov sites in §3.2.

### 6.4 `scripts/query.py`

- Accepts a question (CLI prompt or `--question`) and optional `--reasoning-effort` (`minimal|low|medium`).
- Three retrieval modes:
  1. **`baseline-vector`** — vector top-k against `pa-policies`, single shot.
  2. **`baseline-hybrid`** — hybrid (keyword + vector) + semantic ranker, single shot.
  3. **`agentic`** — Foundry IQ KB retrieval with planner reasoning.
- Captures: latency, retrieved citations (KS, doc id, url), answer text.
- Writes results to `outputs/<run-id>/<mode>.json`.

## 7. Evaluation

Goal: reproduce, on this PA workload, the iterative-retrieval lift reported by Foundry IQ (~36% relative on average across mixed KBs).

Eval dataset: `evals/pa-knee-arthroplasty.jsonl`, ~20 questions covering:

- Coverage Q&A (e.g., "Is CPT 27447 covered for a Medicare DSNP member?").
- Contraindication checks (BMI thresholds, infection, ESRD, FDA off-label).
- Conditional coverage (tobacco/vape cessation referral).
- Cross-source reconciliation (policy vs. CMS NCD).
- Negative cases — questions whose answer is not in the policy and must be declined.

Each eval row carries: `question`, `expected_answer`, `must_cite_policy_ids`, `must_cite_url_globs`, `must_decline` (bool).

Eval runner: `scripts/eval.py`

- Iterates the dataset across the three retrieval modes.
- Scores each answer with the Foundry **Azure AI Evaluation SDK** evaluators:
  - `GroundednessEvaluator` (LLM-as-judge, grounded in retrieved context),
  - `RelevanceEvaluator`,
  - `RetrievalEvaluator` (citation precision / recall vs `must_cite_*`).
- Deterministic rule checks: `must_decline`, citation URL host allow-list, policy id present.
- Aggregates per-mode mean scores + writes a Markdown report to `outputs/eval-report.md`.

Pass criteria for the showcase:

| Metric | Baseline (vector or hybrid) | Agentic | Lift |
| --- | --- | --- | --- |
| Mean answer score (0–100) | ≥ 55 | ≥ 75 | ≥ +20 abs / +25% rel |
| Citation precision | ≥ 0.6 | ≥ 0.85 | — |
| Decline correctness | ≥ 0.6 | ≥ 0.9 | — |

These are targets, not contractual SLOs; the actual numbers will be recorded in `outputs/eval-report.md`.

## 8. Identity, security, networking

- A user-assigned managed identity (`id-foundryiq-<token>`) gets, at resource-group scope:
  - `Cognitive Services OpenAI User`, `Cognitive Services User`, `Azure AI Developer` (Foundry).
  - `Search Index Data Contributor`, `Search Service Contributor` (AI Search).
  - `Storage Blob Data Contributor` (raw inputs).
- The same role bundle is granted to `developerPrincipalId` (when set) so the developer can run the local scripts.
- Local-auth is disabled on the AI Search service (`disableLocalAuth: true`); the Foundry project-level Search connection uses **AAD passthrough**, and scripts use `DefaultAzureCredential`.
- Storage uses `allowSharedKeyAccess: false` — Entra ID only.
- Bing grounding key is read by Bicep via `listKeys` and stored only inside the project connection.

## 9. Deployment workflow

```powershell
# 1. Provision infra (subscription-scoped)
azd auth login
azd up

# 2. Local env from azd outputs
azd env get-values | Out-File -FilePath .env -Encoding utf8

# 3. Create / update search index
python scripts/create.py

# 4. Ingest PA policy PDFs from inputs/
python scripts/ingest.py

# 5. Configure Foundry IQ KB + KS (AI Search + Bing)
python scripts/setup_kb.py

# 6. Run baseline + agentic comparison
python scripts/query.py --question "Is CPT 27447 covered for a Medicare DSNP member with BMI 52?"

# 7. Run the evaluation
python scripts/eval.py --report outputs/eval-report.md
```

## 10. Open issues

1. The Foundry IQ **knowledge agent** (data-plane) is created at runtime by `scripts/setup_kb.py`; only the underlying Search service, model deployments, project, and Search/Bing connections are IaC. This is expected today.
2. Bing grounding allow-list (`cms.gov` etc.) is enforced in `scripts/setup_kb.py` via Foundry IQ source configuration, not in Bicep. Documented in the script header.
3. Embedding dimension is fixed at 3072 (`text-embedding-3-large`); downgrading to `text-embedding-3-small` (1536) requires re-creating the index.
