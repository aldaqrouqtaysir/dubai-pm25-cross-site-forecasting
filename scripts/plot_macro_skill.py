"""Draw the README summary chart from the frozen aggregate results.

This is a presentation figure derived from
results/full_core_experiment_v0.2/aggregate/macro_summary.csv. It does not
rerun any experiment. Skill is 1 - model MAE / persistence MAE at each held-out
site, averaged equally across the four sites (macro skill).

Usage:
    python scripts/plot_macro_skill.py
"""

from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "results/full_core_experiment_v0.2/aggregate/macro_summary.csv"
OUTPUT = ROOT / "figures/macro_skill_by_horizon.png"

CONFIG_ORDER = [
    ("ridge", "F1", "Ridge F1"),
    ("ridge", "F2", "Ridge F2"),
    ("ridge", "F3", "Ridge F3"),
    ("histogram_gradient_boosting", "F1", "HGB F1"),
    ("histogram_gradient_boosting", "F2", "HGB F2"),
    ("histogram_gradient_boosting", "F3", "HGB F3"),
]
HORIZONS = (1, 3, 6)

BAR = "#257de0"
TEXT = "#191919"
TEXT_2 = "#666666"
GRID = "#e6e6e6"


def load_target_excluded(path: Path = SOURCE) -> pd.DataFrame:
    """Return the six target-excluded configurations at each horizon."""
    frame = pd.read_csv(path)
    frame = frame[frame["regime"] == "target_excluded"].copy()
    frame = frame.set_index(["horizon_hours", "method", "feature_set"])
    if not frame.index.is_unique:
        raise ValueError(f"Duplicate target-excluded configuration keys in {path.name}.")
    expected = {
        (horizon, method, feature_set)
        for horizon in HORIZONS
        for method, feature_set, _ in CONFIG_ORDER
    }
    matches = set(frame.index)
    if matches != expected:
        raise ValueError(
            f"Unexpected target-excluded configuration keys in {path.name}. "
            f"Missing: {sorted(expected - matches)}. "
            f"Extra: {sorted(matches - expected)}."
        )
    frame["skill_pct"] = frame["mean_persistence_relative_mae_skill"] * 100
    return frame


def main() -> None:
    data = load_target_excluded()
    x_max = 20.0

    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 10})
    fig, panels = plt.subplots(1, len(HORIZONS), figsize=(11, 3.9), sharey=True, squeeze=False)
    fig.patch.set_facecolor("white")
    axes = panels[0]
    configurations = [(method, feature_set) for method, feature_set, _ in CONFIG_ORDER]
    labels = [label for _, _, label in CONFIG_ORDER]

    for ax, horizon in zip(axes, HORIZONS, strict=True):
        rows = data.loc[horizon].loc[configurations]
        values = rows["skill_pct"].tolist()
        consistent = int((rows["positive_skill_site_count"] == 4).sum())

        positions = range(len(values))
        ax.barh(positions, values, height=0.6, color=BAR)
        for y, value in zip(positions, values):
            ax.text(value + 0.4, y, f"{value:.1f}%", va="center", ha="left", color=TEXT, fontsize=9)

        ax.set_title(f"{horizon} hour{'s' if horizon > 1 else ''} ahead", loc="left",
                     color=TEXT, fontsize=11, fontweight="bold", pad=20)
        ax.text(0, 1.015, f"{consistent}/{len(configurations)} configurations improve at all 4 sites",
                transform=ax.transAxes, color=TEXT_2, fontsize=8.5, va="bottom")

        ax.set_xlim(0, x_max + 3)
        ax.set_xticks([0, 5, 10, 15, 20])
        ax.set_xticklabels(["0%", "5%", "10%", "15%", "20%"], color=TEXT_2)
        ax.set_yticks(list(positions))
        ax.set_yticklabels(labels, color=TEXT)
        ax.grid(axis="x", color=GRID, linewidth=1)
        ax.set_axisbelow(True)
        for side in ("top", "right", "left"):
            ax.spines[side].set_visible(False)
        ax.spines["bottom"].set_color(GRID)
        ax.tick_params(length=0)

    axes[0].invert_yaxis()
    fig.suptitle(
        "Forecast error reduction vs. persistence at held-out sites "
        "(MAE skill, mean of 4 sites)",
        x=0.01, ha="left", color=TEXT, fontsize=12,
    )
    fig.text(
        0.01, 0.01,
        "Skill = 1 − model MAE / persistence MAE per held-out site, averaged equally across "
        "the four sites. Derived from macro_summary.csv; point estimates, not intervals.",
        color=TEXT_2, fontsize=8,
    )
    fig.tight_layout(rect=(0, 0.05, 1, 0.95))
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(OUTPUT, dpi=200)
    plt.close(fig)
    print(f"Wrote {OUTPUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
