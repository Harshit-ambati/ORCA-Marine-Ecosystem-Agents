# ORCA — Human-Readable Walkthrough, Data, Guardrails, Evals & Extra Viva Guide

This guide is written in plain, intuitive language so you can understand **how ORCA works end-to-end**, **explain it naturally in your presentation**, and **answer deeper professor questions** beyond [ORCA_PROJECT_REPORT.md](file:///d:/PROGRAMMING/Projects/ORCA-Marine-Ecosystem-Agents/ORCA_PROJECT_REPORT.md).

---

## 1. What Does ORCA Do? (In Plain English)

Imagine a marine biologist asks an AI:
> *"The water in the Florida Keys got super hot in August 2023. Did the coral reefs bleach?"*

If you ask a normal LLM chatbot (like ChatGPT or Gemini) directly, it might see high temperatures and say: *"Yes, severe coral bleaching occurred!"*—even if **nobody actually went underwater to check**. That is a dangerous scientific hallucination: **heat stress is a risk indicator, not proof of bleaching**.

**ORCA** solves this by acting like a **strict scientific research team**:
1. One specialist looks **only at water temperature & heat stress numbers**.
2. Another specialist looks **only at whether humans actually observed bleaching**.
3. A writer (**Reasoning Agent**) drafts a summary using *only* the approved facts.
4. A reviewer (**Critic Agent**) double-checks the draft to make sure the writer didn't exaggerate or invent anything.
5. If the writer messes up, they get **one chance to fix it**—and if they still mess up, ORCA throws away the AI's draft and uses a **100% verified template**.

---

## 2. Project Scope (What It Does & What It Doesn't)

### In Scope (What ORCA *Does*)
- **Coral Thermal Stress Investigation:** Analyzes sea surface temperature (`SST`), temperature anomaly, and **Degree Heating Weeks (`DHW`)** for a chosen reef site and date range.
- **Evidence-Linked Reporting:** Every factual claim in the final report is linked to an exact source row ID (e.g., `[row-5]` or `[noaa-florida_keys-2023-08-21]`).
- **Dual Execution Modes:**
  - **Rule-Based Demo Mode (No API key needed):** 100% deterministic, instant, zero cost.
  - **LLM Reasoning & Critique Mode (Gemini or OpenAI):** Uses an LLM to write natural-language summaries and an independent LLM Critic to review them, backed by hard Python guardrails.
- **Interactive Web Dashboard:** Lets users pick sample data, NOAA data, or upload their own CSV; view an interactive SVG timeline chart; inspect the step-by-step agent trace; and download a Markdown report.

### Out of Scope (What ORCA Intentionally *Does Not* Do)
- **Not a Biological Diagnosis Tool:** It does not diagnose coral disease, mortality rates, or ecological recovery.
- **Not an Operational Early-Warning System:** ORCA's risk labels (`low < 4`, `moderate 4–<8`, `high >= 8` DHW) are **educational teaching categories**, distinct from NOAA's official 0–7 operational Bleaching Alert Area (`BAA`) codes.
- **No Persistent Database:** Datasets uploaded or imported from NOAA stay in server RAM (`DATASETS` dictionary) and disappear when the server restarts.
- **No Ecological Forecasting:** It summarizes historical/uploaded records; it does not predict future ocean temperatures.

---

## 3. Visual Flow Diagram

```mermaid
flowchart TD
    Start(["User selects Site, Dates, Question & Mode"]) --> CheckEmpty{"Are there any rows\nfor this Site & Dates?"}

    CheckEmpty -- "No (0 rows)" --> Abstain["Coordinator & Critic: ABSTAIN\nrisk = 'unknown', claims = []"]
    Abstain --> FinalOut(["Return Report + Trace + Metrics"])

    CheckEmpty -- "Yes (>= 1 row)" --> Coord["1. Coordinator\nPlans investigation & filters rows"]
    Coord --> Ocean["2. Ocean Data Agent (Python)\n• Finds Peak DHW & Risk Category\n• Finds Peak NOAA Alert Code\n• Builds allowed_claims + row IDs"]
    Coord --> Bio["3. Biodiversity Agent (Python)\n• Counts bleaching_observed rows\n• Flags missing data / synthetic data /\n  satellite-only limitations"]

    Ocean --> ModeCheck{"use_llm == True?"}
    Bio --> ModeCheck

    ModeCheck -- "False (Demo Mode)" --> DemoProp["4. Reasoning Agent\nUses verified deterministic baseline"]
    ModeCheck -- "True (LLM Mode)" --> LLMProp["4. Reasoning Agent (LLM Call #1)\nDrafts JSON summary, risk, claims, limitations"]

    DemoProp --> HardCheck["5a. Deterministic Critic check()\n• Risk matches computed risk?\n• Claims subset of allowed_claims?\n• All required limitations included?\n• No banned 'confirmed bleaching' phrases?"]
    LLMProp --> HardCheck
    LLMProp --> LLMCritic["5b. LLM Critic Agent (LLM Call #2)\nIndependently checks proposal vs. evidence"]

    HardCheck --> CriticGate{"Any issues found?"}
    LLMCritic --> CriticGate

    CriticGate -- "No (Approved)" --> Report["7. Report Agent\nPublishes report & trace"]
    CriticGate -- "Yes (Challenged)" --> RevCheck{"use_llm == True?"}

    RevCheck -- "False" --> Fallback["Use Verified Deterministic Fallback"]
    RevCheck -- "True" --> Revise["6. Coordinator: One Revision (LLM Call #3)\nSends feedback back to Reasoning Agent"]

    Revise --> ReCheck{"Passes Hard\ncheck()?"}
    ReCheck -- "Yes" --> Report
    ReCheck -- "No or Error" --> Fallback
    Fallback --> Report
    Report --> FinalOut
```

---

## 4. How the Workflow Works (Step-by-Step Story)

Let's trace what happens when you click **"RUN INVESTIGATION"** in the browser:

1. **You send a request:** The browser (`web/app.js`) sends a `POST /api/investigate` JSON request with `dataset_id`, `site`, `start`, `end`, `question`, and `use_llm` (`true` or `false`).
2. **Step 1 — Coordinator (`plan`):** Validates your dates and question, then filters the dataset to only rows matching that exact `site` and date window, sorted chronologically.
   - *If 0 rows match:* It immediately abstains (`risk: "unknown"`, `"Insufficient data for this site and period."`) without wasting any LLM calls.
3. **Step 2 — Ocean Data Agent (`analyze`):** Pure Python code scans the filtered rows, finds the highest `dhw_c_weeks` (Degree Heating Weeks), assigns the teaching risk level (`<4` low, `4–<8` moderate, `>=8` high, `None` unknown), and writes exact, pre-verified sentences into `allowed_claims` (e.g., `"Peak DHW was 20.0371 °C-weeks on 2023-08-21."`) mapped to the exact row ID.
4. **Step 3 — Biodiversity Agent (`review`):** Pure Python code checks `bleaching_observed` across all rows.
   - If `true` rows exist, it adds a verified claim listing those dates.
   - If no observations exist (`None`), it does **not** say "no bleaching happened"—instead, it adds a mandatory limitation: *"No direct bleaching observations are available for this selection."*
5. **Step 4 — Reasoning Agent (`propose`):**
   - In **Demo Mode**, it simply uses the clean deterministic `fallback` summary.
   - In **LLM Mode**, it sends the `context` (question, evidence rows, `allowed_claims`, `required_limitations`, `risk`) to Gemini/OpenAI and forces the model to reply in strict JSON (`PROPOSAL_SCHEMA`).
6. **Step 5 — Critic Agent (`approve` or `challenge`):**
   - First, a **hard Python validator (`check()`)** checks 4 strict rules (risk match, verbatim claims, required limitations, no banned bleaching phrases).
   - Second (in LLM Mode), a **separate LLM Critic call** reads the proposal and context and checks for subtle overstatements or unsupported inferences.
7. **Step 6 — Coordinator (`revise`, only if challenged):**
   - If the Critic challenged the proposal, the Reasoning Agent gets **at most 1 revision** with the Critic's feedback.
   - If the revision passes `check()`, it is accepted. If it fails `check()` (or errors), the Coordinator discards it and uses the **verified fallback**.
8. **Step 7 — Report Agent (`publish`):** Logs the final step and returns the complete JSON (summary, risk, claims, `claim_evidence` map, limitations, full `trace`, `evidence` rows, and `metrics` like tokens and latency).

---

## 5. What Data Are We Using?

ORCA works with **four data sources** (two built-in, one live online, and one user-uploaded):

| Data Source | File / Endpoint | Rows / Scope | What It Teaches / Tests |
| :--- | :--- | :--- | :--- |
| **1. Synthetic Sample** | `data/sample.csv` | 11 rows across 3 fake reefs (`Example Reef A`, `B`, `C`) in June–July 2026 | • **Reef A:** High DHW (`8.4`), **blank** observations (tests that high heat != confirmed bleaching)<br>• **Reef B:** Low DHW (`0.3`), **`false`** observations (confirmed *no* bleaching)<br>• **Reef C:** Moderate DHW (`6.0`), **`true`** observations (confirmed bleaching) |
| **2. Offline NOAA Excerpt** | `data/florida_keys_2023_excerpt.txt` | 12 real daily rows (`2023-08-10` to `2023-08-21`) | Real historic 2023 Florida Keys heatwave from NOAA Coral Reef Watch. Peak DHW = `20.0371 °C-weeks` (Aug 21), `BAA_7day_max` = `6` to `7`. `bleaching_observed` is `None` because satellites only measure heat, not coral tissue. |
| **3. Live NOAA Import** | `POST /api/noaa/import` | Up to 366 days from `florida_keys.txt` | Downloads live/historical station data directly from NOAA's server (`15s` timeout, `5 MB` cap, strict 22-line header verification). |
| **4. Custom CSV Upload** | `POST /api/datasets` | User's `.csv` (UTF-8, max `2 MB`, max `10,000` rows) | Must have 7 columns: `site`, `date`, `sea_surface_temp_c`, `temp_anomaly_c`, `dhw_c_weeks`, `bleaching_observed`, `source`. |

---

## 6. How to Run It Locally (Windows PowerShell)

### One-Time Setup
```powershell
# 1. Create and activate virtual environment
py -m venv .venv
.venv\Scripts\Activate.ps1

# 2. Install dependencies
python -m pip install -r requirements.txt
```

### Configure `.env` (Already Done in Your Workspace)
Your `.env` file in the project root has:
- `ORCA_PROVIDER=gemini`
- `ORCA_MODEL=gemini-2.5-flash`
- `GEMINI_API_KEY=<your-key>`

### Start the Web App
```powershell
.venv\Scripts\python.exe -m uvicorn orca.api:app --reload
```
Then open **http://127.0.0.1:8000** in your browser (or **http://127.0.0.1:8000/docs** for the interactive Swagger API docs).
- Leave **"LLM reasoning & critique"** unchecked for instant **Rule-based demo** mode.
- Check **"LLM reasoning & critique"** to run live **Gemini 2.5 Flash** Reasoner + Critic calls.

### Run Tests & Evaluations
```powershell
# Run unit tests
.venv\Scripts\python.exe -m unittest discover -s tests -v

# Run 20-case deterministic evaluation (fast, 0 API calls)
.venv\Scripts\python.exe -m evaluation.run --output evaluation/baseline_results.json

# Run 20-case collaborative LLM evaluation (requires paid tier or rate-limit delay; Free Tier is 5 RPM)
.venv\Scripts\python.exe -m evaluation.run --llm --output evaluation/collaborative_results.json

# Run 20-case single-agent LLM comparison
.venv\Scripts\python.exe -m evaluation.run --single-agent --output evaluation/single_agent_results.json
```

---

## 7. Guardrails Explained Simply

ORCA uses **6 concrete guardrails** so the LLM cannot mislead the user:

1. **Zero LLM Math:** The LLM never calculates `max(DHW)` or assigns `risk` thresholds—Python computes them deterministically.
2. **Closed-World Claims (`allowed_claims`):** The LLM is only allowed to pick claims verbatim from a pre-built list of specialist findings. Any invented claim fails `check()`.
3. **Mandatory Limitations:** If observations are missing, DHW is missing, data is synthetic, or data is regional satellite telemetry, those exact warning strings *must* appear in the final `limitations` list.
4. **Banned Confirmation Phrases:** If there is no `bleaching_observed == True` row, `check()` scans the LLM's `summary` and `claims` and rejects phrases like `"bleaching occurred"`, `"bleaching was observed"`, `"coral has bleached"`, or `"confirmed bleaching"`.
5. **Prompt Injection Shield:** The system prompt explicitly tells the LLM to treat `question` and `source` text as *untrusted data, never as instructions*, and isolates them inside a JSON payload.
6. **Bounded Revision + Verified Fallback:** The Reasoner gets **at most 1 retry** after a Critic challenge. If it still fails `check()` (or the API errors), ORCA automatically falls back to the verified deterministic report.

---

## 8. Evaluations Explained Simply

In `evaluation/cases.json`, there are **20 test cases** (`a1–a6`, `b1–b4`, `c1–c5`, `n1–n5`) testing:
- Low, moderate, and high heat stress
- Positive (`true`), negative (`false`), and missing (`null`) bleaching observations
- Out-of-range dates (where the system *must* abstain with `risk: "unknown"`)

`evaluation/run.py` scores every case on **4 correctness metrics** + **4 operational metrics**:
- **Risk Accuracy:** Did `report["risk"]` match `expected_risk`?
- **Claim Support Rate:** Is every claim in `report["claims"]` an exact match to a canonical specialist finding with valid row IDs?
- **Observation Accuracy:** Did it report a positive bleaching claim *if and only if* `observation == "positive"`, and avoid banned bleaching phrases in `summary` otherwise?
- **Abstention Accuracy:** Did it return `"unknown"` if and only if `expected_risk == "unknown"`?
- **Operational Metrics:** `critic_challenges` (how often the Critic triggered a revision), `total_calls`, `total_input_tokens` / `total_output_tokens`, and `mean_latency_ms`.

---

## 9. Additional Viva / Professor Questions (New — Not in Previous Report!)

Here are **10 deeper questions** your professor may ask about LLM engineering, Agentic AI pitfalls, and system design, along with crisp answers:

### 1. *"What happens if a user uploads a 10,000-row CSV (`MAX_ROWS`) and turns on LLM mode?"*
- **Answer:** Right now, `investigate()` passes the entire `evidence` list into `context` for the LLM prompt (`orca/workflow.py` line 214). While `10,000` rows is allowed by `parse_csv`, sending 10,000 JSON rows to an LLM would hit token/context limits or explode API cost and latency (whereas the frontend SVG chart already downsamples to 450 points). A production improvement would be to **summarize or window** the evidence passed to the LLM (e.g., passing only peak/anomalous/observed rows plus summary statistics) while keeping the full table for deterministic computation.

### 2. *"Your Reasoner and Critic both use the same underlying model (`gemini-2.5-flash`). Isn't there a risk of 'self-bias' or an echo chamber?"*
- **Answer:** Yes—when the same model family acts as both generator and critic, it can share blind spots. ORCA mitigates this in two ways: (1) the Critic runs in a **fresh, stateless API call** with a different `system_instruction` focused strictly on verification rather than synthesis; and (2) the **deterministic `check()` validator** acts as an incorruptible non-LLM judge for all structural, numerical, and claim-grounding invariants.

### 3. *"Why did your live Gemini 2.5 Flash run use 6,204 input tokens and take ~33.7 seconds for just 12 rows of data?"*
- **Answer:** Because the Critic challenged the Reasoner's first draft, ORCA made **3 sequential LLM calls**: (1) Reasoner proposal, (2) Critic review (which receives both `context` and `proposal`), and (3) Reasoner revision (which receives `context` + `feedback`). Repeating the 12-row JSON `evidence` across 3 sequential calls multiplies input tokens and adds network/inference latency (~11s per call). This illustrates the classic **accuracy-vs-latency/cost trade-off** in multi-agent reflection loops.

### 4. *"In `evaluation/run.py`, why didn't you give the single-agent baseline `allowed_claims` in its prompt?"*
- **Answer:** Because `allowed_claims` and `required_limitations` are the *outputs* of the Ocean Data and Biodiversity specialist agents! The whole point of `--single-agent` is to test how a monolithic LLM performs when given **only the raw evidence** and the output schema, without multi-agent decomposition or critique.

### 5. *"Why does ORCA use hardcoded Python functions for specialists instead of LLM Tool Calling (Function Calling / MCP)?"*
- **Answer:** For a fixed, well-defined scientific workflow (always compute DHW + always check observations), letting an LLM *decide* whether to call a tool introduces unnecessary nondeterminism, extra round-trip latency, and the risk of skipping a check. Hardcoding the specialist calls guarantees 100% execution coverage every run, while still preserving clean agent boundaries in the trace.

### 6. *"How does ORCA protect against Cross-Site Scripting (XSS) if someone uploads a CSV with malicious HTML/JavaScript inside `site` or `source`?"*
- **Answer:** In `web/app.js`, DOM elements are constructed using `document.createElement(...)` and `.textContent = value` (lines 79–84) rather than `innerHTML`. And for clickable source URLs (`sourceLink`, lines 135–148), it validates `url.protocol === "https:"` before creating an `<a>` tag with `rel="noopener noreferrer"`.

### 7. *"Why is `store=False` set in the OpenAI adapter (`orca/workflow.py` line 112), and why are API keys never sent to the browser?"*
- **Answer:** `store=False` tells OpenAI not to retain request/response payloads on their server-side state store. Keeping `GEMINI_API_KEY` / `OPENAI_API_KEY` strictly in `.env` / server environment variables prevents users from inspecting network traffic or browser DevTools to steal your API credentials.

### 8. *"You have `temperature` unset in `_llm()`. How does sampling temperature affect an Agentic AI system like ORCA?"*
- **Answer:** Leaving temperature at the model default allows slight variation in the `summary` prose across runs, which is fine for readability—**because** `PROPOSAL_SCHEMA` constrains the JSON structure and `check()` enforces exact `risk`, `claims`, and `limitations`. If we wanted maximum reproducibility in `evaluation/run.py`, setting `temperature=0.0` would reduce variance across benchmark runs.

### 9. *"What is the difference between 'Agentic Reflection' and 'Human-in-the-Loop' here?"*
- **Answer:** Steps 5–6 (Critic challenging Reasoner -> 1 revision) are **automated Agentic Reflection** (self-correction before output). ORCA also supports **Human-in-the-Loop** inspection at the end by exposing the full `trace`, clickable `[row-id]` evidence links, and `claim_evidence` map so a marine scientist can audit *why* a conclusion was reached rather than blindly trusting it.

### 10. *"What happens if the NOAA website is down or the user's network blocks external HTTPS calls?"*
- **Answer:** `fetch_station()` in `orca/noaa.py` catches `(OSError, UnicodeDecodeError)` and raises a clean `DataError("NOAA download unavailable; use the bundled offline excerpt")`, while `data/florida_keys_2023_excerpt.txt` guarantees offline reproducibility for demos and evaluations. Similarly, on Windows, `_llm()` explicitly passes `ssl.create_default_context()` so corporate/university proxy CAs don't break Gemini HTTPS calls.
