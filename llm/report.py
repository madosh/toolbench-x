"""RQ3 section: accuracy per arm with task-clustered CIs and a failure taxonomy."""

from collections import Counter, defaultdict
from itertools import combinations
from typing import Any

import numpy as np

from harness.stats import cluster_bootstrap_mean, compare_words
from llm.scorer import OUTCOMES


def _table(header: list[str], rows: list[list[str]]) -> str:
    lines = ["| " + " | ".join(header) + " |", "|" + "|".join("---" for _ in header) + "|"]
    return "\n".join(lines + ["| " + " | ".join(r) + " |" for r in rows])


def rq3_markdown(rows: list[dict[str, Any]]) -> str:
    by_arm: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        by_arm[r["arm"]].append(r)
    models = sorted({r["model"] for r in rows})
    synthetic = any(r.get("synthetic") for r in rows)
    cis = {}
    acc_rows = []
    for arm, rs in sorted(by_arm.items()):
        values = np.array([1.0 if r["outcome"] == "correct" else 0.0 for r in rs])
        ci = cluster_bootstrap_mean(values, np.array([r["task_id"] for r in rs]))
        cis[arm] = ci
        cost = sum(r["cost_usd"] or 0.0 for r in rs)
        acc_rows.append(
            [
                arm,
                f"{ci.point:.1%}",
                f"[{ci.lo:.1%}, {ci.hi:.1%}]",
                str(len(rs)),
                f"{np.mean([r['input_tokens'] for r in rs]):,.0f}",
                f"{np.mean([r['output_tokens'] for r in rs]):,.0f}",
                f"${cost:.2f}",
            ]
        )
    comparisons = [f"- {compare_words(a, cis[a], b, cis[b])}" for a, b in combinations(sorted(cis), 2)]

    cat_rows = []
    categories = sorted({r["category"] for r in rows})
    for cat in categories:
        cells = []
        for arm in sorted(by_arm):
            rs = [r for r in by_arm[arm] if r["category"] == cat]
            cells.append(f"{sum(r['outcome'] == 'correct' for r in rs)}/{len(rs)}")
        cat_rows.append([cat, *cells])

    tax_rows = []
    for arm, rs in sorted(by_arm.items()):
        counts = Counter(r["outcome"] for r in rs)
        tax_rows.append([arm, *[str(counts.get(o, 0)) for o in OUTCOMES]])

    head = ["## RQ3 — Selection accuracy", ""]
    if synthetic:
        head += ["> **Synthetic fixture data — tests the scoring pipeline, not a result.**", ""]
    head += [
        f"Model(s): {', '.join(models)}. Each task ran once per seed (repeat) per arm; CIs resample whole "
        "tasks (cluster bootstrap), so repeats are not treated as independent. Overlapping CIs read "
        "*no measurable difference*.",
        "",
        _table(["arm", "accuracy", "95% CI", "episodes", "mean input tokens", "mean output tokens", "cost"], acc_rows),
        "",
        *comparisons,
        "",
        "Per category (correct / episodes):",
        "",
        _table(["category", *sorted(by_arm)], cat_rows),
        "",
        "Failure taxonomy:",
        "",
        _table(["arm", *OUTCOMES], tax_rows),
        "",
    ]
    return "\n".join(head)
