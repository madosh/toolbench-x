"""SVG charts from computed tables. Every chart is rendered twice: light and dark.

Charts are static images inside REPORT.md, so there is no hover layer; every chart sits
next to a table with the same numbers (the accessible view). Arms are named on the axis, so
color never carries identity alone.
"""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import matplotlib

matplotlib.use("svg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.axes import Axes  # noqa: E402

plt.rcParams.update({"svg.fonttype": "none", "font.size": 9, "svg.hashsalt": "toolbench-x"})


@dataclass(frozen=True)
class Theme:
    name: str
    surface: str
    text: str
    muted: str
    grid: str
    series: tuple[str, ...]


LIGHT = Theme("light", "#fcfcfb", "#0b0b0b", "#52514e", "#e4e3df", ("#2a78d6", "#eb6834", "#1baf7a"))
DARK = Theme("dark", "#1a1a19", "#f0efec", "#c3c2b7", "#3a3936", ("#3987e5", "#d95926", "#199e70"))


@dataclass(frozen=True)
class Interval3:
    label: str
    point: float
    lo: float
    hi: float


def _style(ax: Axes, t: Theme) -> None:
    ax.set_facecolor(t.surface)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(t.grid)
    ax.tick_params(colors=t.muted, length=0)
    ax.grid(axis="x", color=t.grid, linewidth=0.8)
    ax.set_axisbelow(True)


def _save(fig: plt.Figure, out: Path, t: Theme) -> None:
    fig.patch.set_facecolor(t.surface)
    fig.savefig(
        out.with_name(f"{out.stem}-{t.name}.svg"), facecolor=t.surface, bbox_inches="tight", metadata={"Date": None}
    )
    plt.close(fig)


def _both(out: Path, draw: Callable[[Theme], plt.Figure]) -> None:
    for t in (LIGHT, DARK):
        _save(draw(t), out, t)


def interval_facets(out: Path, facets: dict[str, list[Interval3]], xlabel: str, ncols: int = 3) -> None:
    """Small multiples of point + 95% CI per arm; a zero line marks 'no difference from base'."""
    names = list(facets)
    nrows = -(-len(names) // ncols)

    def draw(t: Theme) -> plt.Figure:
        fig, axes = plt.subplots(nrows, ncols, figsize=(3.3 * ncols, 1.9 * nrows), squeeze=False, sharey=True)
        for i, ax in enumerate(axes.flat):
            if i >= len(names):
                ax.set_visible(False)
                continue
            rows = facets[names[i]]
            _style(ax, t)
            ys = range(len(rows))
            for y, r in zip(ys, rows, strict=True):
                ax.plot([r.lo, r.hi], [y, y], color=t.series[0], linewidth=2, solid_capstyle="round")
                ax.plot(
                    [r.point], [y], "o", color=t.series[0], markersize=5, markeredgecolor=t.surface, markeredgewidth=1.5
                )
            ax.axvline(0, color=t.muted, linewidth=1)
            ax.set_yticks(list(ys), [r.label for r in rows], color=t.text)
            ax.set_ylim(len(rows) - 0.5, -0.5)
            ax.set_title(names[i], color=t.text, fontsize=9, loc="left")
            if i // ncols == nrows - 1:
                ax.set_xlabel(xlabel, color=t.muted)
        fig.tight_layout()
        return fig

    _both(out, draw)


def grouped_bars(out: Path, groups: list[str], series: dict[str, list[float]], ylabel: str, title: str) -> None:
    """Up to three series (fixed slot order) per group, values labelled on the bars."""
    if len(series) > 3:
        raise ValueError("grouped_bars supports at most three series (validated slots)")

    def draw(t: Theme) -> plt.Figure:
        fig, ax = plt.subplots(figsize=(6.4, 2.8))
        _style(ax, t)
        ax.grid(axis="x", visible=False)
        ax.grid(axis="y", color=t.grid, linewidth=0.8)
        width = 0.8 / len(series)
        for k, (name, values) in enumerate(series.items()):
            xs = [g + (k - (len(series) - 1) / 2) * width for g in range(len(groups))]
            bars = ax.bar(xs, values, width * 0.92, color=t.series[k], label=name, edgecolor=t.surface, linewidth=2)
            ax.bar_label(bars, labels=[f"{v:,.0f}" for v in values], color=t.text, fontsize=8, padding=2)
        ax.set_xticks(range(len(groups)), groups, color=t.text)
        ax.set_ylabel(ylabel, color=t.muted)
        ax.set_title(title, color=t.text, fontsize=10, loc="left")
        legend = ax.legend(frameon=False, loc="upper left", fontsize=8)
        for text in legend.get_texts():
            text.set_color(t.text)
        fig.tight_layout()
        return fig

    _both(out, draw)


def paired_intervals(out: Path, rows: list[str], pairs: dict[str, list[Interval3]], xlabel: str, title: str) -> None:
    """Two series (e.g. UTCP+sidecar vs MCP+gateway) of point + CI per row, legend + labels."""

    def draw(t: Theme) -> plt.Figure:
        fig, ax = plt.subplots(figsize=(6.4, 0.42 * len(rows) + 1.0))
        _style(ax, t)
        offsets = (-0.16, 0.16)
        for k, (name, intervals) in enumerate(pairs.items()):
            for y, r in enumerate(intervals):
                yy = y + offsets[k]
                ax.plot([r.lo, r.hi], [yy, yy], color=t.series[k], linewidth=2, solid_capstyle="round")
                ax.plot(
                    [r.point],
                    [yy],
                    "o",
                    color=t.series[k],
                    markersize=5,
                    markeredgecolor=t.surface,
                    markeredgewidth=1.5,
                    label=name if y == 0 else None,
                )
        ax.axvline(0, color=t.muted, linewidth=1)
        ax.set_yticks(range(len(rows)), rows, color=t.text)
        ax.set_ylim(len(rows) - 0.5, -0.5)
        ax.set_xlabel(xlabel, color=t.muted)
        ax.set_title(title, color=t.text, fontsize=10, loc="left", pad=22)
        legend = ax.legend(frameon=False, loc="lower left", bbox_to_anchor=(0, 1.0), ncols=2, fontsize=8)
        for text in legend.get_texts():
            text.set_color(t.text)
        fig.tight_layout()
        return fig

    _both(out, draw)


def picture(stem: str, alt: str) -> str:
    """Markdown/HTML that shows the dark SVG under a dark color scheme, light otherwise."""
    return (
        f'<picture><source media="(prefers-color-scheme: dark)" srcset="{stem}-dark.svg">'
        f'<img alt="{alt}" src="{stem}-light.svg"></picture>'
    )
