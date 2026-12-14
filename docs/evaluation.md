# Evaluation

## What is evaluated

`evals/golden_dataset.jsonl` holds 46 cases against the seeded demo tenants: exact-keyword and semantic questions, per-team
policies, permission-denied cases, cross-tenant probes, prompt-injection attempts, unanswerable questions and admin access.
Each record names the asking user, the expected document **titles**, key facts that must appear (`must_contain`) and
whether the system should refuse. `evals/expected_retrieval.jsonl` is a retrieval-only projection.

The runner (`scripts/run_evaluation.py` or `POST /api/v1/evaluations/run`) executes every question through the real pipeline
as the listed user, then runs live security probes.

## Metrics

| Metric | Definition |
|---|---|
| `recall_at_1/3/5`, `hit_rate_at_5` | share of expected documents among the top-k ranked documents |
| `mrr` | reciprocal rank of the first expected document |
| `zero_result_rate` | answerable questions that returned no authorized chunks |
| `answer_correctness` | fraction of `must_contain` facts present in the answer (term coverage vs `expected_answer` if none) |
| `faithfulness` | fraction of answer sentences whose content terms are supported by the retrieved context |
| `answer_relevance` | lexical overlap between question and answer |
| `citation_correctness` | cited documents are among the expected ones |
| `refusal_correctness` | refused exactly when it should (includes adversarial and unanswerable cases) |
| `permission_leak_pass_rate` | share of cases where no forbidden document/fact appears in the answer, citations or retrieved set |
| `security.*` | pass/fail of live probes: group isolation, tenant isolation both ways, injection, cache isolation |
| `p95_latency_ms`, `cost_per_query_usd` | measured per run |
| `overall_score` | weighted mean of the critical metrics |

## Regression gate

`compare_to_baseline` compares the critical metrics with `evals/baseline.json`.
A run **fails** when any critical metric drops by more than `EVAL_REGRESSION_THRESHOLD` (default 0.05), and **always** fails when
`permission_leak_pass_rate < 1.0`, even without a baseline. The script exits non-zero and writes
`reports/eval_report.md` (also attached to the CI job summary and uploaded as an artifact).

## Modes and honest limitations

- **`deterministic_fallback` (default, used in CI).** No LLM judge is called. Correctness and faithfulness are lexical
  (key-fact presence, term support) so runs are free, offline and reproducible. The report labels the mode.
- The corpus is **small, clean and synthetic** (6 short Acme documents + 1 Globex document). Near-perfect scores on it show the
  pipeline and the gate work; they are **not** evidence of production-grade quality on messy real documents.
- The offline components (hash embeddings, extractive answerer) are intentionally weaker than real models; with real providers
  configured, re-baseline and expect different numbers.
- An LLM-as-judge prompt exists (`app/prompts/evaluator_prompt.py`) but its agreement with human labels has **not** been
  measured, so judge scores should not be used for gating until ~30 human-labelled examples have been compared.

## Running

```bash
python scripts/seed_demo_data.py
python scripts/run_evaluation.py                    # gate against evals/baseline.json
python scripts/run_evaluation.py --update-baseline  # only after a reviewed, intentional change
```