# Contributing to toolbench-x

Read [SPEC.md](SPEC.md) first (what to build), then [METHODOLOGY.md](METHODOLOGY.md) (how
numbers are made) and [ARMS.md](ARMS.md) (exact per-arm configuration). This file is about
*how to work here*, for human and AI-assisted contributors alike. Contributions are accepted
under the project's [Apache-2.0 licence](LICENSE).

## The one thing that matters

**Measurement integrity beats features.** A change that makes one arm faster by giving it
tuning the others don't get, that lets a benchmark run without the conformance gate, or that
puts a hand-edited number in a report is wrong, even if everything else about it is good.

## Hard rules

1. **Offline tests.** `make test` needs no API key and no network beyond localhost. Live LLM
   calls happen only behind `make bench-llm`. If a test needs a key, the test is wrong. Keys
   never go in the repo: read them from the environment (`.env` is git-ignored; `.env.example`
   shows the one variable).
2. **Conformance gates measurement.** Never add a code path that measures an arm that has not
   passed `harness.conformance` in the same run.
3. **Equal treatment.** Every arm runs library defaults. Any non-default setting goes into
   METHODOLOGY.md "Configuration per arm" with a reason, in the same commit.
4. **One catalogue.** Tool names, descriptions and schemas come only from
   `backend/catalogue.py`. No arm hand-writes its own tool definitions.
5. **Deterministic stays deterministic.** No clocks, randomness or I/O in
   `backend/catalogue.py`, `backend/generator.py`, `backend/payloads.py`, `policy/engine.py`,
   `harness/stats.py`, `llm/scorer.py`. RNGs take explicit seeds.
6. **Raw data first.** Reports are generated from parquet only. Never edit `REPORT.md` or a
   chart by hand; change the generator.
7. **Same policy, same function.** A5 and A6 both call `policy.engine.decide` on the same
   `policy.yaml`. `tests/test_policy_parity.py` must stay green.
8. **Typed and small.** Full type hints, one job per function, `ruff` clean.

## Everyday commands

```bash
make install            # uv sync (needs network once)
make test               # offline, localhost only
make lint               # ruff check + format check
make bench PROFILE=local
make bench PROFILE=netem          # 20 ms in front of the backend
make bench PROFILE=netem-remote   # 20 ms in front of each client's first hop
make smoke              # 2-minute pipeline check (what CI runs)
make bench-llm          # RQ3, needs Anthropic credentials; costs money
make replay             # RQ3 scoring on the committed synthetic fixtures, offline
make report RUN=results/<run_id>
```

No `make` (e.g. Windows)? Each target is one `uv run ...` line; see the Makefile.

## When you change something

- New arm → implement `arms.base.Arm`, add it to `arms.registry`, pass conformance, document
  it in ARMS.md.
- New knob → safe default, recorded in `meta.json`, documented in METHODOLOGY.md if it
  changes any arm's behaviour.
- New statistic → computed in `harness/stats.py` from raw data, covered by a test.
- Touching the policy → update `policy.yaml`, re-run the parity test.

## Conventions

- Python ≥ 3.12, `from __future__ import annotations` not needed; use built-in generics.
- Frozen dataclasses or Pydantic v2 models for data passed between modules.
- Async code uses `asyncio`; time is `time.perf_counter_ns()` in the hot path.
- Prefer pure functions; pass dependencies in rather than importing singletons.
