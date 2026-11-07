"""RQ3 runner (opt-in). Live mode calls a model; replay mode re-scores recorded transcripts offline.

python -m llm.run --out results/<run_id>/llm                 # live, needs Anthropic credentials
python -m llm.run --replay tests/fixtures/llm/episodes.jsonl --out /tmp/llm   # offline
"""

import argparse
import asyncio
import hashlib
import json
import random
from dataclasses import asdict
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from llm.providers import DEFAULT_EFFORT, DEFAULT_MODEL, cost_usd
from llm.report import rq3_markdown
from llm.scorer import GOLDEN_PATH, load_golden, score

LLM_ARMS = ("A0", "A1", "A4")
CATALOGUE_SIZE = 40


def score_episodes(episodes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    tasks = {t.id: t for t in load_golden()}
    rows = []
    for ep in episodes:
        task = tasks[ep["task_id"]]
        verdict = score(task, ep["transcript"], ep.get("stop_reason", ""), ep.get("error", ""))
        rows.append(
            {
                "task_id": ep["task_id"],
                "category": task.category,
                "arm": ep["arm"],
                "seed": ep["seed"],
                "model": ep["model"],
                "outcome": verdict.outcome,
                "detail": verdict.detail,
                "n_calls": len(verdict.calls),
                "turns": ep.get("turns", 0),
                "input_tokens": ep.get("input_tokens", 0),
                "output_tokens": ep.get("output_tokens", 0),
                "cost_usd": cost_usd(ep["model"], ep.get("input_tokens", 0), ep.get("output_tokens", 0)),
                "synthetic": bool(ep.get("synthetic", False)),
            }
        )
    return rows


def write_outputs(out: Path, episodes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows = score_episodes(episodes)
    out.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.Table.from_pylist(rows), out / "episodes.parquet")
    (out / "REPORT.md").write_text(rq3_markdown(rows), encoding="utf-8")
    return rows


FAIL_FAST_AFTER = 3  # consecutive errored episodes at the start: credentials or request shape are wrong


async def _live(
    out: Path,
    model: str,
    effort: str,
    seeds: int,
    arms: tuple[str, ...],
    order_seed: int,
    task_ids: frozenset[str] | None = None,
) -> list[dict[str, Any]]:
    from arms.registry import make_arm
    from harness.lab import Lab
    from llm.agent import run_episode
    from llm.providers import AnthropicProvider

    provider = AnthropicProvider(model=model, effort=effort)
    tasks = [t for t in load_golden() if task_ids is None or t.id in task_ids]
    episodes: list[dict[str, Any]] = []
    log = (out / "episodes.jsonl").open("a", encoding="utf-8")
    with Lab(out, size=CATALOGUE_SIZE) as lab:
        lab.set_controls(payload="small")
        live = {name: make_arm(name, lab.endpoints) for name in arms}
        for arm in live.values():
            await arm.setup()
        try:
            surfaces = {name: (await arm.surface()).model_tools for name, arm in live.items()}
            plan = [(t, s, a) for t in tasks for s in range(seeds) for a in arms]
            random.Random(order_seed).shuffle(plan)  # interleave arms (M6) for the LLM run too
            for i, (task, seed, arm_name) in enumerate(plan, 1):
                ep = await run_episode(provider, live[arm_name], surfaces[arm_name], task, seed)
                record = asdict(ep)
                log.write(json.dumps(record) + "\n")
                log.flush()
                episodes.append(record)
                print(
                    f"[{i}/{len(plan)}] {task.id} {arm_name} seed={seed} stop={ep.stop_reason} {ep.error}", flush=True
                )
                if i == FAIL_FAST_AFTER and all(e["error"] for e in episodes):
                    raise SystemExit(f"first {FAIL_FAST_AFTER} episodes all failed, stopping: {ep.error}")
        finally:
            for arm in reversed(list(live.values())):
                await arm.teardown()
    log.close()
    return episodes


def main() -> None:
    parser = argparse.ArgumentParser(description="toolbench-x RQ3 selection-accuracy run")
    parser.add_argument("--out", type=Path, help="default: results/<run_id>-llm/llm (or a bench run's llm/ dir)")
    parser.add_argument("--replay", type=Path, help="episodes.jsonl to re-score offline (no model calls)")
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--effort", default=DEFAULT_EFFORT)
    parser.add_argument("--seeds", type=int, default=3)
    parser.add_argument("--arms", default=",".join(LLM_ARMS))
    parser.add_argument("--order-seed", type=int, default=20261107)
    parser.add_argument("--tasks", help="comma list of task ids, e.g. s01 for a one-task smoke test")
    a = parser.parse_args()
    task_ids = frozenset(a.tasks.split(",")) if a.tasks else None
    if a.out is None:
        from harness.meta import run_id

        a.out = Path(__file__).resolve().parent.parent / "results" / run_id("llm") / "llm"
    a.out.mkdir(parents=True, exist_ok=True)
    if a.replay:
        episodes = [json.loads(line) for line in a.replay.read_text(encoding="utf-8").splitlines() if line.strip()]
    else:
        meta = {
            "model": a.model,
            "effort": a.effort,
            "seeds": a.seeds,
            "arms": a.arms.split(","),
            "catalogue_size": CATALOGUE_SIZE,
            "golden_sha256": hashlib.sha256(GOLDEN_PATH.read_bytes()).hexdigest(),
            "sampling": "provider default (current models reject temperature); seed = repeat index",
            "tasks": sorted(task_ids) if task_ids else "all",
        }
        (a.out / "llm_meta.json").write_text(json.dumps(meta, indent=2))
        arms = tuple(a.arms.split(","))
        episodes = asyncio.run(_live(a.out, a.model, a.effort, a.seeds, arms, a.order_seed, task_ids))
    rows = write_outputs(a.out, episodes)
    print(f"scored {len(rows)} episodes -> {a.out / 'REPORT.md'}")


if __name__ == "__main__":
    main()
