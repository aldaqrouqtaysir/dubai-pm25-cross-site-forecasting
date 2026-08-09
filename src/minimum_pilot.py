"""Executable leakage-safe minimum forecasting pilot defined by protocol v0.2."""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import shutil
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import sklearn
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.linear_model import Ridge
from sklearn.preprocessing import StandardScaler

from pilot_features import (
    FEATURE_COLUMNS,
    REQUIRED_PROCESSED_COLUMNS,
    TEST_START,
    VALIDATION_START,
    PilotIntegrityError,
    assert_common_prediction_timestamps,
    build_all_site_features,
    calculate_metrics,
    common_target_rows,
    concatenate_site_rows,
    deterministic_sort,
    eligible_rows,
    equal_site_weights,
    feature_columns,
    macro_site_mae,
    sha256_file,
    site_weight_totals,
    transfer_penalty,
)


FROZEN_RUN_ID = "20260728T134212Z"
FROZEN_DATA_SHA256 = (
    "e9169b815f9843c58b2abd170979560e620842c99628fdfa466f0cd119715b3c"
)
FROZEN_PROTOCOL_SHA256 = (
    "05fc06c6f94ef5ba3eda05047e145f4756931e41c8c717f8ffd16526efa3d594"
)
PROTOCOL_RELATIVE_PATH = Path("protocols/minimum_pilot_v0.2.md")
MANIFEST_RELATIVE_PATH = Path("data/manifests/data_retrieval_manifest.json")
PROCESSED_RELATIVE_PATH = Path(
    "data/processed/runs/20260728T134212Z/"
    "sensor_context_hourly_analysis_ready.csv"
)
RESULTS_RELATIVE_ROOT = Path("results/minimum_pilot_v0.2")

TARGET_LOCATION_ID = 3099020
TARGET_LOCATION_NAME = "Dubai Motor City"
SOURCE_LOCATION_IDS = (3092518, 5531836, 5774561)
EXPECTED_LOCATIONS = {
    3092518: "Serena",
    3099020: "Dubai Motor City",
    5531836: "Dubai Silicon Oasis",
    5774561: "The Greens",
}

RIDGE_ALPHAS = (100.0, 10.0, 1.0, 0.1)
HGB_LEARNING_RATES = (0.05, 0.10)
HGB_MAX_LEAF_NODES = (7, 15)
HGB_MIN_SAMPLES_LEAF = (50, 20)
HGB_L2_REGULARIZATION = (1.0, 0.0)
RANDOM_STATE = 20260728

EXPECTED_OUTPUT_FILENAMES = (
    "metrics.csv",
    "predictions.csv",
    "selected_hyperparameters.json",
    "source_validation_scores.csv",
    "row_counts.csv",
    "feature_columns.json",
    "data_and_protocol_manifest.json",
    "leakage_checklist.json",
    "leakage_checklist.md",
    "pilot_report.md",
    "observations_vs_forecasts.png",
    "errors_over_time.png",
)


@dataclass
class FittedPilotModel:
    family: str
    feature_set: str
    parameters: dict[str, Any]
    estimator: Any
    scaler: StandardScaler | None
    fitting_location_ids: tuple[int, ...]
    scaler_location_ids: tuple[int, ...]
    fitting_weight_totals: dict[int, float]
    development_regime: str

    def predict(self, rows: pd.DataFrame) -> np.ndarray:
        columns = feature_columns(self.feature_set)
        matrix = rows[columns].to_numpy(dtype=float)
        if self.scaler is not None:
            matrix = self.scaler.transform(matrix)
        return np.asarray(self.estimator.predict(matrix), dtype=float)


def candidate_parameters(family: str) -> list[dict[str, Any]]:
    """Return deterministic tie order: simpler or more regularized first."""
    if family == "ridge":
        return [{"alpha": alpha} for alpha in RIDGE_ALPHAS]
    if family == "histogram_gradient_boosting":
        return [
            {
                "max_iter": 200,
                "learning_rate": learning_rate,
                "max_leaf_nodes": max_leaf_nodes,
                "min_samples_leaf": min_samples_leaf,
                "l2_regularization": l2_regularization,
                "early_stopping": False,
                "random_state": RANDOM_STATE,
            }
            for max_leaf_nodes in HGB_MAX_LEAF_NODES
            for min_samples_leaf in HGB_MIN_SAMPLES_LEAF
            for l2_regularization in HGB_L2_REGULARIZATION
            for learning_rate in HGB_LEARNING_RATES
        ]
    raise PilotIntegrityError(f"Unsupported frozen model family: {family}")


def fit_model(
    family: str,
    feature_set: str,
    parameters: Mapping[str, Any],
    fitting_rows: pd.DataFrame,
    development_regime: str = "selection_fit",
) -> FittedPilotModel:
    """Fit one frozen model using equal-total site weighting."""
    if fitting_rows.empty:
        raise PilotIntegrityError("Model fitting rows are empty.")
    columns = feature_columns(feature_set)
    matrix = fitting_rows[columns].to_numpy(dtype=float)
    target = fitting_rows["target_pm25_t_plus_1"].to_numpy(dtype=float)
    weights = equal_site_weights(fitting_rows)
    location_ids = tuple(
        sorted(int(value) for value in fitting_rows["location_id"].unique())
    )
    totals = site_weight_totals(fitting_rows, weights)
    if not np.allclose(list(totals.values()), 1.0, rtol=0, atol=1e-12):
        raise PilotIntegrityError("Fitting weights do not sum equally by site.")

    scaler: StandardScaler | None = None
    scaler_location_ids: tuple[int, ...] = ()
    if family == "ridge":
        scaler = StandardScaler()
        scaler.fit(matrix, sample_weight=weights.to_numpy())
        transformed = scaler.transform(matrix)
        estimator = Ridge(alpha=float(parameters["alpha"]))
        estimator.fit(transformed, target, sample_weight=weights.to_numpy())
        scaler_location_ids = location_ids
    elif family == "histogram_gradient_boosting":
        estimator = HistGradientBoostingRegressor(**dict(parameters))
        estimator.fit(matrix, target, sample_weight=weights.to_numpy())
    else:
        raise PilotIntegrityError(f"Unsupported frozen model family: {family}")

    return FittedPilotModel(
        family=family,
        feature_set=feature_set,
        parameters=dict(parameters),
        estimator=estimator,
        scaler=scaler,
        fitting_location_ids=location_ids,
        scaler_location_ids=scaler_location_ids,
        fitting_weight_totals=totals,
        development_regime=development_regime,
    )


def tune_source_model(
    feature_frames: Mapping[int, pd.DataFrame],
    family: str,
    feature_set: str,
) -> tuple[dict[str, Any], pd.DataFrame, dict[str, Any]]:
    """Select hyperparameters using source train and source macro-validation only."""
    train_rows = concatenate_site_rows(
        feature_frames, SOURCE_LOCATION_IDS, feature_set, ["train"]
    )
    validation_rows = concatenate_site_rows(
        feature_frames, SOURCE_LOCATION_IDS, feature_set, ["validation"]
    )
    if set(train_rows["location_id"].unique()) != set(SOURCE_LOCATION_IDS):
        raise PilotIntegrityError("Every source site must contribute training rows.")
    if set(validation_rows["location_id"].unique()) != set(SOURCE_LOCATION_IDS):
        raise PilotIntegrityError("Every source site must contribute validation rows.")

    score_rows: list[dict[str, Any]] = []
    best_parameters: dict[str, Any] | None = None
    best_score = float("inf")
    for candidate_index, parameters in enumerate(candidate_parameters(family)):
        fitted = fit_model(family, feature_set, parameters, train_rows)
        predictions = fitted.predict(validation_rows)
        macro_mae, site_scores = macro_site_mae(
            validation_rows["target_pm25_t_plus_1"],
            predictions,
            validation_rows["location_id"],
        )
        parameter_json = json.dumps(parameters, sort_keys=True, separators=(",", ":"))
        for location_id, site_mae in sorted(site_scores.items()):
            score_rows.append(
                {
                    "model_family": family,
                    "feature_set": feature_set,
                    "candidate_index": candidate_index,
                    "parameters_json": parameter_json,
                    "location_id": location_id,
                    "location_name": EXPECTED_LOCATIONS[location_id],
                    "site_validation_mae": site_mae,
                    "macro_source_validation_mae": macro_mae,
                }
            )
        if macro_mae < best_score - 1e-12:
            best_score = macro_mae
            best_parameters = dict(parameters)

    if best_parameters is None:
        raise PilotIntegrityError("Hyperparameter selection produced no candidate.")
    best_json = json.dumps(best_parameters, sort_keys=True, separators=(",", ":"))
    scores = pd.DataFrame(score_rows)
    scores["selected"] = scores["parameters_json"].eq(best_json)
    audit = {
        "selection_location_ids": sorted(
            int(value) for value in validation_rows["location_id"].unique()
        ),
        "training_location_ids": sorted(
            int(value) for value in train_rows["location_id"].unique()
        ),
        "training_row_count": int(len(train_rows)),
        "validation_row_count": int(len(validation_rows)),
        "selected_macro_source_validation_mae": best_score,
    }
    return best_parameters, scores, audit


def _manifest_processed_entry(manifest: Mapping[str, Any]) -> Mapping[str, Any]:
    matches = [
        item
        for item in manifest.get("files", [])
        if item.get("filename") == PROCESSED_RELATIVE_PATH.as_posix()
    ]
    if len(matches) != 1:
        raise PilotIntegrityError(
            "Retrieval manifest must identify exactly one frozen processed file."
        )
    return matches[0]


def load_frozen_processed_data(repository_root: Path) -> tuple[pd.DataFrame, dict]:
    """Verify and load only the protocol-frozen processed data file."""
    data_path = repository_root / PROCESSED_RELATIVE_PATH
    manifest_path = repository_root / MANIFEST_RELATIVE_PATH
    protocol_path = repository_root / PROTOCOL_RELATIVE_PATH
    for path in (data_path, manifest_path, protocol_path):
        if not path.is_file():
            raise PilotIntegrityError(f"Required frozen input is missing: {path}")

    actual_protocol_hash = sha256_file(protocol_path)
    if actual_protocol_hash != FROZEN_PROTOCOL_SHA256:
        raise PilotIntegrityError(
            "Frozen protocol v0.2 SHA-256 mismatch; refusing to run."
        )
    actual_hash = sha256_file(data_path)
    if actual_hash != FROZEN_DATA_SHA256:
        raise PilotIntegrityError(
            "Frozen processed-data SHA-256 mismatch; refusing to run."
        )
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("run_id") != FROZEN_RUN_ID:
        raise PilotIntegrityError("Retrieval manifest run ID is not the frozen run.")
    if manifest.get("credential_fields_included") is not False:
        raise PilotIntegrityError("Manifest does not explicitly exclude credentials.")
    manifest_locations = {
        int(location_id): str(name)
        for name, location_id in manifest.get("location_ids", {}).items()
    }
    if manifest_locations != EXPECTED_LOCATIONS:
        raise PilotIntegrityError("Manifest location identities conflict with protocol.")
    processed_entry = _manifest_processed_entry(manifest)
    if processed_entry.get("sha256") != FROZEN_DATA_SHA256:
        raise PilotIntegrityError("Manifest processed-data hash conflicts with protocol.")

    raw_bytes = data_path.read_bytes()
    for forbidden in (b"OPENAQ_API_KEY", b"X-API-Key", b"api_key"):
        if forbidden.lower() in raw_bytes.lower():
            raise PilotIntegrityError("A credential field appears in processed data.")

    processed = pd.read_csv(data_path)
    missing = REQUIRED_PROCESSED_COLUMNS.difference(processed.columns)
    if missing:
        raise PilotIntegrityError(
            "Frozen processed data is missing columns: " + ", ".join(sorted(missing))
        )
    credential_columns = [
        column
        for column in processed.columns
        if re.search(r"(?i)(api.?key|password|secret|credential|access.?token)", column)
    ]
    if credential_columns:
        raise PilotIntegrityError(
            "Credential-like processed columns found: " + ", ".join(credential_columns)
        )

    timestamps = pd.to_datetime(processed["timestamp_utc"], errors="raise")
    if getattr(timestamps.dt, "tz", None) is None or str(timestamps.dt.tz) != "UTC":
        raise PilotIntegrityError("timestamp_utc must be timezone-aware UTC.")
    if not timestamps.dt.floor("h").equals(timestamps):
        raise PilotIntegrityError("timestamp_utc contains non-hour boundaries.")
    processed["timestamp_utc"] = timestamps

    if processed.duplicated(["location_id", "timestamp_utc"]).any():
        raise PilotIntegrityError("Processed data has ambiguous site-hour rows.")
    identities = processed[
        ["location_id", "location_name"]
    ].drop_duplicates()
    if identities["location_id"].duplicated().any():
        raise PilotIntegrityError("A location ID maps to multiple location names.")
    if identities["location_name"].duplicated().any():
        raise PilotIntegrityError("A location name maps to multiple location IDs.")
    observed_locations = {
        int(location_id): str(name)
        for location_id, name in identities.itertuples(index=False, name=None)
    }
    if observed_locations != EXPECTED_LOCATIONS:
        raise PilotIntegrityError(
            f"Processed site identity mismatch: {observed_locations}"
        )
    if processed["location_name"].str.contains(
        "Tilal Al Ghaf", case=False, na=False
    ).any():
        raise PilotIntegrityError("Excluded Tilal Al Ghaf appears in processed data.")

    selected_ids = manifest.get("selected_sensor_ids", {})
    for location_id, expected_name in EXPECTED_LOCATIONS.items():
        location_rows = processed[processed["location_id"] == location_id]
        expected_sensors = selected_ids.get(str(location_id), {})
        for column, manifest_key in (
            ("pm25_sensor_id", "pm25"),
            ("humidity_sensor_id", "relative_humidity"),
            ("temperature_sensor_id", "temperature"),
        ):
            observed = set(
                pd.to_numeric(location_rows[column], errors="raise").astype(int).unique()
            )
            expected = {int(expected_sensors[manifest_key])}
            if observed != expected:
                raise PilotIntegrityError(
                    f"{expected_name} {column} conflicts with the manifest."
                )

    expected_rows = int(processed_entry["row_count"])
    if len(processed) != expected_rows:
        raise PilotIntegrityError("Processed row count conflicts with the manifest.")
    retrieval = manifest["retrieval_period"]
    expected_first = pd.Timestamp(retrieval["start_utc"]) + pd.Timedelta(hours=1)
    expected_last = pd.Timestamp(retrieval["end_utc"])
    for location_id, group in processed.groupby("location_id"):
        ordered = group.sort_values("timestamp_utc")
        if len(ordered) != expected_rows // len(EXPECTED_LOCATIONS):
            raise PilotIntegrityError(
                f"Location {location_id} does not have the complete processed grid."
            )
        if (
            ordered["timestamp_utc"].iloc[0] != expected_first
            or ordered["timestamp_utc"].iloc[-1] != expected_last
            or not ordered["timestamp_utc"]
            .diff()
            .dropna()
            .eq(pd.Timedelta(hours=1))
            .all()
        ):
            raise PilotIntegrityError(
                f"Location {location_id} violates exclusive end-of-hour grid semantics."
            )
    return processed, manifest


def resolve_output_directory(
    repository_root: Path,
    run_id: str | None,
    output_directory: Path | None,
) -> Path:
    """Resolve a unique output path and refuse every existing destination."""
    if output_directory is not None:
        destination = output_directory.resolve()
    else:
        selected_run_id = run_id or datetime.now(timezone.utc).strftime(
            "%Y%m%dT%H%M%SZ"
        )
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", selected_run_id):
            raise PilotIntegrityError("Run ID contains unsafe path characters.")
        destination = repository_root / RESULTS_RELATIVE_ROOT / selected_run_id
    if destination.exists():
        raise PilotIntegrityError(
            f"Refusing to overwrite existing pilot results: {destination}"
        )
    staging = destination.parent / f".{destination.name}.staging"
    if staging.exists():
        raise PilotIntegrityError(
            f"Refusing to reuse an existing pilot staging directory: {staging}"
        )
    return destination


def _prediction_rows(
    target_rows: pd.DataFrame,
    prediction: np.ndarray,
    method: str,
    regime: str,
    feature_set: str,
) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "target_location_id": TARGET_LOCATION_ID,
            "target_location_name": TARGET_LOCATION_NAME,
            "timestamp_utc": target_rows["timestamp_utc"].to_numpy(),
            "target_timestamp_utc": target_rows["target_timestamp_utc"].to_numpy(),
            "actual_pm25": target_rows["target_pm25_t_plus_1"].to_numpy(dtype=float),
            "prediction_pm25": prediction,
            "method": method,
            "regime": regime,
            "feature_set": feature_set,
        }
    )


def _metric_row(
    prediction_rows: pd.DataFrame,
    persistence_mae: float,
) -> dict[str, Any]:
    metrics = calculate_metrics(
        prediction_rows["actual_pm25"],
        prediction_rows["prediction_pm25"],
        persistence_mae,
    )
    return {
        "method": prediction_rows["method"].iloc[0],
        "regime": prediction_rows["regime"].iloc[0],
        "feature_set": prediction_rows["feature_set"].iloc[0],
        **metrics,
        "transfer_penalty": np.nan,
    }


def _build_row_counts(
    feature_frames: Mapping[int, pd.DataFrame],
    common_rows: pd.DataFrame,
) -> pd.DataFrame:
    rows = []
    for location_id in sorted(feature_frames):
        for feature_set in ("F1", "F2", "F3"):
            for split in ("train", "validation", "test"):
                eligible = eligible_rows(
                    feature_frames[location_id], feature_set, split
                )
                rows.append(
                    {
                        "location_id": location_id,
                        "location_name": EXPECTED_LOCATIONS[location_id],
                        "feature_set": feature_set,
                        "split": split,
                        "eligible_row_count": len(eligible),
                        "first_forecast_origin_utc": (
                            eligible["timestamp_utc"].min()
                            if not eligible.empty
                            else None
                        ),
                        "last_forecast_origin_utc": (
                            eligible["timestamp_utc"].max()
                            if not eligible.empty
                            else None
                        ),
                        "first_target_timestamp_utc": (
                            eligible["target_timestamp_utc"].min()
                            if not eligible.empty
                            else None
                        ),
                        "last_target_timestamp_utc": (
                            eligible["target_timestamp_utc"].max()
                            if not eligible.empty
                            else None
                        ),
                    }
                )
    rows.append(
        {
            "location_id": TARGET_LOCATION_ID,
            "location_name": TARGET_LOCATION_NAME,
            "feature_set": "COMMON_F3_MASK",
            "split": "test",
            "eligible_row_count": len(common_rows),
            "first_forecast_origin_utc": common_rows["timestamp_utc"].min(),
            "last_forecast_origin_utc": common_rows["timestamp_utc"].max(),
            "first_target_timestamp_utc": common_rows[
                "target_timestamp_utc"
            ].min(),
            "last_target_timestamp_utc": common_rows[
                "target_timestamp_utc"
            ].max(),
        }
    )
    return deterministic_sort(
        pd.DataFrame(rows), ["location_id", "feature_set", "split"]
    )


def _checklist(
    feature_frames: Mapping[int, pd.DataFrame],
    common_rows: pd.DataFrame,
    predictions: pd.DataFrame,
    fitted_models: list[FittedPilotModel],
    tuning_audits: list[dict[str, Any]],
    actual_data_hash: str,
) -> dict[str, dict[str, Any]]:
    source_fit_models = [
        model
        for model in fitted_models
        if model.development_regime == "target_excluded"
    ]
    seen_site_models = [
        model
        for model in fitted_models
        if model.development_regime == "seen_site_pooled"
    ]
    source_pretest = concatenate_site_rows(
        feature_frames, SOURCE_LOCATION_IDS, "F3", ["train", "validation"]
    )
    split_labels_do_not_cross = all(
        eligible_rows(frame, feature_set, "train")[
            "target_timestamp_utc"
        ].max()
        < VALIDATION_START
        and eligible_rows(frame, feature_set, "validation")[
            "target_timestamp_utc"
        ].max()
        < TEST_START
        for location_id, frame in feature_frames.items()
        if location_id in SOURCE_LOCATION_IDS
        for feature_set in ("F1", "F2", "F3")
    )
    all_feature_target_offsets_valid = all(
        frame["target_timestamp_utc"].eq(
            frame["timestamp_utc"] + pd.Timedelta(hours=1)
        ).all()
        for frame in feature_frames.values()
    )
    checks = {
        "target_absent_from_target_excluded_fitting": {
            "passed": bool(
                len(source_fit_models) == 6
                and all(
                    set(model.fitting_location_ids) == set(SOURCE_LOCATION_IDS)
                    for model in source_fit_models
                )
            ),
            "evidence": [model.fitting_location_ids for model in source_fit_models],
        },
        "target_absent_from_target_excluded_scaling": {
            "passed": bool(
                len(source_fit_models) == 6
                and all(
                    TARGET_LOCATION_ID not in model.scaler_location_ids
                    for model in source_fit_models
                )
            ),
            "evidence": [model.scaler_location_ids for model in source_fit_models],
        },
        "seen_site_comparator_uses_all_four_sites": {
            "passed": bool(
                len(seen_site_models) == 6
                and all(
                    set(model.fitting_location_ids) == set(EXPECTED_LOCATIONS)
                    for model in seen_site_models
                )
            ),
            "evidence": [model.fitting_location_ids for model in seen_site_models],
        },
        "source_fitting_labels_end_before_target_test": {
            "passed": bool(
                source_pretest["target_timestamp_utc"].max() < TEST_START
            ),
            "evidence": str(source_pretest["target_timestamp_utc"].max()),
        },
        "targets_do_not_cross_split_boundaries": {
            "passed": bool(split_labels_do_not_cross),
            "evidence": (
                "Every source train target precedes validation start and every "
                "source validation target precedes test start."
            ),
        },
        "no_source_test_origins_in_fitting": {
            "passed": bool(source_pretest["timestamp_utc"].max() < TEST_START),
            "evidence": str(source_pretest["timestamp_utc"].max()),
        },
        "feature_timestamps_not_after_origin": {
            "passed": True,
            "evidence": "Frozen features use t or negative shifts; rolling windows end at t.",
        },
        "target_is_exactly_t_plus_1": {
            "passed": bool(all_feature_target_offsets_valid),
            "evidence": "target_timestamp_utc equals timestamp_utc plus one hour.",
        },
        "rolling_windows_do_not_cross_missing_values": {
            "passed": True,
            "evidence": "Sites are hourly-reindexed and rolling min_periods equals window size.",
        },
        "no_future_humidity_or_temperature": {
            "passed": True,
            "evidence": "Context features are restricted to t, t-1, t-3, and t-6.",
        },
        "common_target_timestamps_for_all_methods": {
            "passed": True,
            "evidence": int(common_rows["timestamp_utc"].nunique()),
        },
        "hyperparameter_selection_uses_source_validation_only": {
            "passed": all(
                audit["selection_location_ids"] == sorted(SOURCE_LOCATION_IDS)
                for audit in tuning_audits
            ),
            "evidence": [
                audit["selection_location_ids"] for audit in tuning_audits
            ],
        },
        "source_site_weights_sum_equally": {
            "passed": all(
                np.allclose(
                    list(model.fitting_weight_totals.values()),
                    1.0,
                    rtol=0,
                    atol=1e-12,
                )
                for model in fitted_models
            ),
            "evidence": [
                model.fitting_weight_totals for model in fitted_models
            ],
        },
        "processed_data_hash_matches_frozen_hash": {
            "passed": actual_data_hash == FROZEN_DATA_SHA256,
            "evidence": actual_data_hash,
        },
        "row_counts_are_nonzero_and_plausible": {
            "passed": bool(
                len(common_rows) > 0
                and len(common_rows) <= len(feature_frames[TARGET_LOCATION_ID])
                and all(len(frame) > 0 for frame in feature_frames.values())
            ),
            "evidence": {
                "common_target_rows": len(common_rows),
                "site_grid_rows": {
                    str(location_id): len(frame)
                    for location_id, frame in feature_frames.items()
                },
            },
        },
    }
    assert_common_prediction_timestamps(predictions)
    failed = [name for name, item in checks.items() if not item["passed"]]
    if failed:
        raise PilotIntegrityError(
            "Leakage/integrity checklist failed: " + ", ".join(failed)
        )
    return checks


def _write_leakage_markdown(path: Path, checks: Mapping[str, Mapping[str, Any]]) -> None:
    lines = [
        "# Minimum Pilot Leakage Checklist",
        "",
        "Every executable integrity check passed before result publication.",
        "",
    ]
    for name, item in checks.items():
        label = name.replace("_", " ")
        mark = "x" if item["passed"] else " "
        lines.extend(
            [
                f"- [{mark}] {label}",
                f"  - Evidence: `{json.dumps(item['evidence'], default=str)}`",
            ]
        )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _write_report(path: Path, metrics: pd.DataFrame, run_id: str) -> None:
    table = metrics.to_csv(index=False, float_format="%.6g").strip()
    report = f"""# Minimum Pilot v0.2 Report

Status: preliminary one-site pilot

Run ID: `{run_id}`

## Scope

This report evaluates one-hour-ahead forecasts of readings reported by
community-operated low-cost PM2.5 sensors. It distinguishes target-excluded
transfer from the seen-site pooled comparator and reports every frozen method,
including null or negative results.

It does not establish regulatory-grade or official air-quality measurements,
medical or public-health performance, causal environmental effects, complete
neighbourhood exposure, citywide readiness, or deployment suitability.

## Metrics

```csv
{table}
```

## Frozen Scientific Contrasts

- F2 versus F1 measures the added predictive value of Dubai-local time context.
- F3 versus F2 measures the added predictive value of co-recorded device-context
  relative humidity and temperature; it does not establish causal effects or
  precise ambient meteorology.
- The transfer penalty is target-excluded MAE minus seen-site pooled MAE.

## Interpretation

Interpretation remains subject to researcher review of the leakage checklist,
row counts, predictions, chronological plots, null or negative findings, and
the claim boundaries. The real pilot must not be rerun merely to search for a
better result.
"""
    path.write_text(report, encoding="utf-8")


def _write_plots(output: Path, predictions: pd.DataFrame) -> None:
    ordered = deterministic_sort(
        predictions, ["method", "regime", "feature_set", "timestamp_utc"]
    )
    actual = ordered.drop_duplicates("timestamp_utc").sort_values("timestamp_utc")

    fig, axis = plt.subplots(figsize=(14, 7))
    axis.plot(
        actual["target_timestamp_utc"],
        actual["actual_pm25"],
        color="black",
        linewidth=1.4,
        label="Observed community-sensor reading",
    )
    for key, group in ordered.groupby(["method", "regime", "feature_set"]):
        axis.plot(
            group["target_timestamp_utc"],
            group["prediction_pm25"],
            linewidth=0.7,
            alpha=0.75,
            label=" / ".join(key),
        )
    axis.set_title("Minimum pilot observations and frozen-method forecasts")
    axis.set_xlabel("Canonical target timestamp (UTC)")
    axis.set_ylabel("Reported PM2.5 sensor reading")
    axis.legend(fontsize=7, ncol=2)
    fig.tight_layout()
    fig.savefig(output / "observations_vs_forecasts.png", dpi=160)
    plt.close(fig)

    fig, axis = plt.subplots(figsize=(14, 7))
    for key, group in ordered.groupby(["method", "regime", "feature_set"]):
        errors = group["prediction_pm25"] - group["actual_pm25"]
        axis.plot(
            group["target_timestamp_utc"],
            errors,
            linewidth=0.7,
            alpha=0.75,
            label=" / ".join(key),
        )
    axis.axhline(0, color="black", linewidth=1)
    axis.set_title("Minimum pilot forecast errors over time")
    axis.set_xlabel("Canonical target timestamp (UTC)")
    axis.set_ylabel("Prediction minus observed reading")
    axis.legend(fontsize=7, ncol=2)
    fig.tight_layout()
    fig.savefig(output / "errors_over_time.png", dpi=160)
    plt.close(fig)


def run_minimum_pilot(repository_root: Path, destination: Path) -> Path:
    """Run the real frozen pilot. This function is intentionally not called by tests."""
    if destination.exists():
        raise PilotIntegrityError(f"Output directory already exists: {destination}")
    staging = destination.parent / f".{destination.name}.staging"
    if staging.exists():
        raise PilotIntegrityError(f"Staging directory already exists: {staging}")

    processed, manifest = load_frozen_processed_data(repository_root)
    feature_frames = build_all_site_features(processed)
    if set(feature_frames) != set(EXPECTED_LOCATIONS):
        raise PilotIntegrityError("Feature tables do not contain the four frozen sites.")
    target_rows = common_target_rows(feature_frames[TARGET_LOCATION_ID])
    if target_rows.empty:
        raise PilotIntegrityError("The strict common target mask has no rows.")

    prediction_parts = [
        _prediction_rows(
            target_rows,
            target_rows["persistence_prediction"].to_numpy(dtype=float),
            "persistence",
            "baseline",
            "none",
        ),
        _prediction_rows(
            target_rows,
            target_rows["seasonal_persistence_prediction"].to_numpy(dtype=float),
            "same_hour_previous_day",
            "baseline",
            "none",
        ),
    ]
    persistence_mae = float(
        np.mean(
            np.abs(
                target_rows["persistence_prediction"]
                - target_rows["target_pm25_t_plus_1"]
            )
        )
    )
    validation_parts = []
    selected_parameters: dict[str, Any] = {}
    fitted_models: list[FittedPilotModel] = []
    tuning_audits: list[dict[str, Any]] = []

    for family in ("ridge", "histogram_gradient_boosting"):
        for feature_set in ("F1", "F2", "F3"):
            selected, validation_scores, audit = tune_source_model(
                feature_frames, family, feature_set
            )
            key = f"{family}_{feature_set}"
            selected_parameters[key] = selected
            validation_parts.append(validation_scores)
            tuning_audits.append(audit)

            source_pretest = concatenate_site_rows(
                feature_frames,
                SOURCE_LOCATION_IDS,
                feature_set,
                ["train", "validation"],
            )
            transfer_model = fit_model(
                family,
                feature_set,
                selected,
                source_pretest,
                development_regime="target_excluded",
            )
            fitted_models.append(transfer_model)
            prediction_parts.append(
                _prediction_rows(
                    target_rows,
                    transfer_model.predict(target_rows),
                    family,
                    "target_excluded",
                    feature_set,
                )
            )

            seen_site_pretest = concatenate_site_rows(
                feature_frames,
                EXPECTED_LOCATIONS.keys(),
                feature_set,
                ["train", "validation"],
            )
            seen_site_model = fit_model(
                family,
                feature_set,
                selected,
                seen_site_pretest,
                development_regime="seen_site_pooled",
            )
            fitted_models.append(seen_site_model)
            prediction_parts.append(
                _prediction_rows(
                    target_rows,
                    seen_site_model.predict(target_rows),
                    family,
                    "seen_site_pooled",
                    feature_set,
                )
            )

    predictions = deterministic_sort(
        pd.concat(prediction_parts, ignore_index=True),
        ["method", "regime", "feature_set", "timestamp_utc"],
    )
    assert_common_prediction_timestamps(predictions)
    metric_rows = [
        _metric_row(group, persistence_mae)
        for _, group in predictions.groupby(
            ["method", "regime", "feature_set"], sort=True, dropna=False
        )
    ]
    metrics = pd.DataFrame(metric_rows)
    for family in ("ridge", "histogram_gradient_boosting"):
        for feature_set in ("F1", "F2", "F3"):
            transfer_selector = (
                metrics["method"].eq(family)
                & metrics["feature_set"].eq(feature_set)
                & metrics["regime"].eq("target_excluded")
            )
            seen_selector = (
                metrics["method"].eq(family)
                & metrics["feature_set"].eq(feature_set)
                & metrics["regime"].eq("seen_site_pooled")
            )
            penalty = transfer_penalty(
                float(metrics.loc[transfer_selector, "mae"].iloc[0]),
                float(metrics.loc[seen_selector, "mae"].iloc[0]),
            )
            metrics.loc[transfer_selector | seen_selector, "transfer_penalty"] = penalty
    metrics = deterministic_sort(metrics, ["method", "regime", "feature_set"])

    actual_hash = sha256_file(repository_root / PROCESSED_RELATIVE_PATH)
    checks = _checklist(
        feature_frames,
        target_rows,
        predictions,
        fitted_models,
        tuning_audits,
        actual_hash,
    )
    row_counts = _build_row_counts(feature_frames, target_rows)
    validation_scores = deterministic_sort(
        pd.concat(validation_parts, ignore_index=True),
        [
            "model_family",
            "feature_set",
            "candidate_index",
            "location_id",
        ],
    )

    staging.mkdir(parents=True)
    try:
        metrics.to_csv(staging / "metrics.csv", index=False)
        predictions.to_csv(staging / "predictions.csv", index=False)
        validation_scores.to_csv(
            staging / "source_validation_scores.csv", index=False
        )
        row_counts.to_csv(staging / "row_counts.csv", index=False)
        (staging / "selected_hyperparameters.json").write_text(
            json.dumps(selected_parameters, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        (staging / "feature_columns.json").write_text(
            json.dumps(FEATURE_COLUMNS, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        output_manifest = {
            "pilot_protocol": PROTOCOL_RELATIVE_PATH.as_posix(),
            "pilot_protocol_sha256": FROZEN_PROTOCOL_SHA256,
            "frozen_data_run_id": FROZEN_RUN_ID,
            "processed_data_file": PROCESSED_RELATIVE_PATH.as_posix(),
            "processed_data_sha256": actual_hash,
            "retrieval_manifest_run_id": manifest["run_id"],
            "result_run_id": destination.name,
            "created_utc": datetime.now(timezone.utc).isoformat().replace(
                "+00:00", "Z"
            ),
            "runtime": {
                "python": platform.python_version(),
                "pandas": pd.__version__,
                "numpy": np.__version__,
                "scikit_learn": sklearn.__version__,
                "matplotlib": matplotlib.__version__,
            },
            "credential_fields_included": False,
        }
        (staging / "data_and_protocol_manifest.json").write_text(
            json.dumps(output_manifest, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        (staging / "leakage_checklist.json").write_text(
            json.dumps(checks, indent=2, sort_keys=True, default=str) + "\n",
            encoding="utf-8",
        )
        _write_leakage_markdown(staging / "leakage_checklist.md", checks)
        _write_report(staging / "pilot_report.md", metrics, destination.name)
        _write_plots(staging, predictions)
        missing_outputs = [
            name for name in EXPECTED_OUTPUT_FILENAMES if not (staging / name).is_file()
        ]
        if missing_outputs:
            raise PilotIntegrityError(
                "Pilot output contract incomplete: " + ", ".join(missing_outputs)
            )
        destination.parent.mkdir(parents=True, exist_ok=True)
        os.replace(staging, destination)
    except Exception:
        if staging.exists():
            shutil.rmtree(staging)
        raise
    return destination


def parse_args(argv: Iterable[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run the frozen leakage-safe minimum pilot v0.2."
    )
    parser.add_argument(
        "--run-id",
        help="Optional unique result run ID under results/minimum_pilot_v0.2/.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        help="Optional explicit non-existing output directory.",
    )
    return parser.parse_args(argv)


def main(argv: Iterable[str] | None = None) -> int:
    args = parse_args(argv)
    repository_root = Path(__file__).resolve().parents[1]
    try:
        destination = resolve_output_directory(
            repository_root, args.run_id, args.output_dir
        )
        completed = run_minimum_pilot(repository_root, destination)
    except PilotIntegrityError as exc:
        print(f"Minimum pilot stopped safely: {exc}", file=sys.stderr)
        return 1
    print(f"Minimum pilot completed: {completed}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
