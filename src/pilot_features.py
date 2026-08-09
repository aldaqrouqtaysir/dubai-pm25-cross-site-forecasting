"""Leakage-safe feature construction and metrics for minimum pilot v0.2."""

from __future__ import annotations

import hashlib
import math
from pathlib import Path
from typing import Iterable, Mapping

import numpy as np
import pandas as pd


class PilotIntegrityError(RuntimeError):
    """Raised when frozen pilot integrity or leakage requirements fail."""


DUBAI_TIME_ZONE = "Asia/Dubai"

TRAIN_START = pd.Timestamp("2025-10-02T00:00:00Z")
TRAIN_END = pd.Timestamp("2026-04-30T17:00:00Z")
VALIDATION_START = pd.Timestamp("2026-05-01T00:00:00Z")
VALIDATION_END = pd.Timestamp("2026-06-15T17:00:00Z")
TEST_START = pd.Timestamp("2026-06-16T00:00:00Z")
TEST_END = pd.Timestamp("2026-07-27T16:00:00Z")

SPLITS = {
    "train": (TRAIN_START, TRAIN_END),
    "validation": (VALIDATION_START, VALIDATION_END),
    "test": (TEST_START, TEST_END),
}

F1_COLUMNS = [
    "pm25_t",
    "pm25_lag_1",
    "pm25_lag_2",
    "pm25_lag_3",
    "pm25_lag_6",
    "pm25_lag_12",
    "pm25_lag_24",
    "pm25_roll_mean_3",
    "pm25_roll_mean_6",
    "pm25_roll_mean_24",
    "pm25_roll_std_6",
    "pm25_roll_std_24",
    "pm25_change_3",
]

F2_TIME_COLUMNS = ["dubai_hour_sin", "dubai_hour_cos"]

F3_CONTEXT_COLUMNS = [
    "relative_humidity_t",
    "relative_humidity_lag_1",
    "relative_humidity_lag_3",
    "relative_humidity_lag_6",
    "temperature_t",
    "temperature_lag_1",
    "temperature_lag_3",
    "temperature_lag_6",
]

FEATURE_COLUMNS = {
    "F1": F1_COLUMNS,
    "F2": F1_COLUMNS + F2_TIME_COLUMNS,
    "F3": F1_COLUMNS + F2_TIME_COLUMNS + F3_CONTEXT_COLUMNS,
}

COMMON_TARGET_REQUIRED = [
    "target_pm25_t_plus_1",
    "persistence_prediction",
    "seasonal_persistence_prediction",
    *FEATURE_COLUMNS["F3"],
]

REQUIRED_PROCESSED_COLUMNS = {
    "location_id",
    "location_name",
    "timestamp_utc",
    "timestamp_dubai",
    "pm25",
    "relative_humidity",
    "temperature",
    "pm25_sensor_id",
    "humidity_sensor_id",
    "temperature_sensor_id",
    "qc_zero_flatline",
    "qc_duplicate",
    "qc_missing",
    "qc_other",
}


def sha256_file(path: Path, chunk_size: int = 1024 * 1024) -> str:
    """Return the lowercase SHA-256 digest of a file."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(chunk_size), b""):
            digest.update(chunk)
    return digest.hexdigest()


def feature_columns(feature_set: str) -> list[str]:
    """Return a defensive copy of the frozen feature-column order."""
    try:
        return list(FEATURE_COLUMNS[feature_set])
    except KeyError as exc:
        raise PilotIntegrityError(f"Unknown frozen feature set: {feature_set}") from exc


def split_mask(timestamps: pd.Series, split: str) -> pd.Series:
    """Return the inclusive forecast-origin mask for a frozen split."""
    try:
        start, end = SPLITS[split]
    except KeyError as exc:
        raise PilotIntegrityError(f"Unknown frozen split: {split}") from exc
    parsed = pd.to_datetime(timestamps, utc=True)
    return parsed.between(start, end, inclusive="both")


def _coerce_boolean(series: pd.Series) -> pd.Series:
    if pd.api.types.is_bool_dtype(series.dtype):
        return series.fillna(False)
    normalized = series.astype("string").str.strip().str.lower()
    return normalized.isin({"true", "1", "yes"})


def _reason_mask(reasons: pd.Series, terms: Iterable[str]) -> pd.Series:
    pattern = "|".join(terms)
    return reasons.fillna("").astype(str).str.contains(pattern, regex=True)


def _numeric(series: pd.Series) -> pd.Series:
    values = pd.to_numeric(series, errors="coerce").astype(float)
    return values.where(np.isfinite(values))


def _consecutive_lag(values: pd.Series, lag: int) -> pd.Series:
    """Return a lag only when every hour from its endpoint through t is valid."""
    consecutive = (
        values.notna()
        .rolling(lag + 1, min_periods=lag + 1)
        .sum()
        .eq(lag + 1)
    )
    return values.shift(lag).where(consecutive)


def build_site_features(site_rows: pd.DataFrame) -> pd.DataFrame:
    """Build all frozen features on one independently reindexed site grid."""
    missing = REQUIRED_PROCESSED_COLUMNS.difference(site_rows.columns)
    if missing:
        raise PilotIntegrityError(
            "Processed site rows are missing required columns: "
            + ", ".join(sorted(missing))
        )
    if site_rows.empty:
        raise PilotIntegrityError("Cannot build features for an empty site table.")
    if site_rows["location_id"].nunique(dropna=False) != 1:
        raise PilotIntegrityError("Feature construction must receive exactly one site.")
    if site_rows["location_name"].nunique(dropna=False) != 1:
        raise PilotIntegrityError("One location ID maps to multiple location names.")

    location_id = int(site_rows["location_id"].iloc[0])
    location_name = str(site_rows["location_name"].iloc[0])
    timestamps = pd.to_datetime(site_rows["timestamp_utc"], utc=True, errors="raise")
    if timestamps.duplicated().any():
        raise PilotIntegrityError(
            f"Duplicate processed timestamps remain for location {location_id}."
        )
    if not timestamps.dt.floor("h").equals(timestamps):
        raise PilotIntegrityError(
            f"Non-hourly canonical timestamps found for location {location_id}."
        )

    ordered = site_rows.copy()
    ordered["timestamp_utc"] = timestamps
    ordered = ordered.sort_values("timestamp_utc", kind="mergesort").set_index(
        "timestamp_utc"
    )
    complete_index = pd.date_range(
        ordered.index.min(),
        ordered.index.max(),
        freq="h",
        tz="UTC",
        name="timestamp_utc",
    )
    grid = ordered.reindex(complete_index)

    reasons = grid["qc_other"].fillna("").astype(str)
    conflicting = _reason_mask(reasons, ["conflicting_duplicate"])
    pm_invalid = (
        _coerce_boolean(grid["qc_zero_flatline"])
        | conflicting
        | _reason_mask(reasons, ["negative_pm25"])
    )
    humidity_invalid = conflicting | _reason_mask(
        reasons, ["invalid_relative_humidity"]
    )
    temperature_invalid = conflicting | _reason_mask(
        reasons, ["nonfinite_temperature", "temperature_unit"]
    )

    pm25 = _numeric(grid["pm25"])
    pm25 = pm25.where((pm25 >= 0) & ~pm_invalid)
    humidity = _numeric(grid["relative_humidity"])
    humidity = humidity.where(humidity.between(0, 100) & ~humidity_invalid)
    temperature = _numeric(grid["temperature"])
    temperature = temperature.where(~temperature_invalid)

    features = pd.DataFrame(index=complete_index)
    features["location_id"] = location_id
    features["location_name"] = location_name
    features["timestamp_utc"] = complete_index
    features["target_timestamp_utc"] = complete_index + pd.Timedelta(hours=1)

    features["pm25_t"] = pm25
    for lag in (1, 2, 3, 6, 12, 24):
        features[f"pm25_lag_{lag}"] = _consecutive_lag(pm25, lag)
    for window in (3, 6, 24):
        features[f"pm25_roll_mean_{window}"] = pm25.rolling(
            window, min_periods=window
        ).mean()
    for window in (6, 24):
        features[f"pm25_roll_std_{window}"] = pm25.rolling(
            window, min_periods=window
        ).std(ddof=1)
    features["pm25_change_3"] = pm25 - _consecutive_lag(pm25, 3)

    local_hour = complete_index.tz_convert(DUBAI_TIME_ZONE).hour
    angle = 2.0 * math.pi * local_hour / 24.0
    features["dubai_hour_sin"] = np.sin(angle)
    features["dubai_hour_cos"] = np.cos(angle)

    for name, values in (
        ("relative_humidity", humidity),
        ("temperature", temperature),
    ):
        features[f"{name}_t"] = values
        for lag in (1, 3, 6):
            features[f"{name}_lag_{lag}"] = _consecutive_lag(values, lag)

    features["target_pm25_t_plus_1"] = pm25.shift(-1)
    features["persistence_prediction"] = pm25
    features["seasonal_persistence_prediction"] = _consecutive_lag(pm25, 23)

    return features.reset_index(drop=True)


def build_all_site_features(processed: pd.DataFrame) -> dict[int, pd.DataFrame]:
    """Build each site independently and return deterministic location-ID order."""
    if processed.empty:
        raise PilotIntegrityError("The processed input table is empty.")
    return {
        int(location_id): build_site_features(group)
        for location_id, group in sorted(
            processed.groupby("location_id"), key=lambda item: int(item[0])
        )
    }


def eligible_rows(
    site_features: pd.DataFrame,
    feature_set: str,
    split: str,
) -> pd.DataFrame:
    """Return independently eligible rows for one site/feature/split."""
    columns = feature_columns(feature_set)
    mask = split_mask(site_features["timestamp_utc"], split)
    mask &= site_features[["target_pm25_t_plus_1", *columns]].notna().all(axis=1)
    return site_features.loc[mask].copy().sort_values(
        ["timestamp_utc"], kind="mergesort"
    )


def common_target_rows(target_features: pd.DataFrame) -> pd.DataFrame:
    """Return the strict F3-complete common Motor City test mask."""
    mask = split_mask(target_features["timestamp_utc"], "test")
    mask &= target_features[COMMON_TARGET_REQUIRED].notna().all(axis=1)
    return target_features.loc[mask].copy().sort_values(
        ["timestamp_utc"], kind="mergesort"
    )


def concatenate_site_rows(
    feature_frames: Mapping[int, pd.DataFrame],
    location_ids: Iterable[int],
    feature_set: str,
    split_names: Iterable[str],
) -> pd.DataFrame:
    """Concatenate eligible site rows without coupling availability across sites."""
    rows = []
    for location_id in sorted(int(value) for value in location_ids):
        if location_id not in feature_frames:
            raise PilotIntegrityError(f"Missing feature frame for {location_id}.")
        for split in split_names:
            part = eligible_rows(feature_frames[location_id], feature_set, split)
            part["split"] = split
            rows.append(part)
    if not rows:
        return pd.DataFrame()
    return pd.concat(rows, ignore_index=True, sort=False).sort_values(
        ["location_id", "timestamp_utc"], kind="mergesort"
    ).reset_index(drop=True)


def equal_site_weights(rows: pd.DataFrame) -> pd.Series:
    """Assign row weights so every represented site has total weight one."""
    if rows.empty:
        raise PilotIntegrityError("Cannot weight an empty fitting table.")
    counts = rows.groupby("location_id")["location_id"].transform("size")
    if (counts <= 0).any():
        raise PilotIntegrityError("Every fitting site must have nonzero rows.")
    return (1.0 / counts.astype(float)).rename("sample_weight")


def site_weight_totals(rows: pd.DataFrame, weights: pd.Series) -> dict[int, float]:
    frame = pd.DataFrame(
        {
            "location_id": rows["location_id"].to_numpy(),
            "weight": weights.to_numpy(),
        }
    )
    return {
        int(location_id): float(total)
        for location_id, total in frame.groupby("location_id")["weight"].sum().items()
    }


def macro_site_mae(
    y_true: Iterable[float],
    y_pred: Iterable[float],
    location_ids: Iterable[int],
) -> tuple[float, dict[int, float]]:
    """Calculate site-specific MAE and their unweighted mean."""
    frame = pd.DataFrame(
        {
            "actual": np.asarray(list(y_true), dtype=float),
            "prediction": np.asarray(list(y_pred), dtype=float),
            "location_id": np.asarray(list(location_ids)),
        }
    )
    if frame.empty:
        raise PilotIntegrityError("Cannot score an empty validation table.")
    scores = {
        int(location_id): float(
            np.mean(np.abs(group["prediction"] - group["actual"]))
        )
        for location_id, group in frame.groupby("location_id")
    }
    return float(np.mean(list(scores.values()))), scores


def calculate_metrics(
    actual: Iterable[float],
    prediction: Iterable[float],
    persistence_mae: float,
) -> dict[str, float | int]:
    """Calculate only the frozen pilot metrics."""
    actual_array = np.asarray(list(actual), dtype=float)
    prediction_array = np.asarray(list(prediction), dtype=float)
    if actual_array.size == 0 or actual_array.size != prediction_array.size:
        raise PilotIntegrityError("Metric arrays must be nonempty and equal length.")
    errors = prediction_array - actual_array
    mae = float(np.mean(np.abs(errors)))
    if persistence_mae < 0 or not np.isfinite(persistence_mae):
        raise PilotIntegrityError("Persistence MAE must be finite and nonnegative.")
    skill = math.nan if persistence_mae == 0 else 1.0 - mae / persistence_mae
    return {
        "mae": mae,
        "rmse": float(np.sqrt(np.mean(np.square(errors)))),
        "mean_bias": float(np.mean(errors)),
        "valid_forecast_count": int(actual_array.size),
        "persistence_relative_mae_skill": float(skill),
    }


def transfer_penalty(target_excluded_mae: float, seen_site_mae: float) -> float:
    """Return target-excluded MAE minus seen-site pooled MAE."""
    return float(target_excluded_mae - seen_site_mae)


def assert_common_prediction_timestamps(predictions: pd.DataFrame) -> None:
    """Fail unless every distinct prediction series uses one common evaluation set."""
    if predictions.empty:
        raise PilotIntegrityError("No predictions were produced.")
    required = {"method", "regime", "feature_set", "timestamp_utc"}
    missing = required.difference(predictions.columns)
    if missing:
        raise PilotIntegrityError(
            "Prediction table is missing common-mask columns: "
            + ", ".join(sorted(missing))
        )

    expected_origins: tuple[pd.Timestamp, ...] | None = None
    expected_targets: tuple[pd.Timestamp, ...] | None = None
    expected_actual: np.ndarray | None = None
    reference_label: str | None = None
    group_columns = ["method", "regime", "feature_set"]
    for key, group in predictions.groupby(
        group_columns, sort=True, dropna=False
    ):
        method, regime, feature_set = key
        label = (
            f"method={method!r}, regime={regime!r}, "
            f"feature_set={feature_set!r}"
        )
        ordered = group.copy()
        try:
            ordered["_forecast_origin_utc"] = pd.to_datetime(
                ordered["timestamp_utc"], utc=True, errors="raise"
            )
        except (TypeError, ValueError) as exc:
            raise PilotIntegrityError(
                f"Invalid forecast-origin timestamp for {label}: {exc}"
            ) from exc
        if ordered["_forecast_origin_utc"].isna().any():
            raise PilotIntegrityError(f"Missing forecast-origin timestamp for {label}.")
        ordered = ordered.sort_values("_forecast_origin_utc", kind="mergesort")
        if ordered["_forecast_origin_utc"].duplicated().any():
            raise PilotIntegrityError(
                f"Duplicate forecast-origin timestamp within {label}."
            )
        origins = tuple(ordered["_forecast_origin_utc"].tolist())

        targets: tuple[pd.Timestamp, ...] | None = None
        if "target_timestamp_utc" in ordered.columns:
            try:
                parsed_targets = pd.to_datetime(
                    ordered["target_timestamp_utc"], utc=True, errors="raise"
                )
            except (TypeError, ValueError) as exc:
                raise PilotIntegrityError(
                    f"Invalid target timestamp for {label}: {exc}"
                ) from exc
            if parsed_targets.isna().any():
                raise PilotIntegrityError(f"Missing target timestamp for {label}.")
            if parsed_targets.duplicated().any():
                raise PilotIntegrityError(
                    f"Duplicate target timestamp within {label}."
                )
            targets = tuple(parsed_targets.tolist())

        actual: np.ndarray | None = None
        if "actual_pm25" in ordered.columns:
            try:
                actual = pd.to_numeric(
                    ordered["actual_pm25"], errors="raise"
                ).to_numpy(dtype=float)
            except (TypeError, ValueError) as exc:
                raise PilotIntegrityError(
                    f"Invalid actual_pm25 value for {label}: {exc}"
                ) from exc

        if expected_origins is None:
            expected_origins = origins
            expected_targets = targets
            expected_actual = actual
            reference_label = label
            continue
        if origins != expected_origins:
            raise PilotIntegrityError(
                f"Forecast-origin timestamps for {label} differ from "
                f"reference series {reference_label}."
            )
        if targets != expected_targets:
            raise PilotIntegrityError(
                f"Target timestamps for {label} differ from "
                f"reference series {reference_label}."
            )
        if actual is not None and expected_actual is not None and not np.array_equal(
            actual, expected_actual, equal_nan=True
        ):
            raise PilotIntegrityError(
                f"actual_pm25 values for {label} differ from "
                f"reference series {reference_label}."
            )


def deterministic_sort(frame: pd.DataFrame, columns: list[str]) -> pd.DataFrame:
    """Return stable deterministic output ordering."""
    return frame.sort_values(columns, kind="mergesort").reset_index(drop=True)
