"""Pure analysis helpers for the frozen full-core experiment v0.2."""

from __future__ import annotations

import json
import math
import os
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

import numpy as np
import pandas as pd

from pilot_features import (
    FEATURE_COLUMNS,
    TEST_END,
    TEST_START,
    TRAIN_START,
    VALIDATION_START,
    PilotIntegrityError,
    build_all_site_features,
    calculate_metrics,
    deterministic_sort,
    feature_columns,
    split_mask,
)


LOCATION_NAMES = {
    3092518: "Serena",
    3099020: "Dubai Motor City",
    5531836: "Dubai Silicon Oasis",
    5774561: "The Greens",
}
TARGET_LOCATION_IDS = tuple(sorted(LOCATION_NAMES))
HORIZONS = (1, 3, 6)
FEATURE_SETS = ("F1", "F2", "F3")
MODEL_FAMILIES = ("ridge", "histogram_gradient_boosting")
BOOTSTRAP_REPLICATES = 2_000
BOOTSTRAP_SEED = 20260728
BOOTSTRAP_BLOCK_HOURS = 24
REPRODUCTION_RTOL = 1e-8
REPRODUCTION_ATOL = 1e-10

PREDICTION_SERIES_COLUMNS = [
    "target_location_id",
    "horizon_hours",
    "method",
    "regime",
    "feature_set",
]


def source_location_ids(target_location_id: int) -> tuple[int, ...]:
    """Return the other three frozen locations in deterministic ID order."""
    if target_location_id not in LOCATION_NAMES:
        raise PilotIntegrityError(f"Unknown frozen target site: {target_location_id}")
    return tuple(value for value in TARGET_LOCATION_IDS if value != target_location_id)


def _consecutive_lag(values: pd.Series, lag: int) -> pd.Series:
    valid_window = (
        values.notna()
        .rolling(lag + 1, min_periods=lag + 1)
        .sum()
        .eq(lag + 1)
    )
    return values.shift(lag).where(valid_window)


def build_horizon_feature_frames(
    processed: pd.DataFrame, horizon_hours: int
) -> dict[int, pd.DataFrame]:
    """Build frozen features independently by site for one direct horizon."""
    if horizon_hours not in HORIZONS:
        raise PilotIntegrityError(f"Unsupported frozen horizon: {horizon_hours}")
    frames = build_all_site_features(processed)
    output: dict[int, pd.DataFrame] = {}
    for location_id, base in frames.items():
        frame = base.copy()
        pm25 = frame["pm25_t"]
        frame["horizon_hours"] = horizon_hours
        frame["target_timestamp_utc"] = (
            frame["timestamp_utc"] + pd.Timedelta(hours=horizon_hours)
        )
        frame["target_pm25"] = pm25.shift(-horizon_hours)
        # Keep this compatibility alias so the frozen pilot fitting implementation
        # can be reused without altering its one-hour behavior.
        frame["target_pm25_t_plus_1"] = frame["target_pm25"]
        frame["persistence_prediction"] = pm25
        frame["seasonal_persistence_prediction"] = _consecutive_lag(
            pm25, 24 - horizon_hours
        )
        output[int(location_id)] = frame
    return output


def horizon_eligible_rows(
    site_features: pd.DataFrame, feature_set: str, split: str
) -> pd.DataFrame:
    """Return independently eligible source rows for a frozen split."""
    columns = feature_columns(feature_set)
    mask = split_mask(site_features["timestamp_utc"], split)
    mask &= site_features[["target_pm25", *columns]].notna().all(axis=1)
    if split == "train":
        mask &= site_features["target_timestamp_utc"] < VALIDATION_START
    elif split == "validation":
        mask &= site_features["target_timestamp_utc"] < TEST_START
    return site_features.loc[mask].copy().sort_values(
        "timestamp_utc", kind="mergesort"
    )


def concatenate_horizon_rows(
    feature_frames: Mapping[int, pd.DataFrame],
    location_ids: Iterable[int],
    feature_set: str,
    split_names: Iterable[str],
) -> pd.DataFrame:
    """Concatenate independently eligible site rows without availability coupling."""
    parts: list[pd.DataFrame] = []
    for location_id in sorted(int(value) for value in location_ids):
        if location_id not in feature_frames:
            raise PilotIntegrityError(f"Missing feature frame for {location_id}.")
        for split in split_names:
            part = horizon_eligible_rows(
                feature_frames[location_id], feature_set, split
            )
            part["split"] = split
            parts.append(part)
    if not parts:
        return pd.DataFrame()
    return deterministic_sort(
        pd.concat(parts, ignore_index=True, sort=False),
        ["location_id", "timestamp_utc"],
    )


def common_target_rows(
    target_features: pd.DataFrame, horizon_hours: int
) -> pd.DataFrame:
    """Return the strict common F3-complete target-test mask for one horizon."""
    if horizon_hours not in HORIZONS:
        raise PilotIntegrityError(f"Unsupported frozen horizon: {horizon_hours}")
    required = [
        "target_pm25",
        "persistence_prediction",
        "seasonal_persistence_prediction",
        *FEATURE_COLUMNS["F3"],
    ]
    mask = split_mask(target_features["timestamp_utc"], "test")
    mask &= target_features[required].notna().all(axis=1)
    rows = target_features.loc[mask].copy().sort_values(
        "timestamp_utc", kind="mergesort"
    )
    if not rows.empty:
        offsets = (
            rows["target_timestamp_utc"] - rows["timestamp_utc"]
        ) / pd.Timedelta(hours=1)
        if not offsets.eq(horizon_hours).all():
            raise PilotIntegrityError("Direct target timestamp offset is incorrect.")
    return rows


def baseline_lag_hours(horizon_hours: int) -> int:
    """Return the issue-time lag for same-target-hour previous-day persistence."""
    if horizon_hours not in HORIZONS:
        raise PilotIntegrityError(f"Unsupported frozen horizon: {horizon_hours}")
    return 24 - horizon_hours


def prediction_rows(
    target_rows: pd.DataFrame,
    prediction: Sequence[float] | np.ndarray,
    *,
    target_location_id: int,
    horizon_hours: int,
    method: str,
    regime: str,
    feature_set: str,
) -> pd.DataFrame:
    """Create one deterministically labelled prediction series."""
    values = np.asarray(prediction, dtype=float)
    if len(values) != len(target_rows):
        raise PilotIntegrityError("Prediction count differs from target-row count.")
    return pd.DataFrame(
        {
            "target_location_id": target_location_id,
            "target_location_name": LOCATION_NAMES[target_location_id],
            "horizon_hours": horizon_hours,
            "timestamp_utc": target_rows["timestamp_utc"].to_numpy(),
            "target_timestamp_utc": target_rows[
                "target_timestamp_utc"
            ].to_numpy(),
            "actual_pm25": target_rows["target_pm25"].to_numpy(dtype=float),
            "prediction_pm25": values,
            "method": method,
            "regime": regime,
            "feature_set": feature_set,
        }
    )


def assert_full_core_prediction_integrity(predictions: pd.DataFrame) -> None:
    """Require unique series and one common ordered evaluation set per fold."""
    required = {
        *PREDICTION_SERIES_COLUMNS,
        "timestamp_utc",
        "target_timestamp_utc",
        "actual_pm25",
        "prediction_pm25",
    }
    missing = required.difference(predictions.columns)
    if missing or predictions.empty:
        raise PilotIntegrityError(
            "Prediction table is empty or missing columns: "
            + ", ".join(sorted(missing))
        )
    unique_key = [*PREDICTION_SERIES_COLUMNS, "timestamp_utc"]
    if predictions.duplicated(unique_key).any():
        raise PilotIntegrityError("A full-core prediction series contains duplicates.")

    for (target_id, horizon), fold in predictions.groupby(
        ["target_location_id", "horizon_hours"], sort=True
    ):
        expected: tuple[tuple[pd.Timestamp, pd.Timestamp, float], ...] | None = None
        for _, series in fold.groupby(
            ["method", "regime", "feature_set"], sort=True, dropna=False
        ):
            ordered = series.copy()
            ordered["timestamp_utc"] = pd.to_datetime(
                ordered["timestamp_utc"], utc=True, errors="raise"
            )
            ordered["target_timestamp_utc"] = pd.to_datetime(
                ordered["target_timestamp_utc"], utc=True, errors="raise"
            )
            ordered = ordered.sort_values("timestamp_utc", kind="mergesort")
            current = tuple(
                zip(
                    ordered["timestamp_utc"],
                    ordered["target_timestamp_utc"],
                    ordered["actual_pm25"].astype(float),
                )
            )
            if expected is None:
                expected = current
            elif current != expected:
                raise PilotIntegrityError(
                    f"Methods use different rows for target {target_id}, "
                    f"horizon {horizon}."
                )


def metric_row(series: pd.DataFrame, persistence_mae: float) -> dict[str, Any]:
    """Calculate the frozen metrics for one prediction series."""
    metrics = calculate_metrics(
        series["actual_pm25"], series["prediction_pm25"], persistence_mae
    )
    actual = series["actual_pm25"].to_numpy(dtype=float)
    prediction = series["prediction_pm25"].to_numpy(dtype=float)
    denominator = float(np.sum(np.square(actual - np.mean(actual))))
    r_squared = (
        math.nan
        if denominator == 0
        else 1.0 - float(np.sum(np.square(prediction - actual))) / denominator
    )
    return {
        **{
            column: series[column].iloc[0]
            for column in PREDICTION_SERIES_COLUMNS
        },
        "target_location_name": series["target_location_name"].iloc[0],
        **metrics,
        "r_squared": float(r_squared),
        "transfer_penalty": math.nan,
    }


def build_primary_metrics(predictions: pd.DataFrame) -> pd.DataFrame:
    """Build the 168-row frozen primary metric table."""
    assert_full_core_prediction_integrity(predictions)
    rows: list[dict[str, Any]] = []
    for (target_id, horizon), fold in predictions.groupby(
        ["target_location_id", "horizon_hours"], sort=True
    ):
        persistence = fold[
            fold["method"].eq("persistence") & fold["regime"].eq("baseline")
        ]
        if persistence.empty:
            raise PilotIntegrityError(
                f"Missing persistence for target {target_id}, horizon {horizon}."
            )
        persistence_series = next(
            iter(persistence.groupby(["method", "regime", "feature_set"]))
        )[1]
        persistence_mae = float(
            np.mean(
                np.abs(
                    persistence_series["prediction_pm25"]
                    - persistence_series["actual_pm25"]
                )
            )
        )
        for _, series in fold.groupby(
            ["method", "regime", "feature_set"], sort=True, dropna=False
        ):
            rows.append(metric_row(series, persistence_mae))
    metrics = pd.DataFrame(rows)
    for keys, pair in metrics[
        metrics["regime"].isin(["target_excluded", "seen_site_pooled"])
    ].groupby(
        ["target_location_id", "horizon_hours", "method", "feature_set"],
        sort=True,
    ):
        if set(pair["regime"]) != {"target_excluded", "seen_site_pooled"}:
            raise PilotIntegrityError(f"Incomplete transfer pair: {keys}")
        excluded = float(pair.loc[pair["regime"].eq("target_excluded"), "mae"].iloc[0])
        seen = float(pair.loc[pair["regime"].eq("seen_site_pooled"), "mae"].iloc[0])
        metrics.loc[pair.index, "transfer_penalty"] = excluded - seen
    return deterministic_sort(metrics, PREDICTION_SERIES_COLUMNS)


def validate_primary_metric_contract(metrics: pd.DataFrame) -> None:
    """Require four targets × three horizons × fourteen primary rows."""
    if len(metrics) != 168:
        raise PilotIntegrityError(
            f"Primary metric contract requires 168 rows, found {len(metrics)}."
        )
    expected_folds = {
        (location_id, horizon)
        for location_id in TARGET_LOCATION_IDS
        for horizon in HORIZONS
    }
    counts = metrics.groupby(
        ["target_location_id", "horizon_hours"], sort=True
    ).size()
    if set(counts.index) != expected_folds or not counts.eq(14).all():
        raise PilotIntegrityError("Every target-horizon fold must contain 14 rows.")


def substantial_rmse_deterioration(
    model_rmse: float, persistence_rmse: float
) -> bool:
    return bool(model_rmse > 1.05 * persistence_rmse)


def substantial_bias_deterioration(
    model_bias: float, persistence_bias: float, persistence_mae: float
) -> bool:
    increase = abs(model_bias) - abs(persistence_bias)
    return bool(increase > max(0.25, 0.10 * persistence_mae))


def build_macro_summary(metrics: pd.DataFrame) -> pd.DataFrame:
    """Calculate unweighted site-level macro summaries at each horizon."""
    work = metrics.copy()
    persistence = metrics[
        metrics["method"].eq("persistence") & metrics["regime"].eq("baseline")
    ][
        [
            "target_location_id",
            "horizon_hours",
            "mae",
            "rmse",
            "mean_bias",
        ]
    ].rename(
        columns={
            "mae": "persistence_mae",
            "rmse": "persistence_rmse",
            "mean_bias": "persistence_bias",
        }
    )
    work = work.merge(
        persistence,
        on=["target_location_id", "horizon_hours"],
        validate="many_to_one",
    )
    work["substantial_rmse_deterioration"] = [
        substantial_rmse_deterioration(model, baseline)
        for model, baseline in zip(work["rmse"], work["persistence_rmse"])
    ]
    work["substantial_bias_deterioration"] = [
        substantial_bias_deterioration(model, baseline_bias, baseline_mae)
        for model, baseline_bias, baseline_mae in zip(
            work["mean_bias"],
            work["persistence_bias"],
            work["persistence_mae"],
        )
    ]
    rows: list[dict[str, Any]] = []
    group_columns = ["horizon_hours", "method", "regime", "feature_set"]
    for keys, group in work.groupby(group_columns, sort=True, dropna=False):
        rows.append(
            {
                **dict(zip(group_columns, keys)),
                "target_site_count": int(group["target_location_id"].nunique()),
                "mean_mae": float(group["mae"].mean()),
                "minimum_mae": float(group["mae"].min()),
                "maximum_mae": float(group["mae"].max()),
                "mean_rmse": float(group["rmse"].mean()),
                "minimum_rmse": float(group["rmse"].min()),
                "maximum_rmse": float(group["rmse"].max()),
                "mean_bias": float(group["mean_bias"].mean()),
                "minimum_bias": float(group["mean_bias"].min()),
                "maximum_bias": float(group["mean_bias"].max()),
                "mean_persistence_relative_mae_skill": float(
                    group["persistence_relative_mae_skill"].mean()
                ),
                "minimum_persistence_relative_mae_skill": float(
                    group["persistence_relative_mae_skill"].min()
                ),
                "maximum_persistence_relative_mae_skill": float(
                    group["persistence_relative_mae_skill"].max()
                ),
                "positive_skill_site_count": int(
                    group["persistence_relative_mae_skill"].gt(0).sum()
                ),
                "substantial_rmse_deterioration_site_count": int(
                    group["substantial_rmse_deterioration"].sum()
                ),
                "substantial_bias_deterioration_site_count": int(
                    group["substantial_bias_deterioration"].sum()
                ),
            }
        )
    return deterministic_sort(pd.DataFrame(rows), group_columns)


def build_sensitivity_results(
    flatline_metrics: pd.DataFrame,
    shared_timestamp_metrics: pd.DataFrame,
    shared_origin_metadata: pd.DataFrame,
) -> pd.DataFrame:
    """Return the frozen 420-row site-and-macro sensitivity contract."""
    required_shared = {
        "horizon_hours",
        "shared_origin_count",
        "first_shared_origin_utc",
        "last_shared_origin_utc",
    }
    if not required_shared.issubset(shared_origin_metadata.columns):
        raise PilotIntegrityError("Shared-origin metadata is incomplete.")

    parts: list[pd.DataFrame] = []
    sensitivity_inputs = (
        ("flatline_retained", flatline_metrics, None),
        (
            "cross_site_complete_timestamps",
            shared_timestamp_metrics,
            shared_origin_metadata,
        ),
    )
    for sensitivity, site_metrics, metadata in sensitivity_inputs:
        if len(site_metrics) != 168:
            raise PilotIntegrityError(
                f"{sensitivity} requires 168 site rows, found {len(site_metrics)}."
            )
        validate_primary_metric_contract(site_metrics)
        site = site_metrics.copy()
        site.insert(0, "summary_level", "site")
        site.insert(0, "sensitivity", sensitivity)

        macro = build_macro_summary(site_metrics)
        if len(macro) != 42:
            raise PilotIntegrityError(
                f"{sensitivity} requires 42 macro rows, found {len(macro)}."
            )
        macro.insert(0, "target_location_name", pd.NA)
        macro.insert(0, "target_location_id", pd.NA)
        macro.insert(0, "summary_level", "macro")
        macro.insert(0, "sensitivity", sensitivity)

        if metadata is not None:
            site = site.merge(
                metadata,
                on="horizon_hours",
                how="left",
                validate="many_to_one",
            )
            macro = macro.merge(
                metadata,
                on="horizon_hours",
                how="left",
                validate="many_to_one",
            )
        else:
            for frame in (site, macro):
                frame["shared_origin_count"] = pd.NA
                frame["first_shared_origin_utc"] = pd.NaT
                frame["last_shared_origin_utc"] = pd.NaT
        parts.extend([site, macro])

    combined = pd.concat(parts, ignore_index=True, sort=False)
    if len(combined) != 420:
        raise PilotIntegrityError(
            f"Sensitivity result contract requires 420 rows, found {len(combined)}."
        )
    level_order = pd.Categorical(
        combined["summary_level"], categories=["site", "macro"], ordered=True
    )
    sensitivity_order = pd.Categorical(
        combined["sensitivity"],
        categories=[
            "flatline_retained",
            "cross_site_complete_timestamps",
        ],
        ordered=True,
    )
    combined = combined.assign(
        _sensitivity_order=sensitivity_order,
        _summary_level_order=level_order,
    ).sort_values(
        [
            "_sensitivity_order",
            "_summary_level_order",
            "horizon_hours",
            "target_location_id",
            "method",
            "regime",
            "feature_set",
        ],
        kind="mergesort",
        na_position="last",
    )
    return combined.drop(
        columns=["_sensitivity_order", "_summary_level_order"]
    ).reset_index(drop=True)


def build_transfer_penalties(metrics: pd.DataFrame) -> pd.DataFrame:
    learned = metrics[metrics["regime"].isin(["target_excluded", "seen_site_pooled"])]
    rows = []
    keys = ["target_location_id", "horizon_hours", "method", "feature_set"]
    for key, pair in learned.groupby(keys, sort=True):
        values = pair.set_index("regime")["mae"]
        if set(values.index) != {"target_excluded", "seen_site_pooled"}:
            raise PilotIntegrityError(f"Incomplete transfer pair: {key}")
        rows.append(
            {
                **dict(zip(keys, key)),
                "target_location_name": LOCATION_NAMES[int(key[0])],
                "target_excluded_mae": float(values["target_excluded"]),
                "seen_site_pooled_mae": float(values["seen_site_pooled"]),
                "transfer_penalty": float(
                    values["target_excluded"] - values["seen_site_pooled"]
                ),
            }
        )
    return deterministic_sort(pd.DataFrame(rows), keys)


def restore_flatline_only(
    processed: pd.DataFrame, raw_long: pd.DataFrame
) -> pd.DataFrame:
    """Losslessly restore only PM2.5 zeros invalidated solely as flatlines."""
    required_raw = {"location_id", "timestamp_utc", "value"}
    if not required_raw.issubset(raw_long.columns):
        raise PilotIntegrityError("Raw table cannot reconstruct flatline values.")
    parameter_column = (
        "canonical_parameter"
        if "canonical_parameter" in raw_long.columns
        else "parameter_name"
    )
    if parameter_column not in raw_long:
        raise PilotIntegrityError("Raw table has no PM2.5 parameter metadata.")

    restored = processed.copy()
    flag = restored["qc_zero_flatline"].fillna(False).astype(bool)
    reasons = restored["qc_other"].fillna("").astype(str)
    conflicting = reasons.str.contains("conflicting_duplicate", regex=False)
    eligible = flag & ~conflicting
    if (flag & conflicting).any():
        raise PilotIntegrityError(
            "A flatline hour has another invalidating reason and cannot be restored."
        )
    raw = raw_long[
        raw_long[parameter_column].astype(str).str.lower().isin(
            {"pm25", "pm2.5", "pm2_5"}
        )
    ].copy()
    raw["timestamp_utc"] = pd.to_datetime(raw["timestamp_utc"], utc=True)
    raw["value"] = pd.to_numeric(raw["value"], errors="coerce")
    grouped = raw.groupby(["location_id", "timestamp_utc"], sort=True)["value"]
    resolved: dict[tuple[int, pd.Timestamp], float] = {}
    for key, values in grouped:
        finite = values[np.isfinite(values)]
        if not finite.empty and finite.eq(0.0).all():
            resolved[(int(key[0]), pd.Timestamp(key[1]))] = 0.0

    restored["timestamp_utc"] = pd.to_datetime(restored["timestamp_utc"], utc=True)
    for index, row in restored.loc[eligible].iterrows():
        key = (int(row["location_id"]), pd.Timestamp(row["timestamp_utc"]))
        if key not in resolved:
            raise PilotIntegrityError(
                "A flagged flatline value cannot be reconstructed losslessly."
            )
        restored.at[index, "pm25"] = 0.0
        restored.at[index, "qc_zero_flatline"] = False
    restored["qc_missing"] = restored[
        ["pm25", "relative_humidity", "temperature"]
    ].isna().any(axis=1)
    return restored


def shared_origin_sensitivity(
    predictions: pd.DataFrame,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Restrict existing predictions to origins shared by all four targets."""
    parts = []
    metadata = []
    for horizon in HORIZONS:
        fold_origins = []
        horizon_rows = predictions[predictions["horizon_hours"].eq(horizon)]
        for target_id in TARGET_LOCATION_IDS:
            origins = set(
                pd.to_datetime(
                    horizon_rows[
                        horizon_rows["target_location_id"].eq(target_id)
                    ]["timestamp_utc"],
                    utc=True,
                )
            )
            fold_origins.append(origins)
        shared = set.intersection(*fold_origins) if fold_origins else set()
        if not shared:
            raise PilotIntegrityError(
                f"No cross-site-complete origins for horizon {horizon}."
            )
        part = horizon_rows[
            pd.to_datetime(horizon_rows["timestamp_utc"], utc=True).isin(shared)
        ].copy()
        parts.append(part)
        ordered = sorted(shared)
        metadata.append(
            {
                "horizon_hours": horizon,
                "shared_origin_count": len(ordered),
                "first_shared_origin_utc": ordered[0],
                "last_shared_origin_utc": ordered[-1],
            }
        )
    restricted = deterministic_sort(
        pd.concat(parts, ignore_index=True),
        [*PREDICTION_SERIES_COLUMNS, "timestamp_utc"],
    )
    assert_full_core_prediction_integrity(restricted)
    return restricted, pd.DataFrame(metadata)


def uninterrupted_segments(
    timestamps: Iterable[Any],
) -> list[np.ndarray]:
    """Return positional segments separated by non-hourly discontinuities."""
    parsed = pd.DatetimeIndex(pd.to_datetime(list(timestamps), utc=True))
    if parsed.has_duplicates:
        raise PilotIntegrityError("Bootstrap timestamps contain duplicates.")
    if not parsed.is_monotonic_increasing:
        raise PilotIntegrityError("Bootstrap timestamps must be ordered.")
    if len(parsed) == 0:
        return []
    deltas = parsed[1:] - parsed[:-1]
    breaks = np.flatnonzero(deltas != pd.Timedelta(hours=1)) + 1
    return [part for part in np.split(np.arange(len(parsed)), breaks) if len(part)]


def moving_blocks(
    timestamps: Iterable[Any], block_hours: int = BOOTSTRAP_BLOCK_HOURS
) -> list[np.ndarray]:
    """Create overlapping, non-circular blocks within uninterrupted segments."""
    if block_hours <= 0:
        raise PilotIntegrityError("Bootstrap block length must be positive.")
    blocks: list[np.ndarray] = []
    for segment in uninterrupted_segments(timestamps):
        for start in range(0, len(segment) - block_hours + 1):
            blocks.append(segment[start : start + block_hours])
    return blocks


def paired_block_bootstrap(
    timestamps: Iterable[Any],
    arrays: Mapping[str, Sequence[float] | np.ndarray],
    statistic,
    *,
    replicates: int = BOOTSTRAP_REPLICATES,
    seed: int = BOOTSTRAP_SEED,
) -> dict[str, Any]:
    """Apply one set of sampled timestamp blocks jointly to paired arrays."""
    timestamp_values = list(timestamps)
    length = len(timestamp_values)
    converted = {
        name: np.asarray(values, dtype=float) for name, values in arrays.items()
    }
    if length == 0 or any(len(values) != length for values in converted.values()):
        raise PilotIntegrityError("Paired bootstrap arrays must be nonempty and aligned.")
    blocks = moving_blocks(timestamp_values)
    if len(blocks) < 2:
        return {
            "available": False,
            "replicates": 0,
            "lower_95": math.nan,
            "upper_95": math.nan,
            "distinct_valid_blocks": len(blocks),
            "manual_review_required": True,
        }
    rng = np.random.default_rng(seed)
    estimates = np.empty(replicates, dtype=float)
    for replicate in range(replicates):
        sampled: list[int] = []
        while len(sampled) < length:
            block = blocks[int(rng.integers(0, len(blocks)))]
            sampled.extend(int(value) for value in block)
        indices = np.asarray(sampled[:length], dtype=int)
        estimates[replicate] = float(
            statistic(**{name: values[indices] for name, values in converted.items()})
        )
    return {
        "available": True,
        "replicates": replicates,
        "lower_95": float(np.percentile(estimates, 2.5)),
        "upper_95": float(np.percentile(estimates, 97.5)),
        "distinct_valid_blocks": len(blocks),
        "manual_review_required": False,
    }


def build_bootstrap_intervals(predictions: pd.DataFrame) -> pd.DataFrame:
    """Build all three frozen paired comparisons for every learned series."""
    rows: list[dict[str, Any]] = []
    group_keys = ["target_location_id", "horizon_hours"]
    for (target_id, horizon), fold in predictions.groupby(group_keys, sort=True):
        persistence = fold[
            fold["method"].eq("persistence") & fold["regime"].eq("baseline")
        ].sort_values("timestamp_utc")
        for family in MODEL_FAMILIES:
            for feature_set in FEATURE_SETS:
                excluded = fold[
                    fold["method"].eq(family)
                    & fold["feature_set"].eq(feature_set)
                    & fold["regime"].eq("target_excluded")
                ].sort_values("timestamp_utc")
                seen = fold[
                    fold["method"].eq(family)
                    & fold["feature_set"].eq(feature_set)
                    & fold["regime"].eq("seen_site_pooled")
                ].sort_values("timestamp_utc")
                base = {
                    "target_location_id": target_id,
                    "target_location_name": LOCATION_NAMES[int(target_id)],
                    "horizon_hours": horizon,
                    "method": family,
                    "feature_set": feature_set,
                }
                timestamps = excluded["timestamp_utc"]
                actual = excluded["actual_pm25"].to_numpy(dtype=float)
                persistence_prediction = persistence[
                    "prediction_pm25"
                ].to_numpy(dtype=float)
                excluded_prediction = excluded["prediction_pm25"].to_numpy(dtype=float)
                seen_prediction = seen["prediction_pm25"].to_numpy(dtype=float)
                comparisons = {
                    "model_mae_minus_persistence_mae": (
                        {
                            "actual": actual,
                            "model": excluded_prediction,
                            "persistence": persistence_prediction,
                        },
                        lambda actual, model, persistence: np.mean(
                            np.abs(model - actual)
                        )
                        - np.mean(np.abs(persistence - actual)),
                    ),
                    "persistence_relative_mae_skill": (
                        {
                            "actual": actual,
                            "model": excluded_prediction,
                            "persistence": persistence_prediction,
                        },
                        lambda actual, model, persistence: 1.0
                        - np.mean(np.abs(model - actual))
                        / np.mean(np.abs(persistence - actual)),
                    ),
                    "target_excluded_mae_minus_seen_site_pooled_mae": (
                        {
                            "actual": actual,
                            "target_excluded": excluded_prediction,
                            "seen_site": seen_prediction,
                        },
                        lambda actual, target_excluded, seen_site: np.mean(
                            np.abs(target_excluded - actual)
                        )
                        - np.mean(np.abs(seen_site - actual)),
                    ),
                }
                for comparison, (arrays, statistic) in comparisons.items():
                    result = paired_block_bootstrap(
                        timestamps,
                        arrays,
                        statistic,
                        replicates=BOOTSTRAP_REPLICATES,
                    )
                    rows.append({**base, "comparison": comparison, **result})
    return deterministic_sort(
        pd.DataFrame(rows),
        [
            "target_location_id",
            "horizon_hours",
            "method",
            "feature_set",
            "comparison",
        ],
    )


def compare_reproduction(
    authoritative_predictions: pd.DataFrame,
    authoritative_metrics: pd.DataFrame,
    authoritative_hyperparameters: Mapping[str, Any],
    candidate_predictions: pd.DataFrame,
    candidate_metrics: pd.DataFrame,
    candidate_hyperparameters: Mapping[str, Any],
) -> dict[str, Any]:
    """Compare a candidate Motor City one-hour fold with its frozen result."""
    mismatches: list[str] = []
    series_keys = ["method", "regime", "feature_set"]
    authoritative = authoritative_predictions.sort_values(
        [*series_keys, "timestamp_utc"], kind="mergesort"
    ).reset_index(drop=True)
    candidate = candidate_predictions.sort_values(
        [*series_keys, "timestamp_utc"], kind="mergesort"
    ).reset_index(drop=True)
    if len(authoritative) != len(candidate):
        mismatches.append("prediction row count")
    if list(authoritative.columns) != list(candidate.columns):
        mismatches.append("prediction columns")
    common_length = min(len(authoritative), len(candidate))
    for column in ("timestamp_utc", "target_timestamp_utc"):
        left = pd.to_datetime(authoritative[column].iloc[:common_length], utc=True)
        right = pd.to_datetime(candidate[column].iloc[:common_length], utc=True)
        if not left.reset_index(drop=True).equals(right.reset_index(drop=True)):
            mismatches.append(f"ordered {column}")
    if not np.array_equal(
        authoritative["actual_pm25"].iloc[:common_length].to_numpy(dtype=float),
        candidate["actual_pm25"].iloc[:common_length].to_numpy(dtype=float),
        equal_nan=True,
    ):
        mismatches.append("ordered actual values")
    if json.dumps(authoritative_hyperparameters, sort_keys=True) != json.dumps(
        candidate_hyperparameters, sort_keys=True
    ):
        mismatches.append("selected hyperparameters")

    for key, frozen_series in authoritative.groupby(series_keys, sort=True):
        candidate_series = candidate
        for column, value in zip(series_keys, key):
            candidate_series = candidate_series[candidate_series[column].eq(value)]
        frozen_values = frozen_series.sort_values("timestamp_utc")[
            "prediction_pm25"
        ].to_numpy(dtype=float)
        candidate_values = candidate_series.sort_values("timestamp_utc")[
            "prediction_pm25"
        ].to_numpy(dtype=float)
        if key[1] == "baseline":
            equal = np.array_equal(frozen_values, candidate_values, equal_nan=True)
        else:
            equal = np.allclose(
                frozen_values,
                candidate_values,
                rtol=REPRODUCTION_RTOL,
                atol=REPRODUCTION_ATOL,
                equal_nan=True,
            )
        if not equal:
            mismatches.append(f"predictions for {key}")

    frozen_metrics = authoritative_metrics.sort_values(
        series_keys, kind="mergesort"
    ).reset_index(drop=True)
    new_metrics = candidate_metrics.sort_values(
        series_keys, kind="mergesort"
    ).reset_index(drop=True)
    if len(frozen_metrics) != len(new_metrics):
        mismatches.append("metric row count")
    numeric_columns = [
        "mae",
        "rmse",
        "mean_bias",
        "valid_forecast_count",
        "persistence_relative_mae_skill",
        "transfer_penalty",
    ]
    for column in numeric_columns:
        if column not in frozen_metrics or column not in new_metrics:
            mismatches.append(f"metric column {column}")
            continue
        if not np.allclose(
            frozen_metrics[column].to_numpy(dtype=float),
            new_metrics[column].to_numpy(dtype=float),
            rtol=REPRODUCTION_RTOL,
            atol=REPRODUCTION_ATOL,
            equal_nan=True,
        ):
            mismatches.append(f"metric values for {column}")
    return {
        "passed": not mismatches,
        "authoritative_commit": "e626449",
        "rtol": REPRODUCTION_RTOL,
        "atol": REPRODUCTION_ATOL,
        "mismatches": mismatches,
    }


def publish_staging_atomically(
    staging: Path, destination: Path, required_filenames: Iterable[str]
) -> None:
    """Publish a complete staging directory without overwriting a destination."""
    if destination.exists():
        raise PilotIntegrityError(f"Refusing to overwrite results: {destination}")
    missing = [name for name in required_filenames if not (staging / name).is_file()]
    if missing:
        raise PilotIntegrityError(
            "Full-core output contract incomplete: " + ", ".join(missing)
        )
    destination.parent.mkdir(parents=True, exist_ok=True)
    os.replace(staging, destination)
