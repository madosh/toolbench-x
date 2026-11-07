"""Statistics behave as METHODOLOGY M4/M5 promise."""

import numpy as np

from harness.stats import Interval, cluster_bootstrap_mean, compare_words, delta_ci, hdr_summary, overhead_words


def _sample(shift: float, n: int = 900, seed: int = 0) -> tuple[np.ndarray, np.ndarray]:
    rng = np.random.default_rng(seed)
    return rng.gamma(4.0, 0.5, n) + 2.0 + shift, np.repeat([0, 1, 2], n // 3)


def test_identical_distributions_read_no_measurable_overhead() -> None:
    a, ra = _sample(0.0, seed=1)
    b, rb = _sample(0.0, seed=2)
    ci = delta_ci(a, ra, b, rb, 50, b=500)
    assert ci.contains_zero()
    assert overhead_words(ci) == "no measurable overhead"


def test_a_real_shift_is_detected_with_the_right_sign() -> None:
    a, ra = _sample(1.0, seed=1)
    b, rb = _sample(0.0, seed=2)
    ci = delta_ci(a, ra, b, rb, 50, b=500)
    assert 0.8 < ci.point < 1.2 and ci.lo > 0
    assert overhead_words(ci) == "measurable overhead"


def test_bootstrap_is_reproducible() -> None:
    a, ra = _sample(0.3)
    b, rb = _sample(0.0, seed=3)
    assert delta_ci(a, ra, b, rb, 95, b=300) == delta_ci(a, ra, b, rb, 95, b=300)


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
