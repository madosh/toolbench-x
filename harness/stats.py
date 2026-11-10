"""Statistics on raw latencies: HDR summaries, per-round delta CIs, comparison wording. Pure."""

from dataclasses import dataclass

import numpy as np
from hdrh.histogram import HdrHistogram

HDR_MIN_US = 1
HDR_MAX_US = 60_000_000
HDR_SIG_DIGITS = 3
BOOTSTRAP_RESAMPLES = 2000
BOOTSTRAP_SEED = 20261107


@dataclass(frozen=True)
class HdrSummary:
    n: int
    p50_ms: float
    p95_ms: float
    p99_ms: float
    max_ms: float


def hdr_summary(latency_ns: np.ndarray) -> HdrSummary:
    hist = HdrHistogram(HDR_MIN_US, HDR_MAX_US, HDR_SIG_DIGITS)
    for us in np.clip(np.ceil(latency_ns / 1000).astype(np.int64), HDR_MIN_US, HDR_MAX_US):
        hist.record_value(int(us))
    return HdrSummary(
        n=int(latency_ns.size),
        p50_ms=hist.get_value_at_percentile(50) / 1000,
        p95_ms=hist.get_value_at_percentile(95) / 1000,
        p99_ms=hist.get_value_at_percentile(99) / 1000,
        max_ms=hist.get_max_value() / 1000,
    )


@dataclass(frozen=True)
class Interval:
    point: float
    lo: float
    hi: float

    def contains_zero(self) -> bool:
        return self.lo <= 0.0 <= self.hi

    def overlaps(self, other: "Interval") -> bool:
        return self.lo <= other.hi and other.lo <= self.hi


# Two-sided 95% Student-t critical values for 1..30 degrees of freedom.
_T95 = (
    12.706, 4.303, 3.182, 2.776, 2.571, 2.447, 2.365, 2.306, 2.262, 2.228,
    2.201, 2.179, 2.160, 2.145, 2.131, 2.120, 2.110, 2.101, 2.093, 2.086,
    2.080, 2.074, 2.069, 2.064, 2.060, 2.056, 2.052, 2.048, 2.045, 2.042,
)  # fmt: skip
_Z95 = 1.959964


def t_critical_95(df: int) -> float:
    """Two-sided 95% t value: exact table up to 30 df, Cornish-Fisher expansion beyond."""
    if df < 1:
        raise ValueError("a t-interval needs at least 2 observations")
    if df <= len(_T95):
        return _T95[df - 1]
    z = _Z95
    return z + (z**3 + z) / (4 * df) + (5 * z**5 + 16 * z**3 + 3 * z) / (96 * df**2)


def round_deltas(
    arm: np.ndarray, arm_rounds: np.ndarray, base: np.ndarray, base_rounds: np.ndarray, q: float
) -> np.ndarray:
    """percentile_q(arm) - percentile_q(base) inside each round both were measured in."""
    shared = np.intersect1d(np.unique(arm_rounds), np.unique(base_rounds))
    return np.array([np.percentile(arm[arm_rounds == r], q) - np.percentile(base[base_rounds == r], q) for r in shared])


def delta_ci(arm: np.ndarray, arm_rounds: np.ndarray, base: np.ndarray, base_rounds: np.ndarray, q: float) -> Interval:
    """95% CI for percentile_q(arm) - percentile_q(base), in the input unit (METHODOLOGY M5).

    The round is the unit of evidence. Calls inside one block share whatever the machine was
    doing at that moment, so they are not independent draws; resampling them gives intervals
    far narrower than the spread between rounds. The point estimate is the mean of the
    per-round deltas and the interval is a t-interval over them. With a single round there is
    no interval: it is returned as unbounded, which reads "no measurable difference".
    """
    deltas = round_deltas(arm, arm_rounds, base, base_rounds, q)
    point = float(deltas.mean())
    if deltas.size < 2:
        return Interval(point, float("-inf"), float("inf"))
    half = t_critical_95(deltas.size - 1) * float(deltas.std(ddof=1)) / float(np.sqrt(deltas.size))
    return Interval(point, point - half, point + half)


def cluster_bootstrap_mean(
    values: np.ndarray,
    clusters: np.ndarray,
    *,
    b: int = BOOTSTRAP_RESAMPLES,
    seed: int = BOOTSTRAP_SEED,
    level: float = 0.95,
) -> Interval:
    """CI for a mean when observations repeat within clusters (e.g. 3 seeds per RQ3 task).

    Resamples whole clusters with replacement, so repeats of one task never count as
    independent evidence.
    """
    ids = np.unique(clusters)
    sums = np.array([values[clusters == c].sum() for c in ids])
    counts = np.array([(clusters == c).sum() for c in ids])
    rng = np.random.default_rng(seed)
    picks = rng.integers(0, ids.size, size=(b, ids.size))
    reps = sums[picks].sum(axis=1) / counts[picks].sum(axis=1)
    alpha = (1 - level) / 2
    return Interval(float(values.mean()), float(np.quantile(reps, alpha)), float(np.quantile(reps, 1 - alpha)))


def overhead_words(ci: Interval) -> str:
    """Mechanical wording for a delta over A0 (METHODOLOGY M5)."""
    if ci.contains_zero():
        return "no measurable overhead"
    return "measurable overhead" if ci.point > 0 else "faster than A0"


def compare_words(name_a: str, a: Interval, name_b: str, b: Interval) -> str:
    """Rank two arms only when their CIs do not overlap."""
    if a.overlaps(b):
        return f"{name_a} vs {name_b}: no measurable difference"
    lower, higher = (name_a, name_b) if a.point < b.point else (name_b, name_a)
    return f"{lower} lower than {higher}"
