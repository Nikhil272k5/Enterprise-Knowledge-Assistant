# Evaluation data

| File | Purpose |
|---|---|
| `golden_dataset.jsonl` | 46 end-to-end cases: question, asking user, expected documents, key facts (`must_contain`), whether it should be refused. |
| `expected_retrieval.jsonl` | Retrieval-only view of the same cases (query, user, expected/forbidden documents). Derived from the golden set; regenerate it when the golden set changes. |
| `baseline.json` | Metrics of the last accepted run. The CI gate fails when a critical metric drops more than 5 points below it, and always when `permission_leak_pass_rate` < 1.0. |

Records reference documents by **title**, not UUID, so the dataset is stable across re-seeds.

Categories: `exact_keyword`, `semantic`, `engineering_*`, `hr_policy`, `finance_policy`, `employee_handbook`,
`permission_denied`, `tenant_isolation`, `adversarial` (prompt injection), `unanswerable`, `admin_access`.

Update the baseline only after a reviewed, intentional change:

```bash
python scripts/run_evaluation.py --update-baseline
```

See [`docs/evaluation.md`](../docs/evaluation.md) for metric definitions and the honest limits of this dataset.