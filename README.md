# ORCA — Marine EcOsystem Reasoning with Collaborative Agents

ORCA is an educational Agentic AI project. It orchestrates specialist agents to investigate coral heat stress, records their evidence and critique, and produces a traceable report. See [WORKPLAN.md](WORKPLAN.md) for milestones and evaluation.

LangGraph routes each question through evidence collection, coordination, specialist nodes, reasoning, critique, and a bounded revision when required. The coordinator assigns ocean-data, biodiversity, and/or provenance work (the ocean measurement check is always required for the heat-stress category). With LLM mode enabled, the coordinator chooses additional tasks, each specialist selects from verified findings, and a specialist may request a provenance follow-up. The offline mode uses deterministic task routing and specialist computations. This is a bounded investigation of coral thermal stress, not a general-purpose oceanographic agent system.

## Run locally (Windows PowerShell)

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m uvicorn orca.api:app --reload
```

Open **http://127.0.0.1:8000**. Choose an example site, dates, and a question. The sample dataset is synthetic. Without an LLM key, the application executes a deterministic, evidence-first **demo workflow**; it is not represented as an LLM run.

Ask about the selected reef's heat stress, bleaching observations, or data coverage. Try “What was the peak DHW?”, “Was bleaching directly observed?”, or “Which dates are missing?”. The app checks for supported topics before starting an investigation or calling a model. If a relevant question is rejected, rephrase it using one of these terms.

For Gemini reasoning and independent critique, paste your key into the project-root `.env` file after `GEMINI_API_KEY=`. Save the file, then restart the server and select **LLM reasoning & critique**. The evaluation command reads the same file. A populated key in `.env` takes priority over a previously set key in PowerShell. `.env` is excluded from Git; `.env.example` shows the format. Keep the key in this file or your server environment, never in the browser UI.

Alternatively, set a server-side key in the PowerShell session that starts the app:

```powershell
$env:ORCA_PROVIDER = "gemini"
$env:GEMINI_API_KEY = Read-Host "Gemini API key"
$env:ORCA_MODEL = "gemini-3.8-flash"
python -m uvicorn orca.api:app --reload
```

The key stays in the server process and is excluded from Git. For the previous OpenAI option, optionally install the OpenAI Python package and set its server-side key:

```powershell
python -m pip install "openai>=2,<3"
$env:OPENAI_API_KEY = "your-key"
$env:ORCA_PROVIDER = "openai"
$env:ORCA_MODEL = "gpt-4o-mini"
python -m uvicorn orca.api:app --reload
```

Then select **Use LLM reasoning and critique**. Model calls may incur API charges. Gemini uses the Google Gen AI SDK's structured JSON output; OpenAI uses the Responses API. A bounded critic reviews generated claims.

## Import data

Upload a UTF-8 CSV under 2 MB with these columns:

| Column | Meaning |
| --- | --- |
| `site` | Site name, consistent across rows |
| `date` | ISO date, `YYYY-MM-DD` |
| `sea_surface_temp_c` | Sea surface temperature in °C; blank allowed |
| `temp_anomaly_c` | Temperature anomaly in °C; blank allowed |
| `dhw_c_weeks` | Nonnegative Degree Heating Weeks in °C-weeks; blank allowed |
| `bleaching_observed` | `true`, `false`, or blank for no observation |
| `source` | Dataset or observation provenance |

The example file is [data/sample.csv](data/sample.csv). Imported datasets and completed reports survive restarts in the local SQLite database. CSV values should be mapped to one consistent geographic site and compatible time period before drawing conclusions.

## API

- `GET /api/datasets/sample` — sites and time range.
- `POST /api/datasets` — multipart upload with field `file`.
- `POST /api/investigate` — JSON body: `dataset_id`, `site`, `start`, `end`, `question`, `use_llm`.
- `POST /api/investigate/stream` - same JSON body; newline-delimited progress events followed by a reviewed report or an error event. The UI uses this endpoint to show completed agent activity without exposing unfinished model drafts.
- `GET /docs` — interactive API documentation.

## Structure

```text
orca/workflow.py   CSV validation, LLM adapters, and investigation entry point
orca/graph.py      LangGraph nodes, conditional routing, state, report assembly
orca/guardrails.py Proposal and evidence validation
orca/api.py        FastAPI routes and static UI delivery
web/               HTML, CSS, JavaScript frontend
data/sample.csv    Explicitly synthetic demonstration records
tests/             Focused workflow and API checks
WORKPLAN.md        Research plan, milestones, and evaluation
```

## Scientific boundaries

The demo DHW categories are a teaching heuristic (`<4` low, `4–<8` moderate, `≥8` high) and do not reproduce a full operational alert system. A DHW signal indicates thermal stress, while a direct observation is needed to say bleaching was observed. The model may suggest explanations but its output is reviewed against the provided evidence. Verify real data provenance, spatial resolution, dates, and thresholds before presenting scientific conclusions.

Useful source starting points: [NOAA Coral Reef Watch products](https://www.coralreefwatch.noaa.gov/product/index.php), [NOAA 5 km methodology](https://www.coralreefwatch.noaa.gov/product/5km/methodology.php), [OBIS data access](https://manual.obis.org/access).

## NOAA data, guardrails, and evaluation

Evaluation records each case's answer and evidence links. Claim support checks whether the findings match verified text and cite the correct records. A separate completeness score detects omitted findings, including empty answers when measurements exist. These exact text checks can penalize a valid paraphrase from the single-agent LLM baseline.

Select **Florida Keys**, **Cheeca Rocks**, or **Southeast Florida** in the NOAA station menu. **NOAA case** loads bundled windows. **Live NOAA** downloads a selected period from the corresponding official station archive. The Cheeca Rocks default window is July 31–August 1, 2023. Its two field records come from dated NOAA AOML observations, and its satellite records come from the [Cheeca Rocks 5 km virtual station](https://www.coralreefwatch.noaa.gov/product/vs_single_pixel_exp/data/AtlanticOcean_Florida_FloridaKeys_CheecaRocks.txt). The field rows and satellite rows use distinct IDs and sources. Refer to [data/README.md](data/README.md) for coverage and provenance.

The API also provides `GET /api/datasets/noaa-offline`, `GET /api/noaa/stations`, and `POST /api/noaa/import` with JSON `station`, `start`, `end`. LLM mode validates the draft structure, computed risk label, evidence-linked findings, and required limitations. The report and activity stream use a verified summary template and exclude free-form draft and critique text. Uploaded source labels stay in the report but are excluded from model prompts. Invalid drafts get one revision attempt before the verified baseline is used. The API returns `guardrail_status` as `passed`, `revised`, `fallback`, or `abstained`. The workflow records latency and token counts reported by the provider.

Run the reproducible evaluation from the repository root:

```powershell
python -m unittest discover -s tests -v
python -m evaluation.run --check --output evaluation/baseline_results.json
python -m evaluation.run --suite noaa --check --output evaluation/noaa_results.json
python -m evaluation.run --suite reefs --check --output evaluation/reef_results.json
python -m evaluation.run --suite guardrails --check --output evaluation/guardrail_results.json
# Optional with GEMINI_API_KEY and google-genai installed:
python -m evaluation.run --suite reefs --llm --output evaluation/collaborative_results.json
python -m evaluation.run --suite reefs --single-agent --output evaluation/single_agent_results.json
```

The NOAA suite uses 24 additional archived Florida Keys records from June 1–5, July 5–18, and September 1–5, 2023. Its eight cases check row count, source attribution, peak DHW, alert code, evidence links, and the handling of missing observations and dates. The guardrail suite injects simulated LLM responses into the actual LangGraph workflow using the August NOAA excerpt. API usage is zero for these reproducible runs.

The baseline and NOAA suites check implementation behavior against annotated records and ORCA's teaching thresholds of `<4`, `4–<8`, and `≥8` DHW. NOAA's operational alerts are reported separately. These results measure reproducibility and evidence handling. Establishing ecological predictive accuracy would require independent field observations and a validation design. See [SUBMISSION.md](SUBMISSION.md) for the demo script.

The reef suite checks a matched field window at Cheeca Rocks, a 2024 window at the same reef, and separate Southeast Florida windows. GitHub Actions runs the reproducible suites against SQLite and PostgreSQL and uploads the JSON results. The optional live commands use the same reef questions as the rule-based run and report fallback counts, input size, token usage, and latency.

## Scientific reference questions

Open **References** to ask about DHW, temperature anomalies, bleaching, recovery, satellite evidence, or NOAA alert codes. The API route is `POST /api/knowledge/ask` with a JSON body containing `question` and optional `use_llm`. It ranks curated summaries of NOAA guidance and published research in [data/marine_references.json](data/marine_references.json) using phrase matches. The optional model selects and orders the retrieved passages. ORCA assembles the answer from those verified passages and attaches each source URL. With AI enabled and a server-side GEMINI_API_KEY, ORCA uses gemini-embedding-001 and cosine similarity when phrase matching finds nothing. It caches the reference vectors in memory and publishes semantic matches after the passage review. If AI is unavailable, phrase matches remain available. Reef investigations continue to use measurement rows and direct observations for their findings.

## Storage and background runs

The server computes findings over all selected records. Each model request receives full-window counts and at most 24 representative rows, including extrema and observation examples. The adapter caps prompt JSON at 24,000 bytes per call. Reports still retain all selected rows and citation IDs.

SQLite is the default at `.orca/orca.sqlite3`. For PostgreSQL, install `requirements-postgres.txt` and set `ORCA_DATABASE_URL` to the same database for all API and worker processes. Keep the database outside the repository. This app is intended for trusted users. Add authentication, access controls, and quotas before exposing it publicly.

For background runs, start `python -m orca.worker` with the same configuration as the API. Select **Run in background** and keep the resulting link to reopen the investigation. The API also supports `POST /api/runs` with the investigation body and `GET /api/runs/{id}` for status and results. An interrupted job expires after 15 minutes and can be submitted again.
