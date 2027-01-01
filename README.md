# effort-cost-audit

## The problem

![effort-cost-audit web version auditing the demo rows, with dominated settings highlighted and total waste shown. Demo data only.](docs/demo-audit.png)

LLM reasoning-effort settings (low, medium, high, max) can differ widely in cost while scoring the same. In public reporting from 31 December 2026, Grok 5 scored 60 on the Artificial Analysis Intelligence Index at both high effort ($2.98 per task) and max effort ($6.97 per task).

If your own evals show that pattern, you are paying for effort that buys nothing measurable. This tool finds those settings.

## What it does

* Flags **dominated** rows: another row scores at least as high and costs no more per task, and is strictly better on at least one of the two.
* Names the cheapest row that dominates each one (cost ties go to the higher score).
* Computes **waste** as `(cost - dominator cost) * tasks`, per row and in total.
* With `--min-score`, recommends the cheapest row that meets the threshold.

Rows are compared across all models and efforts in the file. To ask only whether a higher effort is worth it for one model, put only that model's rows in the file.

Python 3 standard library only. No dependencies.

## CLI usage

```
python3 effort_cost_audit.py examples/grok5-effort.csv --min-score 60
```

```
Model            Effort      Score  Cost/task  Tasks  Status     Dominated by                Waste
---------------  ----------  -----  ---------  -----  ---------  ----------------------  ---------
Grok 5           high           60      $2.98  1,000  DOMINATED  Claude Opus 5.6 (high)    $780.00
Grok 5           max            60      $6.97  1,000  DOMINATED  Claude Opus 5.6 (high)  $4,770.00
Claude Opus 5.6  high           61      $2.20  1,000  ok         -                               -
GPT-6.3 Astra    extra-high     59      $3.39  1,000  DOMINATED  Claude Opus 5.6 (high)  $1,190.00
Gemini 4 Neon    extra-high     59     $10.79  1,000  DOMINATED  Claude Opus 5.6 (high)  $8,590.00

Dominated rows: 4 of 5
Total waste: $15,330.00
Cheapest with score >= 60: Claude Opus 5.6 (high), score 61, $2.20 per task
```

With only the two Grok 5 rows, max is dominated by high, and the waste is $3,990.00 per 1,000 tasks.

Other options:

* `--json` prints the report as JSON.
* `--format csv|json` overrides detection by file extension.
* Use `-` as the file name to read from standard input.

Exit code is 0 when the audit runs (whether or not it finds dominated rows) and 2 for bad input or arguments.

## Web usage

Open `index.html` in a browser. Edit the prefilled demo rows or paste your own CSV, set an optional minimum score, and click **Audit**. It is a single file that makes no network requests. It accepts CSV only.

## Input format

CSV with a header row:

```
model,effort,score,cost_per_task,tasks
Grok 5,high,60,2.98,1000
```

JSON is a list of objects with the same keys:

```json
[{"model": "Grok 5", "effort": "high", "score": 60, "cost_per_task": 2.98, "tasks": 1000}]
```

| Field | Required | Rule |
|---|---|---|
| `model` | yes | non-empty text |
| `effort` | yes | non-empty text |
| `score` | yes | finite number, higher is better |
| `cost_per_task` | yes | finite number, 0 or more, no currency symbol |
| `tasks` | no | whole number, 1 or more; default 1 |

Bad rows stop the run with the line or row number and the reason. Unknown columns are rejected, so a misspelled `tasks` cannot silently default to 1. Each model and effort pair may appear once, so aggregate repeated runs first.

## Limits

* **Score comparability is your responsibility.** Use scores from the same benchmark, version, task set and scoring setup.
* Scores are compared exactly. A 0.1 difference counts, even if it is within run-to-run noise.
* One aggregate score can hide differences on particular task types. Check those before switching.
* Waste is an estimate: what the dominated row's task count would have saved at the dominator's average cost.
* Latency, rate limits, context length and other constraints are not considered.

## Demo data

`examples/grok5-effort.csv` and the rows prefilled in `index.html` are **demo data**: figures as reported in public coverage, not independently verified by this project. The task count of 1,000 is illustrative.

Sources:

* https://www.digitalapplied.com/blog/grok-5-beta-price-benchmarks
* https://explainx.ai/blog/grok-5-beta-ultra-60-intelligence-index-tesla-spacex-benchmarks-claimed-vs-verified-december-2026

## Tests

```
python3 -m unittest -v
```

## License

MIT
