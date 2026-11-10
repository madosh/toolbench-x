# toolbench-x — every target is one `uv run ...` line, so it also works without make.
PROFILE ?= local
RUN ?=
UV ?= uv run

.PHONY: install test lint format bench smoke bench-llm replay report all

install:            ## create the venv, install pinned deps, cache the o200k tokenizer (network once)
	uv sync --dev
	$(UV) python -c "from harness.tokens import o200k; o200k()"

test:               ## offline: localhost only, no API keys
	$(UV) pytest

lint:
	$(UV) ruff check .
	$(UV) ruff format --check .

format:
	$(UV) ruff format .

bench:              ## full run: make bench PROFILE=local | netem | netem-remote
	$(UV) python -m harness.bench --profile $(PROFILE)

smoke:              ## ~2 minute pipeline check; results land in .smoke/ (never reported)
	$(UV) python -m harness.bench --profile smoke --results .smoke

bench-llm:          ## RQ3, opt-in: needs ANTHROPIC_API_KEY in the environment (see .env.example); spends money
	$(UV) python -m llm.run

replay:             ## RQ3 scoring on the committed synthetic fixtures, offline
	$(UV) python -m llm.run --replay tests/fixtures/llm/episodes.jsonl --out .replay

report:             ## regenerate REPORT.md + charts: make report RUN=results/<run_id>
	$(UV) python -m report $(RUN)

all: lint test
