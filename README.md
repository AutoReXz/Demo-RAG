# SpareParts AI

**Retrieval-grounded customer support for equipment spare parts**

[![Python](https://img.shields.io/badge/Python-3.12-3776AB)](https://www.python.org/) [![Streamlit](https://img.shields.io/badge/UI-Streamlit-FF4B4B)](https://streamlit.io/) [![Retrieval](https://img.shields.io/badge/Retrieval-BM25%20%2B%20RapidFuzz-285A74)](#retrieval-strategy)

SpareParts AI answers Indonesian-language questions about parts, stock, and basic maintenance, then records order or support requests for staff review. A validated Excel workbook supplies catalog and maintenance facts. Gemini and Ollama can assist with intent routing and wording, while the application owns retrieval, compatibility checks, and ticket creation. The same workflow runs offline using rules.

**Status** · Functional, independent portfolio prototype using synthetic customer identities, prices, and inventory.

[Demo](#demo) · [Architecture](#system-architecture) · [Run locally](#getting-started) · [Evaluation](#evaluation-and-testing)

![Streamlit chat showing the HTR 855 hydraulic filter, its part code, demo price, and dated stock](docs/assets/chat-overview.png)

*Offline catalog lookup for an HTR 855 hydraulic filter. The reply includes the part code, demo price, and stock as of the date in the workbook.*

## Project overview

Spare parts inquiries often begin with a partial code, an informal name, or a question that omits the equipment model. A wrong match can produce an incompatible quote or turn a stock inquiry into an incorrect order request. Inspired by a support workflow at Harfia Construction Machinery (HCM), this self-initiated prototype handles routine questions, asks for missing details, and records cases that need staff judgment.

## Demo

![Two-turn chat showing the assistant recognize a stock follow-up without a repeated part name](docs/assets/contextual-conversation.png)

*The assistant resolves “Stoknya berapa?” against the hydraulic filter discussed in the previous turn.*

![Streamlit ticket table showing a two-unit order request and a staff handoff from the public demo session](docs/assets/order-ticket.png)

*The order request and explicit handoff appear in the session’s ticket table. The rows are local records awaiting staff review.*

![Streamlit evaluation tab showing 83 of 83 offline workbook scenarios passing and a table of scenario results](docs/assets/evaluation.png)

*The evaluation tab runs the workbook scenarios and displays each case’s expected action, observed route, and outcome.*

<details>
<summary>Offline routing trace</summary>

![Expanded Streamlit trace showing offline intent recognition and a successful part-name match](docs/assets/routing-trace.png)

*The trace shows the offline intent decision and the successful match by part name.*

</details>

[Reproduce the demo and captures](docs/demo-guide.md)

## Key features

| Area | Implemented behavior |
| --- | --- |
| Retrieval and grounding | Normalized exact and partial part codes, synonym and typo handling, equipment compatibility, stock freshness, and title-weighted BM25. |
| LLM orchestration | Optional Gemini or Ollama intent routing, Pydantic schemas, context-grounding checks, and optional rewriting with a deterministic fallback. |
| Conversation | Per-session equipment and part context, candidate selection, short follow-ups, expiring part/topic slots, and clarification. |
| Safety and reliability | Input validation, session rate limiting, pattern-based injection detection and PII redaction, safety escalation, a kill switch, and provider timeouts. |
| Business workflow | Local JSONL records for orders, mechanic requests, handoffs, and safety escalation. A ticket records a request. Staff review availability, pricing, and delivery outside the demo. |
| Evaluation | A pytest suite and a separate workbook evaluator available both from the CLI and in Streamlit. |

## System architecture

```mermaid
flowchart TD
    User["User"] <--> UI["Streamlit chat and session state"]
    UI --> Assistant["Assistant orchestrator"]
    Workbook["Excel demo workbook"] --> Load["Load and validate workbook"]
    Load --> Parts["Part index: codes and names"]
    Load --> Docs["In-memory BM25 document index"]

    Assistant --> Safety["Validate input, redact patterns, and apply safety checks"]
    Safety -->|"Eligible turn"| Context["Resolve follow-up or match part code"]
    Safety -->|"Escalation"| Tickets["Create local JSONL ticket"]
    Safety -->|"Refusal or input limit"| Reply["Final reply"]
    Context -->|"No direct resolution"| Mode{"Intent selection"}
    Mode -->|"Model router enabled"| Router["Gemini or Ollama: structured route and grounding checks"]
    Mode -->|"Model enabled, router disabled"| Classifier["Structured classifier with rule checks"]
    Mode -->|"Offline"| Rules["Deterministic intent rules"]
    Router -->|"Rejected or unavailable"| Rules
    Classifier -->|"Unavailable"| Rules
    Router -->|"Accepted"| Action["Apply retrieval or workflow action"]
    Classifier -->|"Accepted"| Action
    Rules --> Action
    Context -->|"Resolved code or follow-up"| Action

    Action <-->|"Part lookup"| Parts
    Action <-->|"Maintenance or troubleshooting"| Docs
    Action -->|"Order, mechanic request, or handoff"| Tickets
    Action -->|"Answer, clarification, or other reply"| Draft["Deterministic reply"]
    Tickets --> Reply
    Draft -->|"Eligible answer and rewriting enabled"| Rewrite["Optional model rewrite"]
    Rewrite --> Guard{"Rewrite passes validation?"}
    Guard -->|"Pass"| Reply
    Guard -->|"Reject or unavailable: use draft"| Reply
    Draft -->|"Other turns or rewriting disabled"| Reply
    Reply --> Audit["Append JSONL audit event"]
    Reply --> UI
```

[Request lifecycle, state, and storage](docs/architecture.md)

## AI engineering approach

- **Keep facts in the application.** Part codes, compatibility, prices, dated stock, and maintenance guidance come from workbook records. The assistant builds the answer and applies order and escalation rules in Python.
- **Validate decisions before using them.** Pydantic checks the router’s output shape and allowed values. Application checks compare proposed equipment, part terms, topics, quantities, and choices against the message, usable session context, and candidate list. Unsupported fields can be dropped, and low-confidence or conflicting routes can fall back to keyword rules.
- **Check optional rewrites.** The validator compares sets of normalized number and code tokens and checks for added links and selected promise terms. If the model times out, returns an empty result, or fails the check, the deterministic draft stays in place. These checks cover specific risks and leave semantic details, such as which number refers to which fact, outside their scope.
- **Handle uncertainty explicitly.** The assistant requests the equipment model, presents catalog candidates, asks which maintenance topic the customer means, or records a handoff. Offline mode runs the same retrieval, ticketing, and safety logic without a model.

## Retrieval strategy

| Path | How it works |
| --- | --- |
| Part codes | Normalize the query and catalog codes, prefer exact keys, and use prefix matches for partial codes. Ties and some short prefixes require confirmation. A direct code lookup can show an explicit compatibility warning when the stated model differs. |
| Part names | Match the query’s domain terms against normalized names and synonyms. RapidFuzz corrects eligible near-matches, and the equipment model filters candidates. Unknown terms or missing equipment can trigger clarification or a handoff. |
| Maintenance and troubleshooting | In-memory BM25 ranks workbook entries using doubled title tokens and selected body fields. Results require title-term overlap, honor equipment filters, and can trigger clarification when titles or unit matches are ambiguous. |

Retrieval is lexical throughout. It works well for stable identifiers and domain terms, and its coverage depends on the vocabulary and workbook content. Paraphrases and unfamiliar field terms can reduce recall.

## Example conversations

Keep the profile on **Publik** and send these messages in order in the same chat. The Indonesian excerpts were verified in offline mode. The order example requires fresh demo stock. The [demo guide](docs/demo-guide.md) explains how to reproduce it after the snapshot ages.

| Customer message | Observed reply excerpt | What it demonstrates |
| --- | --- | --- |
| `Harga filter hidrolik HTR 855?` | “Filter Hidrolik kode TB504.581E.2, untuk HTR 855. Harga demo: Rp250.000.” | Catalog lookup by name and equipment model. |
| `Stoknya berapa?` | “(Melanjutkan part sebelumnya: filter hidrolik.)” followed by “Stok demo: 15 di gudang Palembang (per 16 Des 2026).” | The second turn reuses the part from the first turn. |
| `pesan 2` | “Baik, permintaan 2 x Filter Hidrolik TB504.581E.2 sudah saya teruskan ke tim sparepart” followed by a generated demo ticket ID. | A local order request for staff confirmation. |
| `staf` | “Baik. Pertanyaan Anda sudah saya teruskan ke tim sparepart” followed by a generated demo ticket ID. | An explicit handoff recorded in the same session. |

## Technology stack

| Technology | Purpose |
| --- | --- |
| Python, Streamlit | Conversational orchestration and an interface for chat, traces, tickets, and evaluation. |
| RapidFuzz, in-memory BM25 | Part-name typo matching and lexical document ranking. |
| Pydantic | Schema validation for model routing and classification. |
| Gemini via Google Gen AI SDK, Ollama via HTTP | Optional cloud and local model providers. |
| OpenPyXL, Excel, JSONL | Workbook ingestion and local audit/ticket persistence. |
| python-dotenv, pytest | Local configuration and automated regression tests. |

## Dataset

The [demo workbook](data/Data%20Demo%20Asisten%20Sparepart%20HCM.xlsx) contains **29 parts, 11 maintenance entries, seven troubleshooting entries, and four synthetic customer profiles**. The evaluator loads **30 basic and 53 advanced scenarios**. Startup validates required sheets, unique part IDs, supported equipment labels, and price, stock, and update-date fields. The sidebar shows the loaded workbook version.

Prices, stock quantities, and customer identities are synthetic. Part and equipment references and guidance sources are recorded in the workbook. Inventory comes from a dated demo snapshot and has no live inventory or commercial feed.

## Getting started

Use Git with access to the repository and Python 3.12, the version used for verification. Installing dependencies requires package registry access. Offline mode requires neither a model installation nor a provider credential.

**macOS and Linux**

```bash
git clone https://github.com/AutoReXz/Demo-RAG.git
cd Demo-RAG
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env
python -m streamlit run app.py
```

**Windows PowerShell**

```powershell
git clone https://github.com/AutoReXz/Demo-RAG.git
cd Demo-RAG
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
.\.venv\Scripts\python.exe -m streamlit run app.py
```

Open the local URL printed by Streamlit, normally `http://localhost:8501`. Select **Percakapan** and try the first example. Use the virtual environment’s Python for the evaluation commands on Windows.

## LLM configuration

The tracked [example configuration](.env.example) explicitly selects offline mode. Existing shell variables take precedence over `.env`. If `LLM_PROVIDER` is unset, the application defaults to Gemini when `GEMINI_API_KEY` is set and offline otherwise.

| Mode | Configuration |
| --- | --- |
| Offline | `LLM_PROVIDER=offline` enables rule-based operation. |
| Ollama | Set `LLM_PROVIDER=ollama`, start Ollama, and run `ollama pull qwen3:4b`. The defaults are `OLLAMA_URL=http://localhost:11434` and `OLLAMA_MODEL=qwen3:4b`. Check the service with `python scripts/cek_ollama.py`. |
| Gemini | Set `LLM_PROVIDER=gemini` and a private `GEMINI_API_KEY`. The source default is `GEMINI_MODEL=gemini-3.5-flash`. Choose a model available to your account that supports structured output. Gemini is an external service. Use synthetic inputs because pattern redaction leaves residual identifiers. |

`LLM_ROUTER=true` enables the structured router when a model is available. `LLM_ROUTER=false` uses the older classification path with rule checks. `LLM_COMPOSE=false` keeps deterministic wording. Both settings default to `true`. Keep `.env` local.

## Evaluation and testing

```bash
python -m pytest -q
python scripts/run_eval.py
# Optional, with Ollama configured and running
python scripts/run_eval.py --llm --router on -v
```

| Check | Verified outcome |
| --- | --- |
| Pytest | 125 passed. Includes retrieval and conversation regressions, routing and rewrite guards, safety controls, and simulated client behavior. |
| Workbook evaluation, offline | 83/83 passed. The evaluator checks expected final routes and specified content constraints on fixed scenarios. |
| Live model evaluation | Outside this verification run. |

Verified with Python 3.12 and workbook version `4b579d539627`. The 83 scenarios are fixture coverage, so the result applies to this workbook and configuration. See the [evaluation notes](docs/evaluation.md) for the stock freshness override, test methodology, and comparison commands.

## Project structure

```text
app.py                  Streamlit entry point
core/
  assistant.py          Conversation, routing, deterministic answers and workflows
  data_store.py         Workbook loading and validation
  retrieval.py          Part index and BM25 document index
  llm.py, router.py     Provider clients, rule fallback, and grounding checks
  security.py, audit.py Input and reply guards, local audit and ticket storage
  evaluation.py         Workbook scenario runner and scoring
data/                   Demo workbook
prompts/                Indonesian-language model prompts
scripts/, tests/        Evaluation tools and automated tests
docs/                   Architecture, evaluation, demo guide, and screenshots
```

## Engineering decisions and trade-offs

- **Deterministic business logic** makes decisions traceable to workbook data and Python rules. It requires explicit handling of terminology and conversational edge cases.
- **Excel and local JSONL** make the prototype easy to run and inspect. Updates, log access, and data quality remain responsibilities of the machine operator.
- **Optional providers** let reviewers run the same workflows with rules, a local model, or a cloud model. Model availability, latency, and rate limits affect the optional paths.
- **Human escalation** records uncertainty or policy-sensitive requests for review. Tickets are saved locally and await action outside the app.

## Limitations and future development

Session state and rate limits are in memory, and local JSONL files and the ticket tab lack staff authentication and a shared operational queue. Stock is date-sensitive, retrieval depends on lexical overlap, and the privacy and output checks are heuristic. The evaluation fixtures cover known cases from a small dataset.

Possible next steps include measuring retrieval on a held-out query set, comparing lexical and hybrid retrieval, and adding a backend API, durable state, authenticated staff tooling, and monitoring. An operational workflow would also need approved data sources and real inventory, messaging, and ticket integrations.

## Author

**Galang Rakha Ahnanta**

[GitHub](https://github.com/AutoReXz) · [LinkedIn](https://www.linkedin.com/in/galang-rakha) · [Portfolio](https://galangrakha.vercel.app/)

## Disclaimer

SpareParts AI is an independent learning and portfolio prototype inspired by a spare parts support use case at Harfia Construction Machinery. It uses synthetic customer identities, prices, and inventory and was developed independently of HCM’s official customer support, without company endorsement or operational deployment.
