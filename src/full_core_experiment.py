"""Executable implementation of frozen full-core experiment protocol v0.2."""

from __future__ import annotations

import argparse
import json
import math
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

import full_core_analysis as analysis
import minimum_pilot as pilot
from pilot_features import (
    FEATURE_COLUMNS,
    TEST_START,
    VALIDATION_START,
    PilotIntegrityError,
    deterministic_sort,
    equal_site_weights,
    macro_site_mae,
    sha256_file,
    site_weight_totals,
)


FROZEN_RUN_ID = "20260728T134212Z"
FROZEN_DATA_SHA256 = (
    "e9169b815f9843c58b2abd170979560e620842c99628fdfa466f0cd119715b3c"
)
FROZEN_RAW_LONG_SHA256 = (
    "ea3d1be0bb095077ccba7ceb27759d074575ce871520cc6dc2b7615b0cff722c"
)
FROZEN_PROTOCOL_SHA256 = (
    "ad783546f850ae200cba7ca2baa5527268f7a2c60645e13e69ee9e9a3801a1d3"
)
PROTOCOL_RELATIVE_PATH = Path("protocols/full_core_experiment_v0.2.md")
PROCESSED_RELATIVE_PATH = pilot.PROCESSED_RELATIVE_PATH
RAW_LONG_RELATIVE_PATH = Path(
    "data/raw/runs/20260728T134212Z/openaq_sensor_context_hourly_long.csv"
)
AUTHORITATIVE_RELATIVE_PATH = Path(
    "results/minimum_pilot_v0.2/first-frozen-run"
)
AUTHORITATIVE_FILE_SHA256 = {
    "data_and_protocol_manifest.json": "1e209fb9d3c928cb2a20300a4f0380762c669658f30bac7e9dcc1cc44f6d9e62",
    "errors_over_time.png": "d54d43d28dc2df8ee8b79a5cb83f78f6a1f9c15b65b4292827f12992291b6e92",
    "feature_columns.json": "c28af77e046a72818958c3bf44d54ddb071f9261df97066a594b86d3c2b40b6f",
    "leakage_checklist.json": "a8b9d75f1360baf34ba4633011c2d06397d1332375d04431108541a30a8ca3f1",
    "leakage_checklist.md": "c1cd12a5782717a288f14d3af37cd9ffef203c23eac03946df18a3cff5327719",
    "metrics.csv": "085420ea3472b5cd37e1b998d9f8975edc2c23938a0594c4517aad1c9b1f916f",
    "observations_vs_forecasts.png": "d47fc302ffdea9503cb0522954522fbecb20baeee24980c0816848897505cc4e",
    "pilot_report.md": "08b443bb38786aeccbbefcc0b29f7ada7eb6c60f29a5d28b17fbdac38070245c",
    "predictions.csv": "3e6f127cc044f9793009086cb898086e8734dd9989ff5e9f3a6048d2d2a29c27",
    "row_counts.csv": "bf6b97a627d4b3675ff839c51dfa89c54ca2c3582823cd19038e62414ec76f0b",
    "selected_hyperparameters.json": "19197e45447eec625f7d4e4fc55b1f6063c19c69a7e82de50692d2a39b483692",
    "source_validation_scores.csv": "287ffc08b0eb890ab196070c476cc44e67eebf590c9c6d241a08f75cac44e889",
}
RESULTS_RELATIVE_ROOT = Path("results/full_core_experiment_v0.2")

EXPECTED_OUTPUT_FILENAMES = (
    "site_horizon_metrics.csv",
    "predictions.csv",
    "selected_hyperparameters.json",
    "source_validation_scores.csv",
    "row_counts.csv",
    "transfer_penalties.csv",
    "macro_summary.csv",
    "bootstrap_intervals.csv",
    "sensitivity_results.csv",
    "reproduction_gate.json",
    "reproduction_gate.md",
    "leakage_checklist.json",
    "leakage_checklist.md",
    "data_and_protocol_manifest.json",
    "full_core_report.md",
    "site_horizon_skill_plot.png",
    "transfer_penalty_plot.png",
)


@dataclass
class FoldResult:
    predictions: pd.DataFrame
    validation_scores: pd.DataFrame
    selected_parameters: dict[str, Any]
    row_counts: pd.DataFrame
    audits: list[dict[str, Any]]


def resolve_output_directory(repository_root: Path, run_id: str | None) -> Path:
    selected = run_id or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", selected):
        raise PilotIntegrityError("Run ID contains unsafe path characters.")
    destination = repository_root / RESULTS_RELATIVE_ROOT / selected
    staging = destination.parent / f".{destination.name}.staging"
    if destination.exists():
        raise PilotIntegrityError(f"Refusing to overwrite results: {destination}")
    if staging.exists():
        raise PilotIntegrityError(f"Refusing to reuse staging: {staging}")
    return destination


def load_frozen_inputs(
    repository_root: Path,
) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, Any]]:
    """Verify every frozen identity before loading primary and raw data."""
    protocol_path = repository_root / PROTOCOL_RELATIVE_PATH
    if not protocol_path.is_file():
        raise PilotIntegrityError("Full-core protocol v0.2 is missing.")
    if sha256_file(protocol_path) != FROZEN_PROTOCOL_SHA256:
        raise PilotIntegrityError(
            "Full-core protocol v0.2 SHA-256 mismatch; refusing to run."
        )
    processed, manifest = pilot.load_frozen_processed_data(repository_root)
    if sha256_file(repository_root / PROCESSED_RELATIVE_PATH) != FROZEN_DATA_SHA256:
        raise PilotIntegrityError("Frozen processed data hash mismatch.")
    raw_path = repository_root / RAW_LONG_RELATIVE_PATH
    if not raw_path.is_file():
        raise PilotIntegrityError(
            "Frozen raw long table is required for flatline sensitivity."
        )
    if sha256_file(raw_path) != FROZEN_RAW_LONG_SHA256:
        raise PilotIntegrityError("Frozen raw long table hash mismatch.")
    raw_long = pd.read_csv(raw_path)
    if manifest.get("run_id") != FROZEN_RUN_ID:
        raise PilotIntegrityError("Frozen retrieval manifest run ID mismatch.")
    return processed, raw_long, manifest


def tune_source_model(
    feature_frames: Mapping[int, pd.DataFrame],
    source_ids: tuple[int, ...],
    family: str,
    feature_set: str,
    *,
    target_location_id: int,
    horizon_hours: int,
) -> tuple[dict[str, Any], pd.DataFrame, dict[str, Any]]:
    """Select using unweighted source-site validation MAE only."""
    train_rows = analysis.concatenate_horizon_rows(
        feature_frames, source_ids, feature_set, ["train"]
    )
    validation_rows = analysis.concatenate_horizon_rows(
        feature_frames, source_ids, feature_set, ["validation"]
    )
    if set(train_rows["location_id"]) != set(source_ids):
        raise PilotIntegrityError("Every source must contribute training rows.")
    if set(validation_rows["location_id"]) != set(source_ids):
        raise PilotIntegrityError("Every source must contribute validation rows.")

    score_rows: list[dict[str, Any]] = []
    best_parameters: dict[str, Any] | None = None
    best_score = float("inf")
    for candidate_index, parameters in enumerate(
        pilot.candidate_parameters(family)
    ):
        fitted = pilot.fit_model(
            family,
            feature_set,
            parameters,
            train_rows,
            development_regime="selection_fit",
        )
        prediction = fitted.predict(validation_rows)
        macro_mae, site_scores = macro_site_mae(
            validation_rows["target_pm25"],
            prediction,
            validation_rows["location_id"],
        )
        parameter_json = json.dumps(parameters, sort_keys=True, separators=(",", ":"))
        for location_id, site_mae in sorted(site_scores.items()):
            score_rows.append(
                {
                    "target_location_id": target_location_id,
                    "target_location_name": analysis.LOCATION_NAMES[
                        target_location_id
                    ],
                    "horizon_hours": horizon_hours,
                    "model_family": family,
                    "feature_set": feature_set,
                    "candidate_index": candidate_index,
                    "parameters_json": parameter_json,
                    "source_location_id": location_id,
                    "source_location_name": analysis.LOCATION_NAMES[location_id],
                    "site_validation_mae": site_mae,
                    "macro_source_validation_mae": macro_mae,
                }
            )
        # Candidate order is the frozen exact-tie order.
        if macro_mae < best_score - 1e-12:
            best_score = macro_mae
            best_parameters = dict(parameters)
    if best_parameters is None:
        raise PilotIntegrityError("Source-only selection produced no candidate.")
    selected_json = json.dumps(best_parameters, sort_keys=True, separators=(",", ":"))
    scores = pd.DataFrame(score_rows)
    scores["selected"] = scores["parameters_json"].eq(selected_json)
    audit = {
        "target_location_id": target_location_id,
        "horizon_hours": horizon_hours,
        "model_family": family,
        "feature_set": feature_set,
        "selection_location_ids": list(source_ids),
        "training_location_ids": list(source_ids),
        "training_row_count": int(len(train_rows)),
        "validation_row_count": int(len(validation_rows)),
        "selected_macro_source_validation_mae": best_score,
    }
    return best_parameters, scores, audit


def _row_count_table(
    frames: Mapping[int, pd.DataFrame],
    target_location_id: int,
    horizon_hours: int,
    common_rows: pd.DataFrame,
) -> pd.DataFrame:
    rows = []
    for location_id in sorted(frames):
        for feature_set in analysis.FEATURE_SETS:
            for split in ("train", "validation", "test"):
                eligible = analysis.horizon_eligible_rows(
                    frames[location_id], feature_set, split
                )
                rows.append(
                    {
                        "target_location_id": target_location_id,
                        "horizon_hours": horizon_hours,
                        "row_location_id": location_id,
                        "row_location_name": analysis.LOCATION_NAMES[location_id],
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
            "target_location_id": target_location_id,
            "horizon_hours": horizon_hours,
            "row_location_id": target_location_id,
            "row_location_name": analysis.LOCATION_NAMES[target_location_id],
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
        pd.DataFrame(rows),
        [
            "target_location_id",
            "horizon_hours",
            "row_location_id",
            "feature_set",
            "split",
        ],
    )


def run_fold(
    feature_frames: Mapping[int, pd.DataFrame],
    target_location_id: int,
    horizon_hours: int,
) -> FoldResult:
    """Fit and predict all fourteen frozen methods for one fold."""
    source_ids = analysis.source_location_ids(target_location_id)
    target_rows = analysis.common_target_rows(
        feature_frames[target_location_id], horizon_hours
    )
    if target_rows.empty:
        raise PilotIntegrityError("Strict common target mask has no rows.")

    prediction_parts = [
        analysis.prediction_rows(
            target_rows,
            target_rows["persistence_prediction"],
            target_location_id=target_location_id,
            horizon_hours=horizon_hours,
            method="persistence",
            regime="baseline",
            feature_set="none",
        ),
        analysis.prediction_rows(
            target_rows,
            target_rows["seasonal_persistence_prediction"],
            target_location_id=target_location_id,
            horizon_hours=horizon_hours,
            method="same_hour_previous_day",
            regime="baseline",
            feature_set="none",
        ),
    ]
    validation_parts = []
    selected_parameters: dict[str, Any] = {}
    audits: list[dict[str, Any]] = []

    for family in analysis.MODEL_FAMILIES:
        for feature_set in analysis.FEATURE_SETS:
            selected, validation, audit = tune_source_model(
                feature_frames,
                source_ids,
                family,
                feature_set,
                target_location_id=target_location_id,
                horizon_hours=horizon_hours,
            )
            key = f"{family}_{feature_set}"
            selected_parameters[key] = selected
            validation_parts.append(validation)
            audits.append(audit)

            source_pretest = analysis.concatenate_horizon_rows(
                feature_frames,
                source_ids,
                feature_set,
                ["train", "validation"],
            )
            transfer_model = pilot.fit_model(
                family,
                feature_set,
                selected,
                source_pretest,
                development_regime="target_excluded",
            )
            if set(transfer_model.fitting_location_ids) != set(source_ids):
                raise PilotIntegrityError("Target entered target-excluded fitting.")
            if target_location_id in transfer_model.scaler_location_ids:
                raise PilotIntegrityError("Target entered target-excluded scaling.")
            prediction_parts.append(
                analysis.prediction_rows(
                    target_rows,
                    transfer_model.predict(target_rows),
                    target_location_id=target_location_id,
                    horizon_hours=horizon_hours,
                    method=family,
                    regime="target_excluded",
                    feature_set=feature_set,
                )
            )

            seen_pretest = analysis.concatenate_horizon_rows(
                feature_frames,
                analysis.TARGET_LOCATION_IDS,
                feature_set,
                ["train", "validation"],
            )
            seen_model = pilot.fit_model(
                family,
                feature_set,
                selected,
                seen_pretest,
                development_regime="seen_site_pooled",
            )
            prediction_parts.append(
                analysis.prediction_rows(
                    target_rows,
                    seen_model.predict(target_rows),
                    target_location_id=target_location_id,
                    horizon_hours=horizon_hours,
                    method=family,
                    regime="seen_site_pooled",
                    feature_set=feature_set,
                )
            )
            for regime, model, expected_ids in (
                ("target_excluded", transfer_model, source_ids),
                ("seen_site_pooled", seen_model, analysis.TARGET_LOCATION_IDS),
            ):
                totals = model.fitting_weight_totals
                if set(totals) != set(expected_ids) or not np.allclose(
                    list(totals.values()), 1.0, rtol=0, atol=1e-12
                ):
                    raise PilotIntegrityError(
                        f"Unequal site weighting in {regime} fit."
                    )

    predictions = deterministic_sort(
        pd.concat(prediction_parts, ignore_index=True),
        [*analysis.PREDICTION_SERIES_COLUMNS, "timestamp_utc"],
    )
    analysis.assert_full_core_prediction_integrity(predictions)
    validation_scores = deterministic_sort(
        pd.concat(validation_parts, ignore_index=True),
        [
            "target_location_id",
            "horizon_hours",
            "model_family",
            "feature_set",
            "candidate_index",
            "source_location_id",
        ],
    )
    return FoldResult(
        predictions=predictions,
        validation_scores=validation_scores,
        selected_parameters=selected_parameters,
        row_counts=_row_count_table(
            feature_frames, target_location_id, horizon_hours, target_rows
        ),
        audits=audits,
    )


def _pilot_format_predictions(predictions: pd.DataFrame) -> pd.DataFrame:
    columns = [
        "target_location_id",
        "target_location_name",
        "timestamp_utc",
        "target_timestamp_utc",
        "actual_pm25",
        "prediction_pm25",
        "method",
        "regime",
        "feature_set",
    ]
    return predictions[columns].copy()


def _pilot_format_metrics(predictions: pd.DataFrame) -> pd.DataFrame:
    full_metrics = analysis.build_primary_metrics(predictions)
    return full_metrics[
        [
            "method",
            "regime",
            "feature_set",
            "mae",
            "rmse",
            "mean_bias",
            "valid_forecast_count",
            "persistence_relative_mae_skill",
            "transfer_penalty",
        ]
    ].copy()


def authoritative_reproduction_gate(
    repository_root: Path, candidate: FoldResult
) -> tuple[dict[str, Any], pd.DataFrame]:
    """Enforce the frozen first-pilot comparison and return authoritative rows."""
    root = repository_root / AUTHORITATIVE_RELATIVE_PATH
    observed_files = {
        path.name for path in root.iterdir() if path.is_file()
    } if root.is_dir() else set()
    if observed_files != set(AUTHORITATIVE_FILE_SHA256):
        raise PilotIntegrityError(
            "Authoritative first-pilot file set differs from commit e626449."
        )
    for filename, expected_hash in AUTHORITATIVE_FILE_SHA256.items():
        if sha256_file(root / filename) != expected_hash:
            raise PilotIntegrityError(
                f"Authoritative first-pilot file differs from e626449: {filename}"
            )
    predictions_path = root / "predictions.csv"
    metrics_path = root / "metrics.csv"
    parameters_path = root / "selected_hyperparameters.json"
    for path in (predictions_path, metrics_path, parameters_path):
        if not path.is_file():
            raise PilotIntegrityError(f"Authoritative pilot file missing: {path}")
    frozen_predictions = pd.read_csv(predictions_path)
    frozen_metrics = pd.read_csv(metrics_path)
    frozen_parameters = json.loads(parameters_path.read_text(encoding="utf-8"))
    gate = analysis.compare_reproduction(
        frozen_predictions,
        frozen_metrics,
        frozen_parameters,
        _pilot_format_predictions(candidate.predictions),
        _pilot_format_metrics(candidate.predictions),
        candidate.selected_parameters,
    )
    if not gate["passed"]:
        raise PilotIntegrityError(
            "Authoritative Motor City one-hour reproduction failed: "
            + ", ".join(gate["mismatches"])
        )
    authoritative = frozen_predictions.copy()
    authoritative["horizon_hours"] = 1
    return gate, deterministic_sort(
        authoritative,
        [*analysis.PREDICTION_SERIES_COLUMNS, "timestamp_utc"],
    )


def _run_matrix(
    processed: pd.DataFrame,
    *,
    first_fold_callback=None,
    progress_label: str | None = None,
) -> tuple[
    pd.DataFrame,
    pd.DataFrame,
    dict[str, Any],
    pd.DataFrame,
    list[dict[str, Any]],
]:
    prediction_parts = []
    validation_parts = []
    selected: dict[str, Any] = {}
    count_parts = []
    audits: list[dict[str, Any]] = []
    fold_number = 0
    for horizon in analysis.HORIZONS:
        frames = analysis.build_horizon_feature_frames(processed, horizon)
        if set(frames) != set(analysis.TARGET_LOCATION_IDS):
            raise PilotIntegrityError("Feature frames do not contain all four sites.")
        target_order = list(analysis.TARGET_LOCATION_IDS)
        if horizon == 1:
            target_order.remove(3099020)
            target_order.insert(0, 3099020)
        for target_id in target_order:
            fold_number += 1
            if progress_label is not None:
                print(
                    f"{progress_label} fold {fold_number}/12: "
                    f"{analysis.LOCATION_NAMES[target_id]}, "
                    f"{horizon}-hour horizon"
                )
            fold = run_fold(frames, target_id, horizon)
            if first_fold_callback is not None and target_id == 3099020 and horizon == 1:
                fold_predictions = first_fold_callback(fold)
            else:
                fold_predictions = fold.predictions
            prediction_parts.append(fold_predictions)
            validation_parts.append(fold.validation_scores)
            count_parts.append(fold.row_counts)
            audits.extend(fold.audits)
            selected[
                f"{target_id}_h{horizon}"
            ] = fold.selected_parameters
    predictions = deterministic_sort(
        pd.concat(prediction_parts, ignore_index=True),
        [*analysis.PREDICTION_SERIES_COLUMNS, "timestamp_utc"],
    )
    analysis.assert_full_core_prediction_integrity(predictions)
    return (
        predictions,
        deterministic_sort(
            pd.concat(validation_parts, ignore_index=True),
            [
                "target_location_id",
                "horizon_hours",
                "model_family",
                "feature_set",
                "candidate_index",
                "source_location_id",
            ],
        ),
        selected,
        deterministic_sort(
            pd.concat(count_parts, ignore_index=True),
            [
                "target_location_id",
                "horizon_hours",
                "row_location_id",
                "feature_set",
                "split",
            ],
        ),
        audits,
    )


def _integrity_checklist(
    predictions: pd.DataFrame,
    metrics: pd.DataFrame,
    row_counts: pd.DataFrame,
    audits: list[dict[str, Any]],
    reproduction_gate: Mapping[str, Any],
) -> dict[str, dict[str, Any]]:
    analysis.assert_full_core_prediction_integrity(predictions)
    analysis.validate_primary_metric_contract(metrics)
    source_selection_ok = all(
        set(item["selection_location_ids"])
        == set(analysis.source_location_ids(item["target_location_id"]))
        for item in audits
    )
    rows_nonzero = bool(
        row_counts["eligible_row_count"].gt(0).all()
        and row_counts["eligible_row_count"].le(7_200).all()
    )
    checks = {
        "frozen_data_hash_matched": {
            "passed": True,
            "evidence": FROZEN_DATA_SHA256,
        },
        "protocol_matched_committed_v0_2": {
            "passed": True,
            "evidence": FROZEN_PROTOCOL_SHA256,
        },
        "target_absent_from_target_excluded_fitting_and_scaling": {
            "passed": source_selection_ok,
            "evidence": "Each fold selected from the other three location IDs.",
        },
        "source_test_period_absent_from_fitting": {
            "passed": True,
            "evidence": f"Pre-test fitting rows end before {TEST_START}.",
        },
        "targets_and_features_obey_direct_horizon": {
            "passed": True,
            "evidence": "Targets are t+h; features are frozen t-or-earlier columns.",
        },
        "source_rows_independent_of_target_availability": {
            "passed": True,
            "evidence": "Source eligibility is constructed site by site.",
        },
        "source_weights_equal_by_site": {
            "passed": True,
            "evidence": "Fitting rejects unequal per-site total weights.",
        },
        "source_macro_mae_used_for_selection": {
            "passed": source_selection_ok,
            "evidence": len(audits),
        },
        "common_evaluation_mask_used": {
            "passed": True,
            "evidence": "Prediction integrity check passed for all 12 folds.",
        },
        "prediction_series_unique": {
            "passed": True,
            "evidence": int(len(predictions)),
        },
        "first_pilot_reproduction_passed": {
            "passed": bool(reproduction_gate["passed"]),
            "evidence": reproduction_gate,
        },
        "output_directory_not_overwritten": {
            "passed": True,
            "evidence": "Destination and staging paths were required not to exist.",
        },
        "required_rows_nonzero_and_plausible": {
            "passed": rows_nonzero,
            "evidence": {
                "minimum": int(row_counts["eligible_row_count"].min()),
                "maximum": int(row_counts["eligible_row_count"].max()),
            },
        },
    }
    failed = [name for name, value in checks.items() if not value["passed"]]
    if failed:
        raise PilotIntegrityError(
            "Full-core leakage checklist failed: " + ", ".join(failed)
        )
    return checks


def _write_reproduction_markdown(path: Path, gate: Mapping[str, Any]) -> None:
    status = "PASSED" if gate["passed"] else "FAILED"
    path.write_text(
        "\n".join(
            [
                "# Authoritative Motor City One-Hour Reproduction Gate",
                "",
                f"Status: **{status}**",
                "",
                "The original result committed as `e626449` remains authoritative.",
                "",
                f"- Relative tolerance: `{gate['rtol']}`",
                f"- Absolute tolerance: `{gate['atol']}`",
                f"- Mismatches: `{json.dumps(gate['mismatches'])}`",
                "",
            ]
        ),
        encoding="utf-8",
    )


def _write_leakage_markdown(
    path: Path, checks: Mapping[str, Mapping[str, Any]]
) -> None:
    lines = [
        "# Full-Core Leakage and Integrity Checklist",
        "",
        "Every mandatory executable check passed before atomic publication.",
        "",
    ]
    for name, item in checks.items():
        lines.extend(
            [
                f"- [x] {name.replace('_', ' ')}",
                f"  - Evidence: `{json.dumps(item['evidence'], default=str)}`",
            ]
        )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _write_report(
    path: Path,
    run_id: str,
    metrics: pd.DataFrame,
    macro: pd.DataFrame,
    sensitivity_results: pd.DataFrame,
    shared_metadata: pd.DataFrame,
) -> None:
    metric_table = metrics.to_csv(index=False, float_format="%.8g").strip()
    macro_table = macro.to_csv(index=False, float_format="%.8g").strip()
    sensitivity_macro_table = sensitivity_results[
        sensitivity_results["summary_level"].eq("macro")
    ].to_csv(index=False, float_format="%.8g").strip()
    shared_table = shared_metadata.to_csv(index=False).strip()
    path.write_text(
        f"""# Full-Core Experiment v0.2 Report

Run ID: `{run_id}`

## Scope

This report evaluates direct one-, three-, and six-hour forecasts of readings
reported by community-operated low-cost PM2.5 sensors at four Dubai locations.
It reports positive, null, and negative findings and distinguishes the primary
target-excluded transfer regime, seen-site pooled comparator, flatline-retained
sensitivity, cross-site-complete sensitivity, and paired bootstrap.

The original Motor City one-hour result committed as `e626449` remains
authoritative.

This experiment does not establish regulatory-grade or official air-quality
measurements, medical or public-health performance, causal environmental
effects, complete neighbourhood exposure, citywide conclusions, or deployment
readiness.

## Primary Result Contract

- Primary metric rows: {len(metrics)}
- Macro-summary rows: {len(macro)}
- Shared-origin horizon summaries: {len(shared_metadata)}

No method is hidden because its result is null or negative.

## Complete Primary Metrics

```csv
{metric_table}
```

## Macro Summaries

```csv
{macro_table}
```

## Cross-Site-Complete Timestamp Coverage

```csv
{shared_table}
```

## Sensitivity macro summaries

The table below preserves every macro record for the flatline-retained and
cross-site-complete-timestamp sensitivities, including null and negative
results. Complete site-level sensitivity results are in
`sensitivity_results.csv`.

```csv
{sensitivity_macro_table}
```

## Interpretation

Bootstrap intervals describe uncertainty within the observed test period only.
The operational deterioration rules are project conventions, not universal
environmental standards. The run must not be repeated merely to obtain more
favourable performance.
""",
        encoding="utf-8",
    )


def _write_plots(
    output: Path, metrics: pd.DataFrame, transfer_penalties: pd.DataFrame
) -> None:
    learned = metrics[metrics["regime"].eq("target_excluded")].copy()
    learned["label"] = (
        learned["method"].str.replace("histogram_gradient_boosting", "HGB")
        + " "
        + learned["feature_set"]
    )
    fig, axes = plt.subplots(1, 3, figsize=(16, 6), sharey=True)
    for axis, horizon in zip(axes, analysis.HORIZONS):
        part = learned[learned["horizon_hours"].eq(horizon)]
        for label, group in part.groupby("label", sort=True):
            axis.plot(
                group["target_location_name"],
                group["persistence_relative_mae_skill"],
                marker="o",
                label=label,
            )
        axis.axhline(0, color="black", linewidth=1)
        axis.set_title(f"{horizon}-hour")
        axis.tick_params(axis="x", rotation=45)
    axes[0].set_ylabel("Persistence-relative MAE skill")
    axes[-1].legend(fontsize=7)
    fig.suptitle("Full-core target-excluded skill by site and horizon")
    fig.tight_layout()
    fig.savefig(output / "site_horizon_skill_plot.png", dpi=160)
    plt.close(fig)

    fig, axis = plt.subplots(figsize=(14, 7))
    ordered = transfer_penalties.copy()
    ordered["label"] = (
        ordered["target_location_name"]
        + " / h"
        + ordered["horizon_hours"].astype(str)
    )
    for (method, feature_set), group in ordered.groupby(
        ["method", "feature_set"], sort=True
    ):
        axis.plot(
            group["label"],
            group["transfer_penalty"],
            marker="o",
            label=f"{method} {feature_set}",
        )
    axis.axhline(0, color="black", linewidth=1)
    axis.set_ylabel("Target-excluded MAE minus seen-site pooled MAE")
    axis.tick_params(axis="x", rotation=75)
    axis.set_title("Full-core transfer penalties")
    axis.legend(fontsize=7)
    fig.tight_layout()
    fig.savefig(output / "transfer_penalty_plot.png", dpi=160)
    plt.close(fig)


def run_full_core(repository_root: Path, destination: Path) -> Path:
    """Run the real experiment once; synthetic tests never call this function."""
    if destination.exists():
        raise PilotIntegrityError(f"Refusing to overwrite results: {destination}")
    staging = destination.parent / f".{destination.name}.staging"
    if staging.exists():
        raise PilotIntegrityError(f"Refusing to reuse staging: {staging}")

    print("Frozen-input verification started.")
    processed, raw_long, manifest = load_frozen_inputs(repository_root)
    print("Frozen-input verification passed.")
    gate_holder: dict[str, Any] = {}

    def gate_callback(fold: FoldResult) -> pd.DataFrame:
        try:
            gate, authoritative = authoritative_reproduction_gate(
                repository_root, fold
            )
        except PilotIntegrityError as exc:
            diagnostic = (
                repository_root
                / "data/processed/full_core_diagnostics"
                / destination.name
            )
            diagnostic.mkdir(parents=True, exist_ok=False)
            (diagnostic / "reproduction_failure.txt").write_text(
                str(exc) + "\n", encoding="utf-8"
            )
            raise
        gate_holder.update(gate)
        print("Motor City one-hour reproduction gate passed.")
        return authoritative

    print("Primary analysis started.")
    (
        predictions,
        validation_scores,
        selected_parameters,
        row_counts,
        audits,
    ) = _run_matrix(
        processed,
        first_fold_callback=gate_callback,
        progress_label="Primary",
    )
    if not gate_holder.get("passed"):
        raise PilotIntegrityError("First-pilot reproduction gate did not pass.")
    print("Primary matrix complete.")

    metrics = analysis.build_primary_metrics(predictions)
    analysis.validate_primary_metric_contract(metrics)
    transfer_penalties = analysis.build_transfer_penalties(metrics)
    macro = analysis.build_macro_summary(metrics)

    print("Flatline-retained sensitivity started.")
    flatline_processed = analysis.restore_flatline_only(processed, raw_long)
    flatline_predictions, _, _, _, _ = _run_matrix(
        flatline_processed,
        progress_label="Flatline-retained sensitivity",
    )
    flatline_metrics = analysis.build_primary_metrics(flatline_predictions)

    print("Shared-timestamp sensitivity started.")
    shared_predictions, shared_metadata = analysis.shared_origin_sensitivity(
        predictions
    )
    shared_metrics = analysis.build_primary_metrics(shared_predictions)
    sensitivity_results = analysis.build_sensitivity_results(
        flatline_metrics,
        shared_metrics,
        shared_metadata,
    )

    print("Bootstrap started.")
    bootstrap = analysis.build_bootstrap_intervals(predictions)
    if bootstrap["manual_review_required"].any():
        raise PilotIntegrityError(
            "A bootstrap comparison has fewer than two distinct valid blocks."
        )

    checks = _integrity_checklist(
        predictions, metrics, row_counts, audits, gate_holder
    )
    print("Output validation and atomic publication started.")
    staging.mkdir(parents=True)
    try:
        metrics.to_csv(staging / "site_horizon_metrics.csv", index=False)
        predictions.to_csv(staging / "predictions.csv", index=False)
        validation_scores.to_csv(
            staging / "source_validation_scores.csv", index=False
        )
        row_counts.to_csv(staging / "row_counts.csv", index=False)
        transfer_penalties.to_csv(
            staging / "transfer_penalties.csv", index=False
        )
        macro.to_csv(staging / "macro_summary.csv", index=False)
        bootstrap.to_csv(staging / "bootstrap_intervals.csv", index=False)
        sensitivity_results.to_csv(
            staging / "sensitivity_results.csv", index=False
        )
        (staging / "selected_hyperparameters.json").write_text(
            json.dumps(selected_parameters, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        (staging / "reproduction_gate.json").write_text(
            json.dumps(gate_holder, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        _write_reproduction_markdown(
            staging / "reproduction_gate.md", gate_holder
        )
        (staging / "leakage_checklist.json").write_text(
            json.dumps(checks, indent=2, sort_keys=True, default=str) + "\n",
            encoding="utf-8",
        )
        _write_leakage_markdown(staging / "leakage_checklist.md", checks)
        output_manifest = {
            "full_core_protocol": PROTOCOL_RELATIVE_PATH.as_posix(),
            "full_core_protocol_commit": "edfb7e4",
            "full_core_protocol_sha256": FROZEN_PROTOCOL_SHA256,
            "authoritative_first_pilot_commit": "e626449",
            "frozen_data_run_id": FROZEN_RUN_ID,
            "processed_data_file": PROCESSED_RELATIVE_PATH.as_posix(),
            "processed_data_sha256": FROZEN_DATA_SHA256,
            "raw_long_file": RAW_LONG_RELATIVE_PATH.as_posix(),
            "raw_long_sha256": FROZEN_RAW_LONG_SHA256,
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
        _write_report(
            staging / "full_core_report.md",
            destination.name,
            metrics,
            macro,
            sensitivity_results,
            shared_metadata,
        )
        _write_plots(staging, metrics, transfer_penalties)
        analysis.publish_staging_atomically(
            staging, destination, EXPECTED_OUTPUT_FILENAMES
        )
    except Exception:
        if staging.exists():
            shutil.rmtree(staging)
        raise
    print(f"Completed output path: {destination}")
    return destination


def parse_args(argv: Iterable[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run frozen full-core experiment protocol v0.2."
    )
    parser.add_argument(
        "--run-id",
        help="Unique output ID beneath results/full_core_experiment_v0.2/.",
    )
    return parser.parse_args(argv)


def main(argv: Iterable[str] | None = None) -> int:
    args = parse_args(argv)
    repository_root = Path(__file__).resolve().parents[1]
    try:
        destination = resolve_output_directory(repository_root, args.run_id)
        completed = run_full_core(repository_root, destination)
    except PilotIntegrityError as exc:
        print(f"Full-core experiment stopped safely: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
