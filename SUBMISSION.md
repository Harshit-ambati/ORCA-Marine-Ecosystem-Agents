# ORCA university project: methods and demonstration

## Objective

Evaluate whether specialist collaboration plus critique can make an LLM's marine heat-stress report better grounded than a single LLM answer on identical evidence. This prototype focuses on coral thermal stress; it does not diagnose coral health.

## Architecture

```mermaid
flowchart TD
  C[Coordinator] --> O[Ocean Data Agent]
  C --> B[Biodiversity Agent]
  C --> S[Provenance Agent]
  O --> R[Reasoning Agent]
  B --> R
  S --> R
  R --> K[Critic Agent]
  K -->|approve| P[Report Agent]
  K -->|challenge| V[One revision or verified fallback]
  V --> P
```

FastAPI handles source selection, upload, and report requests; the frontend is plain HTML, CSS, and JavaScript. LangGraph holds investigation state and uses conditional edges to route a question to assigned specialists, handle a provenance follow-up, and choose between publishing or one revision after critique. Specialist measurements are deterministic. With LLM mode, a bounded coordinator selects tasks, individual specialists select from verified claims, and separate LLM turns generate the proposal and independent critique. An ocean measurement check is always required for the heat-stress category. The final report includes assignments, evidence IDs, an agent trace, limitations, time, and token counts. The provenance role checks supplied records and cannot authenticate an external dataset independently.

## Data and reproducibility

- Synthetic example: `data/sample.csv`, with explicit positive, negative, and missing observations.
- Real example: `data/florida_keys_2023_excerpt.txt`, 10–21 August 2023, transcribed from NOAA Coral Reef Watch's [Florida Keys Regional Virtual Station archive](https://coralreefwatch.noaa.gov/product/vs/data/florida_keys.txt). The parser checks the archive header and column order. Test assertions reproduce DHW 18.3257 °C-weeks and seven-day maximum alert code 6 for 15 August.
- Live import uses a fixed official URL per station and filters the selected window. Bundled station excerpts support offline reproduction.
- The Cheeca Rocks fixture pairs dated AOML field observations with 5 km satellite data for the same reef and dates. Related cases include a second season and a different NOAA station. See [data provenance](data/README.md).
- The separate NOAA evaluation fixture contains 24 additional daily records. Its cases cover low, moderate, and high heat stress, plus a date range outside the fixture.
- Missing observation means no record in the selected dataset, not that no bleaching happened. Satellite measurements and direct observations must not be conflated.

## Evaluation protocol

Run these commands from the repository root:

```bash
python -m evaluation.run --check
python -m evaluation.run --suite noaa --check
python -m evaluation.run --suite reefs --check
python -m evaluation.run --suite guardrails --check
```

The baseline passed 20/20 cases across synthetic reefs and the August NOAA excerpt. The separate NOAA suite passed 8/8 cases against reference measurements, dates, row counts, and alert codes from the archive. The guardrail suite passed 11/11 simulated response scenarios using the real August measurements. Those scenarios exercise the same LangGraph path used by LLM mode, including claim validation, one revision, fallback, and removal of unverified draft text from the report. These suites use zero live LLM calls.

With a valid server-side `GEMINI_API_KEY` and `ORCA_PROVIDER=gemini` (or `OPENAI_API_KEY` and `ORCA_PROVIDER=openai`), run `python -m evaluation.run --llm` and `python -m evaluation.run --single-agent` on the same cases. Record model version, run date, latency, token counts, and outputs before drawing comparative conclusions. The single-agent baseline receives the same evidence records but no specialist allowed-claims list or critic. Current case annotations and automatic claim checks are insufficient to score all nuanced prose; manually inspect summaries using a rubric for factual support, uncertainty, and unsupported causal statements. A larger independently annotated set is needed for a research-grade comparison.

## Demo script (three minutes)

The evaluation files retain answers and evidence links for review. Claim support checks exact evidence-linked findings, while completeness penalizes missing claims. Review paraphrases and claims manually when comparing live LLM modes.

1. Start the server from the README and show the synthetic example. Explain the specialist and critic roles and inspect the evidence IDs.
2. Load the offline NOAA Florida Keys example. Select 10–21 August 2023. Show the peak DHW, NOAA alert code, source URL, and the missing direct bleaching observations.
3. Explain that “high” is ORCA's teaching category, distinct from NOAA's alert code. Show the agent trace and metrics.
4. Show the NOAA evaluation output and a guardrail scenario. Explain which reference records were checked and how the report handles an unsupported draft.

## Limits and next research work

The NOAA datasets are historical, and matched field observations are limited to two positive Cheeca Rocks records. The evaluation measures evidence handling and consistency with the project's teaching thresholds. The published report uses verified templates and source-linked findings. A broader set of independent field labels and live LLM runs are needed for ecological validation and a provider-backed performance comparison.
