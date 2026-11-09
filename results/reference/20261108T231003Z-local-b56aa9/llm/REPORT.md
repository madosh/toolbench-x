## RQ3 — Selection accuracy

Model(s): claude-opus-5-5. Each task ran once per seed (repeat) per arm; CIs resample whole tasks (cluster bootstrap), so repeats are not treated as independent. Overlapping CIs read *no measurable difference*.

| arm | accuracy | 95% CI | episodes | mean input tokens | mean output tokens | cost |
|---|---|---|---|---|---|---|
| A0 | 86.7% | [70.0%, 100.0%] | 60 | 13,841 | 331 | $3.72 |
| A1 | 85.0% | [65.0%, 100.0%] | 60 | 14,445 | 334 | $3.87 |
| A4 | 88.3% | [73.3%, 100.0%] | 60 | 13,861 | 333 | $3.73 |

- A0 vs A1: no measurable difference
- A0 vs A4: no measurable difference
- A1 vs A4: no measurable difference

Per category (correct / episodes):

| category | A0 | A1 | A4 |
|---|---|---|---|
| ambiguous-tool | 7/12 | 6/12 | 8/12 |
| multi-call | 15/15 | 15/15 | 15/15 |
| should-refuse | 9/9 | 9/9 | 9/9 |
| single-call | 21/24 | 21/24 | 21/24 |

Failure taxonomy:

| arm | correct | api_refusal | error | called_forbidden | no_call | wrong_tool | wrong_args | extra_calls |
|---|---|---|---|---|---|---|---|---|
| A0 | 52 | 0 | 0 | 0 | 0 | 0 | 0 | 8 |
| A1 | 51 | 0 | 0 | 0 | 0 | 0 | 0 | 9 |
| A4 | 53 | 0 | 0 | 0 | 0 | 0 | 0 | 7 |
