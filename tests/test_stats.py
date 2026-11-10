"""Statistics behave as METHODOLOGY M4/M5 promise."""

import numpy as np

from harness.stats import (
    Interval,
    cluster_bootstrap_mean,
    compare_words,
    delta_ci,
    hdr_summary,
    overhead_words,
    round_deltas,
    t_critical_95,
)

ROUNDS = 10
PER_ROUND = 200


def _sample(shift: float, seed: int, drift: float = 0.0) -> tuple[np.ndarray, np.ndarray]:
    """Gamma-shaped latencies in `ROUNDS` rounds; `drift` is the sd of a per-round offset."""
    rng = np.random.default_rng(seed)
    offsets = np.repeat(rng.normal(0.0, drift, ROUNDS), PER_ROUND) if drift else 0.0
    values = rng.gamma(4.0, 0.5, ROUNDS * PER_ROUND) + 2.0 + shift + offsets
    return values, np.repeat(np.arange(ROUNDS), PER_ROUND)


def test_identical_distributions_read_no_measurable_overhead() -> None:
    a, ra = _sample(0.0, seed=1)
    b, rb = _sample(0.0, seed=2)
    ci = delta_ci(a, ra, b, rb, 50)
    assert ci.contains_zero()
    assert overhead_words(ci) == "no measurable overhead"


def test_a_real_shift_is_detected_with_the_right_sign() -> None:
    a, ra = _sample(1.0, seed=1)
    b, rb = _sample(0.0, seed=2)
    ci = delta_ci(a, ra, b, rb, 50)
    assert 0.8 < ci.point < 1.2 and ci.lo > 0
    assert overhead_words(ci) == "measurable overhead"


def test_interval_is_deterministic() -> None:
    a, ra = _sample(0.3, seed=0)
    b, rb = _sample(0.0, seed=3)
    assert delta_ci(a, ra, b, rb, 95) == delta_ci(a, ra, b, rb, 95)


def test_point_is_the_mean_of_per_round_deltas() -> None:
    a, ra = _sample(0.5, seed=4, drift=0.2)
    b, rb = _sample(0.0, seed=5, drift=0.2)
    deltas = round_deltas(a, ra, b, rb, 50)
    assert deltas.size == ROUNDS
    assert delta_ci(a, ra, b, rb, 50).point == float(deltas.mean())


def test_interval_spans_round_to_round_drift() -> None:
    """Regression: resampling single calls gave intervals ~10x narrower than the spread between rounds."""
    a, ra = _sample(0.0, seed=6, drift=0.3)
    b, rb = _sample(0.0, seed=7, drift=0.3)
    ci = delta_ci(a, ra, b, rb, 50)
    assert ci.hi - ci.lo > 0.3


def test_interval_covers_the_true_delta_when_rounds_drift() -> None:
    true_delta, runs, covered = 0.25, 300, 0
    for i in range(runs):
        a, ra = _sample(true_delta, seed=1000 + 2 * i, drift=0.2)
        b, rb = _sample(0.0, seed=1001 + 2 * i, drift=0.2)
        ci = delta_ci(a, ra, b, rb, 50)
        covered += ci.lo <= true_delta <= ci.hi
    assert covered / runs >= 0.90


def test_one_round_gives_no_interval() -> None:
    a, b, r = np.array([3.0, 3.2, 3.1]), np.array([2.0, 2.2, 2.1]), np.zeros(3, dtype=int)
    ci = delta_ci(a, r, b, r, 50)
    assert ci.contains_zero() and overhead_words(ci) == "no measurable overhead"


def test_t_critical_values() -> None:
    assert t_critical_95(2) == 4.303 and t_critical_95(9) == 2.262
    assert 2.039 < t_critical_95(31) < 2.041  # continues smoothly past the table (exact: 2.0395)
    assert abs(t_critical_95(10_000) - 1.960) < 0.001


def test_overlapping_intervals_are_never_ranked() -> None:
    assert compare_words("A1", Interval(1.0, 0.5, 1.5), "A4", Interval(1.2, 1.4, 1.6)).endswith(
        "no measurable difference"
    )
    assert compare_words("A1", Interval(1.0, 0.5, 1.2), "A4", Interval(2.0, 1.8, 2.2)) == "A1 lower than A4"


def test_cluster_bootstrap_treats_repeats_as_one_cluster() -> None:
    values = np.array([1.0, 1.0, 1.0, 0.0, 0.0, 0.0])
    clusters = np.array(["t1", "t1", "t1", "t2", "t2", "t2"])
    ci = cluster_bootstrap_mean(values, clusters, b=400)
    assert ci.point == 0.5
    assert ci.lo == 0.0 and ci.hi == 1.0  # only two independent tasks: the CI must be wide


def test_hdr_summary_percentiles() -> None:
    ns = np.arange(1, 1001) * 1_000_000  # 1..1000 ms
    s = hdr_summary(ns)
    assert s.n == 1000
    assert abs(s.p50_ms - 500) < 1 and abs(s.p99_ms - 990) < 2 and abs(s.max_ms - 1000) < 2


def test_tree_rss_includes_children() -> None:
    import subprocess
    import sys

    import psutil

    from harness.rss import tree_rss

    me = psutil.Process()
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(5)"])
    try:
        psutil.Process(child.pid).memory_info()
        assert tree_rss(me) > me.memory_info().rss
    finally:
        child.kill()
        child.wait()
