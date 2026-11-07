"""Statistics on raw latencies: HDR summaries, stratified bootstrap CIs, comparison wording. Pure."""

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


def _resampled_percentiles(
    values: np.ndarray, strata: np.ndarray, q: float, rng: np.random.Generator, b: int
) -> np.ndarray:
    """`b` bootstrap replicates of the q-th percentile, resampling within each stratum."""
    parts = []
    for s in np.unique(strata):
        group = values[strata == s]
        parts.append(group[rng.integers(0, group.size, size=(b, group.size))])
    return np.percentile(np.concatenate(parts, axis=1), q, axis=1)


def delta_ci(
    arm: np.ndarray,
    arm_rounds: np.ndarray,
    base: np.ndarray,
    base_rounds: np.ndarray,
    q: float,
    *,
    b: int = BOOTSTRAP_RESAMPLES,
    seed: int = BOOTSTRAP_SEED,
    level: float = 0.95,
) -> Interval:
    """95% percentile-bootstrap CI for percentile_q(arm) - percentile_q(base), in the input unit."""
    rng = np.random.default_rng(seed)
    reps = _resampled_percentiles(arm, arm_rounds, q, rng, b) - _resampled_percentiles(base, base_rounds, q, rng, b)
    alpha = (1 - level) / 2
    point = float(np.percentile(arm, q) - np.percentile(base, q))
    return Interval(point, float(np.quantile(reps, alpha)), float(np.quantile(reps, 1 - alpha)))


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
