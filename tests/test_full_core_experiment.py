"""Synthetic orchestration tests for frozen full-core experiment v0.2."""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pandas as pd

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPOSITORY_ROOT / "src"))

import full_core_analysis as analysis  # noqa: E402
import full_core_experiment as experiment  # noqa: E402
from pilot_features import FEATURE_COLUMNS, PilotIntegrityError  # noqa: E402


def synthetic_feature_frame(location_id: int) -> pd.DataFrame:
    train = pd.date_range(
        "2026-04-01T00:00:00Z", periods=6, freq="h", tz="UTC"
    )
    validation = pd.date_range(
        "2026-05-01T00:00:00Z", periods=4, freq="h", tz="UTC"
    )
    timestamps = train.append(validation)
    values = np.arange(len(timestamps), dtype=float) + location_id % 10
    frame = pd.DataFrame(
        {
            "location_id": location_id,
            "location_name": analysis.LOCATION_NAMES[location_id],
            "timestamp_utc": timestamps,
            "target_timestamp_utc": timestamps + pd.Timedelta(hours=1),
            "target_pm25": values + 1,
            "target_pm25_t_plus_1": values + 1,
            "persistence_prediction": values,
            "seasonal_persistence_prediction": values,
            "horizon_hours": 1,
        }
    )
    for index, column in enumerate(FEATURE_COLUMNS["F3"]):
        frame[column] = values + index / 100.0
    return frame


def one_fold_predictions(target_id: int, horizon: int) -> pd.DataFrame:
    origins = pd.date_range(
        "2026-06-16T00:00:00Z", periods=2, freq="h", tz="UTC"
    )
    parts = []
    series = [
        ("persistence", "baseline", "none"),
        ("same_hour_previous_day", "baseline", "none"),
    ] + [
        (family, regime, feature_set)
        for family in analysis.MODEL_FAMILIES
        for feature_set in analysis.FEATURE_SETS
        for regime in ("target_excluded", "seen_site_pooled")
    ]
    for index, (method, regime, feature_set) in enumerate(series):
        parts.append(
            pd.DataFrame(
                {
                    "target_location_id": target_id,
                    "target_location_name": analysis.LOCATION_NAMES[target_id],
                    "horizon_hours": horizon,
                    "timestamp_utc": origins,
                    "target_timestamp_utc": origins
                    + pd.Timedelta(hours=horizon),
                    "actual_pm25": [10.0, 11.0],
                    "prediction_pm25": [10.5 + index / 100, 11.5 + index / 100],
                    "method": method,
                    "regime": regime,
                    "feature_set": feature_set,
                }
            )
        )
    return pd.concat(parts, ignore_index=True)


def synthetic_full_core_processed() -> pd.DataFrame:
    segments = [
        pd.date_range(
            "2026-04-01T00:00:00Z", periods=55, freq="h", tz="UTC"
        ),
        pd.date_range(
            "2026-05-01T00:00:00Z", periods=55, freq="h", tz="UTC"
        ),
        pd.date_range(
            "2026-06-16T00:00:00Z", periods=55, freq="h", tz="UTC"
        ),
    ]
    timestamps = segments[0].append(segments[1:])
    parts = []
    for site_index, location_id in enumerate(analysis.TARGET_LOCATION_IDS):
        sequence = np.arange(len(timestamps), dtype=float)
        pm25 = 20.0 + site_index + np.sin(sequence / 7.0) + sequence / 100.0
        parts.append(
            pd.DataFrame(
                {
                    "location_id": location_id,
                    "location_name": analysis.LOCATION_NAMES[location_id],
                    "timestamp_utc": timestamps,
                    "timestamp_dubai": timestamps.tz_convert("Asia/Dubai"),
                    "pm25": pm25,
                    "relative_humidity": 45.0
                    + site_index
                    + np.cos(sequence / 8.0),
                    "temperature": 29.0
                    + site_index / 2.0
                    + np.sin(sequence / 10.0),
                    "pm25_sensor_id": location_id + 1,
                    "humidity_sensor_id": location_id + 2,
                    "temperature_sensor_id": location_id + 3,
                    "qc_zero_flatline": False,
                    "qc_duplicate": False,
                    "qc_missing": False,
                    "qc_other": "",
                }
            )
        )
    return pd.concat(parts, ignore_index=True)


class SourceSelectionTests(unittest.TestCase):
    def test_tuning_uses_only_other_three_sites_and_equal_weights(self) -> None:
        target = 3099020
        sources = analysis.source_location_ids(target)
        frames = {
            location_id: synthetic_feature_frame(location_id)
            for location_id in analysis.TARGET_LOCATION_IDS
        }
        with patch.object(
            experiment.pilot,
            "candidate_parameters",
            return_value=[{"alpha": 10.0}, {"alpha": 1.0}],
        ):
            selected, scores, audit = experiment.tune_source_model(
                frames,
                sources,
                "ridge",
                "F1",
                target_location_id=target,
                horizon_hours=1,
            )
        self.assertIn(selected["alpha"], {1.0, 10.0})
        self.assertEqual(set(audit["selection_location_ids"]), set(sources))
        self.assertNotIn(target, set(scores["source_location_id"]))
        training = analysis.concatenate_horizon_rows(
            frames, sources, "F1", ["train"]
        )
        weights = experiment.equal_site_weights(training)
        totals = experiment.site_weight_totals(training, weights)
        self.assertTrue(np.allclose(list(totals.values()), 1.0))

    def test_seen_site_and_target_excluded_location_sets_are_distinct(self) -> None:
        target = 3092518
        self.assertEqual(
            set(analysis.source_location_ids(target)),
            set(analysis.TARGET_LOCATION_IDS) - {target},
        )
        self.assertEqual(len(analysis.TARGET_LOCATION_IDS), 4)


class RunOrderingTests(unittest.TestCase):
    def test_motor_city_one_hour_gate_runs_before_remaining_folds(self) -> None:
        call_order = []
        callback_order = []

        def fake_frames(processed, horizon):
            return {location_id: pd.DataFrame() for location_id in analysis.TARGET_LOCATION_IDS}

        def fake_fold(frames, target_id, horizon):
            call_order.append((target_id, horizon))
            return experiment.FoldResult(
                predictions=one_fold_predictions(target_id, horizon),
                validation_scores=pd.DataFrame(
                    {
                        "target_location_id": [target_id],
                        "horizon_hours": [horizon],
                        "model_family": ["ridge"],
                        "feature_set": ["F1"],
                        "candidate_index": [0],
                        "source_location_id": [
                            analysis.source_location_ids(target_id)[0]
                        ],
                    }
                ),
                selected_parameters={"ridge_F1": {"alpha": 1.0}},
                row_counts=pd.DataFrame(
                    {
                        "target_location_id": [target_id],
                        "horizon_hours": [horizon],
                        "row_location_id": [target_id],
                        "feature_set": ["F1"],
                        "split": ["test"],
                    }
                ),
                audits=[],
            )

        def callback(fold):
            callback_order.append(call_order[-1])
            return fold.predictions

        with patch.object(
            experiment.analysis,
            "build_horizon_feature_frames",
            side_effect=fake_frames,
        ), patch.object(experiment, "run_fold", side_effect=fake_fold):
            predictions, _, _, _, _ = experiment._run_matrix(
                pd.DataFrame(), first_fold_callback=callback
            )
        self.assertEqual(call_order[0], (3099020, 1))
        self.assertEqual(callback_order, [(3099020, 1)])
        self.assertEqual(
            set(
                zip(
                    predictions["target_location_id"],
                    predictions["horizon_hours"],
                )
            ),
            {
                (target, horizon)
                for target in analysis.TARGET_LOCATION_IDS
                for horizon in analysis.HORIZONS
            },
        )


class OutputSafetyTests(unittest.TestCase):
    def test_run_id_resolves_under_v02_root(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            destination = experiment.resolve_output_directory(root, "synthetic-run")
            self.assertEqual(
                destination,
                root
                / "results"
                / "full_core_experiment_v0.2"
                / "synthetic-run",
            )

    def test_existing_destination_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            destination = (
                root
                / "results"
                / "full_core_experiment_v0.2"
                / "existing"
            )
            destination.mkdir(parents=True)
            with self.assertRaises(PilotIntegrityError):
                experiment.resolve_output_directory(root, "existing")

    def test_unsafe_run_id_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            with self.assertRaises(PilotIntegrityError):
                experiment.resolve_output_directory(
                    Path(temporary), "../escape"
                )

    def test_output_contract_lists_all_protocol_outputs(self) -> None:
        expected = {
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
        }
        self.assertEqual(set(experiment.EXPECTED_OUTPUT_FILENAMES), expected)

    def test_synthetic_metrics_render_both_required_plots(self) -> None:
        predictions = pd.concat(
            [
                one_fold_predictions(target, horizon)
                for target in analysis.TARGET_LOCATION_IDS
                for horizon in analysis.HORIZONS
            ],
            ignore_index=True,
        )
        metrics = analysis.build_primary_metrics(predictions)
        penalties = analysis.build_transfer_penalties(metrics)
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary)
            experiment._write_plots(output, metrics, penalties)
            self.assertTrue((output / "site_horizon_skill_plot.png").is_file())
            self.assertTrue((output / "transfer_penalty_plot.png").is_file())


class FullCoreEndToEndSmokeTests(unittest.TestCase):
    def test_run_full_core_publishes_complete_synthetic_contract(self) -> None:
        processed = synthetic_full_core_processed()
        raw_long = pd.DataFrame(
            columns=[
                "location_id",
                "timestamp_utc",
                "canonical_parameter",
                "value",
            ]
        )
        manifest = {"run_id": experiment.FROZEN_RUN_ID}

        def small_candidates(family: str) -> list[dict]:
            if family == "ridge":
                return [{"alpha": 1.0}]
            if family == "histogram_gradient_boosting":
                return [
                    {
                        "max_iter": 1,
                        "learning_rate": 0.05,
                        "max_leaf_nodes": 7,
                        "min_samples_leaf": 2,
                        "l2_regularization": 1.0,
                        "early_stopping": False,
                        "random_state": experiment.pilot.RANDOM_STATE,
                    }
                ]
            raise AssertionError(family)

        def passing_gate(repository_root, candidate):
            return (
                {
                    "passed": True,
                    "authoritative_commit": "synthetic",
                    "rtol": analysis.REPRODUCTION_RTOL,
                    "atol": analysis.REPRODUCTION_ATOL,
                    "mismatches": [],
                },
                candidate.predictions,
            )

        with tempfile.TemporaryDirectory() as temporary:
            repository_root = Path(temporary)
            destination = (
                repository_root
                / experiment.RESULTS_RELATIVE_ROOT
                / "synthetic-full-core"
            )
            progress = io.StringIO()
            with patch.object(
                experiment,
                "load_frozen_inputs",
                return_value=(processed, raw_long, manifest),
            ), patch.object(
                experiment.pilot,
                "candidate_parameters",
                side_effect=small_candidates,
            ), patch.object(
                experiment,
                "authoritative_reproduction_gate",
                side_effect=passing_gate,
            ), patch.object(
                analysis,
                "BOOTSTRAP_REPLICATES",
                1,
            ), redirect_stdout(progress):
                completed = experiment.run_full_core(
                    repository_root, destination
                )
                with self.assertRaises(PilotIntegrityError):
                    experiment.run_full_core(repository_root, destination)

            self.assertEqual(completed, destination)
            self.assertEqual(
                {path.name for path in destination.iterdir() if path.is_file()},
                set(experiment.EXPECTED_OUTPUT_FILENAMES),
            )
            metrics = pd.read_csv(destination / "site_horizon_metrics.csv")
            macro = pd.read_csv(destination / "macro_summary.csv")
            sensitivity = pd.read_csv(destination / "sensitivity_results.csv")
            bootstrap = pd.read_csv(destination / "bootstrap_intervals.csv")
            predictions = pd.read_csv(destination / "predictions.csv")
            leakage = json.loads(
                (destination / "leakage_checklist.json").read_text(
                    encoding="utf-8"
                )
            )
            reproduction = json.loads(
                (destination / "reproduction_gate.json").read_text(
                    encoding="utf-8"
                )
            )
            self.assertEqual(len(metrics), 168)
            self.assertEqual(len(macro), 42)
            self.assertEqual(len(sensitivity), 420)
            self.assertEqual(
                sensitivity["summary_level"].value_counts().to_dict(),
                {"site": 336, "macro": 84},
            )
            self.assertEqual(len(bootstrap), 216)
            prediction_key = [
                "target_location_id",
                "horizon_hours",
                "method",
                "regime",
                "feature_set",
                "timestamp_utc",
            ]
            self.assertFalse(predictions.duplicated(prediction_key).any())
            self.assertTrue(all(item["passed"] for item in leakage.values()))
            self.assertTrue(reproduction["passed"])
            output = progress.getvalue()
            for message in (
                "Frozen-input verification started.",
                "Frozen-input verification passed.",
                "Primary analysis started.",
                "Primary fold 1/12: Dubai Motor City, 1-hour horizon",
                "Motor City one-hour reproduction gate passed.",
                "Primary matrix complete.",
                "Flatline-retained sensitivity started.",
                "Flatline-retained sensitivity fold 12/12:",
                "Shared-timestamp sensitivity started.",
                "Bootstrap started.",
                "Output validation and atomic publication started.",
                "Completed output path:",
            ):
                self.assertIn(message, output)


class FrozenBehaviorRegressionTests(unittest.TestCase):
    def test_frozen_constants_and_grids_are_unchanged(self) -> None:
        self.assertEqual(analysis.HORIZONS, (1, 3, 6))
        self.assertEqual(analysis.BOOTSTRAP_REPLICATES, 2_000)
        self.assertEqual(analysis.BOOTSTRAP_SEED, 20260728)
        self.assertEqual(analysis.BOOTSTRAP_BLOCK_HOURS, 24)
        self.assertEqual(analysis.REPRODUCTION_RTOL, 1e-8)
        self.assertEqual(analysis.REPRODUCTION_ATOL, 1e-10)
        self.assertEqual(
            experiment.pilot.candidate_parameters("ridge"),
            [
                {"alpha": 100.0},
                {"alpha": 10.0},
                {"alpha": 1.0},
                {"alpha": 0.1},
            ],
        )
        self.assertEqual(
            len(
                experiment.pilot.candidate_parameters(
                    "histogram_gradient_boosting"
                )
            ),
            16,
        )
        self.assertEqual(len(experiment.EXPECTED_OUTPUT_FILENAMES), 17)


if __name__ == "__main__":
    unittest.main()
