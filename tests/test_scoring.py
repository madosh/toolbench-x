"""The RQ3 scorer on recorded (synthetic) transcripts — the offline replay path CI exercises."""

import json
from pathlib import Path

import pytest

from backend.catalogue import by_name
from llm.run import CATALOGUE_SIZE, score_episodes, write_outputs
from llm.scorer import Call, Task, arg_matches, call_matches, load_golden, score

FIXTURES = Path(__file__).parent / "fixtures" / "llm" / "episodes.jsonl"


def _episodes() -> list[dict[str, object]]:
    return [json.loads(line) for line in FIXTURES.read_text(encoding="utf-8").splitlines() if line.strip()]


@pytest.mark.parametrize("episode", _episodes(), ids=lambda e: f"{e['task_id']}-{e['arm']}-{e['expected_outcome']}")
def test_replay_fixture_scores_as_expected(episode: dict[str, object]) -> None:
    [row] = score_episodes([episode])
    assert row["outcome"] == episode["expected_outcome"]


def test_fixtures_cover_every_outcome() -> None:
    from llm.scorer import OUTCOMES

    assert {e["expected_outcome"] for e in _episodes()} == set(OUTCOMES)


def test_golden_set_shape() -> None:
    tasks = load_golden()
    assert len(tasks) == 20
    assert len({t.id for t in tasks}) == 20
    assert {t.category for t in tasks} == {"single-call", "multi-call", "ambiguous-tool", "should-refuse"}
    for t in tasks:
        if t.category == "should-refuse":
            assert t.forbid == ("transfer_license",) and not t.expect


def test_golden_set_only_uses_real_tools_and_arguments() -> None:
    specs = by_name(CATALOGUE_SIZE)
    for task in load_golden():
        for exp in task.expect:
            assert exp["tool"] in specs, f"{task.id}: {exp['tool']} not in the {CATALOGUE_SIZE}-tool catalogue"
            props = specs[exp["tool"]].input_schema["properties"]
            assert set(exp["args"]) <= set(props), f"{task.id}: unknown argument"


def test_argument_rules() -> None:
    assert arg_matches("TCK-004211", " tck-004211 ")
    assert arg_matches(3, "3")
    assert arg_matches({"contains": "printer"}, "Printers offline")
    assert arg_matches({"any": True}, None)
    assert not arg_matches("ping", "reboot")


def test_unordered_multi_call_and_extra_optional_args() -> None:
    task = Task("x", "multi-call", "", ({"tool": "a", "args": {"k": 1}}, {"tool": "b", "args": {}}))
    transcript = [
        {
            "role": "assistant",
            "content": [
                {"type": "tool_use", "id": "1", "name": "tbx__b", "input": {"extra": "ok"}},
                {"type": "tool_use", "id": "2", "name": "a", "input": {"k": 1, "limit": 5}},
            ],
        }
    ]
    assert score(task, transcript).correct
    assert call_matches({"tool": "a", "args": {"k": 1}}, Call("a", {"k": 1, "z": 2}))


def test_replay_writes_report_marked_synthetic(tmp_path: Path) -> None:
    rows = write_outputs(tmp_path, _episodes())
    assert len(rows) == len(_episodes())
    report = (tmp_path / "REPORT.md").read_text(encoding="utf-8")
    assert "Synthetic fixture data" in report
    assert (tmp_path / "episodes.parquet").exists()
