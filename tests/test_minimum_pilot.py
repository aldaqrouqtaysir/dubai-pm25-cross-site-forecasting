"""Synthetic, non-network tests for minimum pilot orchestration."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pandas as pd
from sklearn.linear_model import Ridge

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPOSITORY_ROOT / "src"))

import minimum_pilot as pilot  # noqa: E402
import pilot_features as features  # noqa: E402


def synthetic_feature_frame(
    location_id: int,
    *,
    train_count: int = 2,
    validation_count: int = 2,
    value: float = 1.0,
) -> pd.DataFrame:
    train_times = pd.date_range(
        "2026-04-01T00:00:00Z", periods=train_count, freq="h", tz="UTC"
    )
    validation_times = pd.date_range(
        "2026-05-01T00:00:00Z",
        periods=validation_count,
        freq="h",
        tz="UTC",
    )
    timestamps = train_times.append(validation_times)
    frame = pd.DataFrame(
        {
            "location_id": location_id,
            "location_name": pilot.EXPECTED_LOCATIONS.get(
                location_id, f"Synthetic {location_id}"
            ),
            "timestamp_utc": timestamps,
            "target_timestamp_utc": timestamps + pd.Timedelta(hours=1),
            "target_pm25_t_plus_1": value,
            "persistence_prediction": value,
            "seasonal_persistence_prediction": value,
        }
    )
    for column in features.feature_columns("F3"):
        frame[column] = value
    return frame


def valid_common_prediction_table() -> pd.DataFrame:
    origins = pd.date_range(
        "2026-06-16T00:00:00Z", periods=3, freq="h", tz="UTC"
    )
    actual = np.array([10.0, 11.0, 12.0])
    groups = [
        ("persistence", "baseline", "none"),
        ("same_hour_previous_day", "baseline", "none"),
        ("ridge", "target_excluded", "F1"),
        ("ridge", "target_excluded", "F2"),
        ("ridge", "target_excluded", "F3"),
        ("ridge", "seen_site_pooled", "F1"),
        ("histogram_gradient_boosting", "target_excluded", "F1"),
    ]
    rows = []
    for group_index, (method, regime, feature_set) in enumerate(groups):
        for row_index in reversed(range(len(origins))):
            rows.append(
                {
                    "method": method,
                    "regime": regime,
                    "feature_set": feature_set,
                    "timestamp_utc": origins[row_index],
                    "target_timestamp_utc": origins[row_index]
                    + pd.Timedelta(hours=1),
                    "actual_pm25": actual[row_index],
                    "prediction_pm25": actual[row_index] + group_index / 10.0,
                }
            )
    return pd.DataFrame(rows)


def synthetic_four_site_processed_data() -> pd.DataFrame:
    timestamps = pd.date_range(
        "2025-10-01T01:00:00Z",
        "2026-07-28T00:00:00Z",
        freq="h",
        tz="UTC",
    )
    hour = np.arange(len(timestamps), dtype=float)
    frames = []
    sensor_ids = {
        3092518: (10833851, 10833855, 10833868),
        3099020: (10877520, 10877527, 10877515),
        5531836: (13935696, 13935697, 13935698),
        5774561: (14153746, 14153747, 14153748),
    }
    for site_index, (location_id, location_name) in enumerate(
        pilot.EXPECTED_LOCATIONS.items()
    ):
        pm25 = (
            30.0
            + site_index
            + 6.0 * np.sin(2.0 * np.pi * hour / 24.0)
            + 0.002 * hour
        )
        humidity = 45.0 + 8.0 * np.cos(2.0 * np.pi * hour / 24.0)
        temperature = 29.0 + 5.0 * np.sin(2.0 * np.pi * hour / 24.0)
        pm25_sensor, humidity_sensor, temperature_sensor = sensor_ids[location_id]
        frames.append(
            pd.DataFrame(
                {
                    "location_id": location_id,
                    "location_name": location_name,
                    "timestamp_utc": timestamps,
                    "timestamp_dubai": timestamps.tz_convert("Asia/Dubai"),
                    "pm25": pm25,
                    "relative_humidity": humidity,
                    "temperature": temperature,
                    "pm25_sensor_id": pm25_sensor,
                    "humidity_sensor_id": humidity_sensor,
                    "temperature_sensor_id": temperature_sensor,
                    "qc_zero_flatline": False,
                    "qc_duplicate": False,
                    "qc_missing": False,
                    "qc_other": "",
                }
            )
        )
    return pd.concat(frames, ignore_index=True)


class MetricTests(unittest.TestCase):
    def test_mae_rmse_bias_skill_and_transfer_penalty(self) -> None:
        metrics = features.calculate_metrics(
            actual=[1.0, 3.0],
            prediction=[2.0, 1.0],
            persistence_mae=2.0,
        )
        self.assertEqual(1.5, metrics["mae"])
        self.assertAlmostEqual(np.sqrt(2.5), metrics["rmse"])
        self.assertEqual(-0.5, metrics["mean_bias"])
        self.assertEqual(2, metrics["valid_forecast_count"])
        self.assertEqual(0.25, metrics["persistence_relative_mae_skill"])
        self.assertEqual(0.7, features.transfer_penalty(2.0, 1.3))

    def test_common_timestamp_check_rejects_method_specific_rows(self) -> None:
        frame = pd.DataFrame(
            [
                {
                    "method": "a",
                    "regime": "r",
                    "feature_set": "none",
                    "timestamp_utc": "2026-01-01T00:00:00Z",
                },
                {
                    "method": "b",
                    "regime": "r",
                    "feature_set": "none",
                    "timestamp_utc": "2026-01-01T01:00:00Z",
                },
            ]
        )
        with self.assertRaises(features.PilotIntegrityError):
            features.assert_common_prediction_timestamps(frame)

    def test_common_timestamp_check_accepts_feature_set_series(self) -> None:
        features.assert_common_prediction_timestamps(
            valid_common_prediction_table()
        )

    def test_common_timestamp_check_rejects_missing_feature_set_timestamp(self) -> None:
        frame = valid_common_prediction_table()
        selector = (
            frame["method"].eq("ridge")
            & frame["regime"].eq("target_excluded")
            & frame["feature_set"].eq("F2")
        )
        frame = frame.drop(frame[selector].index[0])
        with self.assertRaisesRegex(
            features.PilotIntegrityError,
            "method='ridge'.*regime='target_excluded'.*feature_set='F2'",
        ):
            features.assert_common_prediction_timestamps(frame)

    def test_common_timestamp_check_rejects_duplicate_within_series(self) -> None:
        frame = valid_common_prediction_table()
        duplicate = frame[
            frame["method"].eq("ridge")
            & frame["regime"].eq("target_excluded")
            & frame["feature_set"].eq("F3")
        ].iloc[[0]]
        frame = pd.concat([frame, duplicate], ignore_index=True)
        with self.assertRaisesRegex(
            features.PilotIntegrityError,
            "Duplicate forecast-origin timestamp.*feature_set='F3'",
        ):
            features.assert_common_prediction_timestamps(frame)

    def test_common_timestamp_check_rejects_duplicate_target_within_series(
        self,
    ) -> None:
        frame = valid_common_prediction_table()
        selector = (
            frame["method"].eq("ridge")
            & frame["regime"].eq("target_excluded")
            & frame["feature_set"].eq("F1")
        )
        indices = frame[selector].index[:2]
        frame.loc[indices[1], "target_timestamp_utc"] = frame.loc[
            indices[0], "target_timestamp_utc"
        ]
        with self.assertRaisesRegex(
            features.PilotIntegrityError,
            "Duplicate target timestamp.*feature_set='F1'",
        ):
            features.assert_common_prediction_timestamps(frame)

    def test_common_timestamp_check_rejects_mismatched_target_timestamp(self) -> None:
        frame = valid_common_prediction_table()
        selector = (
            frame["method"].eq("ridge")
            & frame["regime"].eq("seen_site_pooled")
            & frame["feature_set"].eq("F1")
        )
        frame.loc[frame[selector].index[0], "target_timestamp_utc"] += pd.Timedelta(
            minutes=30
        )
        with self.assertRaisesRegex(
            features.PilotIntegrityError,
            "Target timestamps.*regime='seen_site_pooled'.*feature_set='F1'",
        ):
            features.assert_common_prediction_timestamps(frame)

    def test_common_timestamp_check_rejects_inconsistent_actual_values(self) -> None:
        frame = valid_common_prediction_table()
        selector = (
            frame["method"].eq("histogram_gradient_boosting")
            & frame["regime"].eq("target_excluded")
            & frame["feature_set"].eq("F1")
        )
        frame.loc[frame[selector].index[0], "actual_pm25"] += 1.0
        with self.assertRaisesRegex(
            features.PilotIntegrityError,
            "actual_pm25 values.*method='histogram_gradient_boosting'",
        ):
            features.assert_common_prediction_timestamps(frame)


class ModelSafetyTests(unittest.TestCase):
    def test_target_exclusion_and_source_only_weighted_scaling(self) -> None:
        rows = pd.concat(
            [
                synthetic_feature_frame(3092518, value=0.0),
                synthetic_feature_frame(5531836, value=10.0),
                synthetic_feature_frame(5774561, value=20.0),
            ],
            ignore_index=True,
        )
        fitted = pilot.fit_model("ridge", "F1", {"alpha": 10.0}, rows)
        self.assertEqual(set(pilot.SOURCE_LOCATION_IDS), set(fitted.fitting_location_ids))
        self.assertNotIn(pilot.TARGET_LOCATION_ID, fitted.fitting_location_ids)
        self.assertNotIn(pilot.TARGET_LOCATION_ID, fitted.scaler_location_ids)
        self.assertTrue(
            np.allclose(list(fitted.fitting_weight_totals.values()), 1.0)
        )
        self.assertAlmostEqual(10.0, fitted.scaler.mean_[0])

    def test_seen_site_comparator_includes_all_four_sites_equally(self) -> None:
        rows = pd.concat(
            [
                synthetic_feature_frame(location_id, value=float(index))
                for index, location_id in enumerate(pilot.EXPECTED_LOCATIONS)
            ],
            ignore_index=True,
        )
        fitted = pilot.fit_model("ridge", "F2", {"alpha": 1.0}, rows)
        self.assertEqual(set(pilot.EXPECTED_LOCATIONS), set(fitted.fitting_location_ids))
        self.assertTrue(
            np.allclose(list(fitted.fitting_weight_totals.values()), 1.0)
        )

    def test_source_macro_mae_controls_hyperparameter_selection(self) -> None:
        frames = {
            3092518: synthetic_feature_frame(
                3092518, validation_count=100, value=10.0
            ),
            5531836: synthetic_feature_frame(
                5531836, validation_count=100, value=10.0
            ),
            5774561: synthetic_feature_frame(
                5774561, validation_count=1, value=10.0
            ),
        }

        class FakeModel:
            def __init__(self, alpha: float):
                self.alpha = alpha

            def predict(self, rows: pd.DataFrame) -> np.ndarray:
                if self.alpha == 100.0:
                    errors = np.where(rows["location_id"].eq(5774561), 9.0, 0.0)
                else:
                    errors = np.full(len(rows), 2.0)
                return rows["target_pm25_t_plus_1"].to_numpy() + errors

        def fake_fit(_family, _feature_set, parameters, _rows):
            return FakeModel(parameters["alpha"])

        with (
            patch.object(
                pilot,
                "candidate_parameters",
                return_value=[{"alpha": 100.0}, {"alpha": 10.0}],
            ),
            patch.object(pilot, "fit_model", side_effect=fake_fit),
        ):
            selected, scores, audit = pilot.tune_source_model(
                frames, "ridge", "F1"
            )
        self.assertEqual({"alpha": 10.0}, selected)
        self.assertEqual(sorted(pilot.SOURCE_LOCATION_IDS), audit["selection_location_ids"])
        selected_macro = scores.loc[scores["selected"], "macro_source_validation_mae"]
        self.assertTrue(selected_macro.eq(2.0).all())

    def test_deterministic_shuffled_target_negative_control(self) -> None:
        generator = np.random.default_rng(20260728)
        x = generator.normal(size=(300, 3))
        y = 4.0 * x[:, 0] - 2.0 * x[:, 1] + 0.5 * x[:, 2]
        train_x, test_x = x[:200], x[200:]
        train_y, test_y = y[:200], y[200:]
        genuine = Ridge(alpha=0.1).fit(train_x, train_y)
        shuffled = Ridge(alpha=0.1).fit(
            train_x, generator.permutation(train_y)
        )
        genuine_mae = np.mean(np.abs(genuine.predict(test_x) - test_y))
        shuffled_mae = np.mean(np.abs(shuffled.predict(test_x) - test_y))
        self.assertLess(genuine_mae * 20, shuffled_mae)


class FrozenInputAndOutputTests(unittest.TestCase):
    def test_processed_data_hash_mismatch_is_rejected_before_loading(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            data = root / pilot.PROCESSED_RELATIVE_PATH
            manifest = root / pilot.MANIFEST_RELATIVE_PATH
            protocol = root / pilot.PROTOCOL_RELATIVE_PATH
            data.parent.mkdir(parents=True)
            manifest.parent.mkdir(parents=True)
            protocol.parent.mkdir(parents=True)
            data.write_text("not,the,frozen,data\n", encoding="utf-8")
            manifest.write_text(json.dumps({"run_id": pilot.FROZEN_RUN_ID}))
            protocol.write_text("# Synthetic protocol\n", encoding="utf-8")
            with patch.object(
                pilot,
                "FROZEN_PROTOCOL_SHA256",
                features.sha256_file(protocol),
            ):
                with self.assertRaisesRegex(
                    features.PilotIntegrityError, "processed-data SHA-256 mismatch"
                ):
                    pilot.load_frozen_processed_data(root)

    def test_protocol_hash_mismatch_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            data = root / pilot.PROCESSED_RELATIVE_PATH
            manifest = root / pilot.MANIFEST_RELATIVE_PATH
            protocol = root / pilot.PROTOCOL_RELATIVE_PATH
            data.parent.mkdir(parents=True)
            manifest.parent.mkdir(parents=True)
            protocol.parent.mkdir(parents=True)
            data.write_text("synthetic\n", encoding="utf-8")
            manifest.write_text("{}\n", encoding="utf-8")
            protocol.write_text("# Changed protocol\n", encoding="utf-8")
            with self.assertRaisesRegex(
                features.PilotIntegrityError, "protocol v0.2 SHA-256 mismatch"
            ):
                pilot.load_frozen_processed_data(root)

    def test_existing_results_directory_is_never_overwritten(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            existing = root / "results/minimum_pilot_v0.2/already-there"
            existing.mkdir(parents=True)
            with self.assertRaisesRegex(
                features.PilotIntegrityError, "Refusing to overwrite"
            ):
                pilot.resolve_output_directory(root, "already-there", None)

    def test_output_directory_resolution_is_deterministic(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            expected = root / "results/minimum_pilot_v0.2/synthetic-run"
            actual = pilot.resolve_output_directory(root, "synthetic-run", None)
            self.assertEqual(expected, actual)
            self.assertFalse(actual.exists())

    def test_row_counts_include_origin_and_target_boundaries(self) -> None:
        frames = {
            location_id: synthetic_feature_frame(location_id)
            for location_id in pilot.EXPECTED_LOCATIONS
        }
        target_times = pd.date_range(
            "2026-06-16T00:00:00Z", periods=2, freq="h", tz="UTC"
        )
        target = pd.DataFrame(
            {
                "location_id": pilot.TARGET_LOCATION_ID,
                "location_name": pilot.TARGET_LOCATION_NAME,
                "timestamp_utc": target_times,
                "target_timestamp_utc": target_times + pd.Timedelta(hours=1),
            }
        )
        counts = pilot._build_row_counts(frames, target)
        required = {
            "first_forecast_origin_utc",
            "last_forecast_origin_utc",
            "first_target_timestamp_utc",
            "last_target_timestamp_utc",
        }
        self.assertTrue(required.issubset(counts.columns))
        common = counts[counts["feature_set"].eq("COMMON_F3_MASK")].iloc[0]
        self.assertEqual(target_times[0], common["first_forecast_origin_utc"])
        self.assertEqual(
            target_times[-1] + pd.Timedelta(hours=1),
            common["last_target_timestamp_utc"],
        )


class SyntheticPipelineSmokeTests(unittest.TestCase):
    def test_full_synthetic_pipeline_writes_complete_non_overwriting_contract(
        self,
    ) -> None:
        processed = synthetic_four_site_processed_data()
        manifest = {"run_id": pilot.FROZEN_RUN_ID}

        def tiny_candidates(family: str) -> list[dict]:
            if family == "ridge":
                return [{"alpha": 10.0}]
            if family == "histogram_gradient_boosting":
                return [
                    {
                        "max_iter": 2,
                        "learning_rate": 0.05,
                        "max_leaf_nodes": 7,
                        "min_samples_leaf": 20,
                        "l2_regularization": 1.0,
                        "early_stopping": False,
                        "random_state": pilot.RANDOM_STATE,
                    }
                ]
            raise AssertionError(f"Unexpected family: {family}")

        with tempfile.TemporaryDirectory() as directory:
            repository = Path(directory)
            destination = (
                repository
                / "results"
                / "minimum_pilot_v0.2"
                / "synthetic-smoke"
            )
            with (
                patch.object(
                    pilot,
                    "load_frozen_processed_data",
                    return_value=(processed, manifest),
                ),
                patch.object(
                    pilot,
                    "candidate_parameters",
                    side_effect=tiny_candidates,
                ),
                patch.object(
                    pilot,
                    "sha256_file",
                    return_value=pilot.FROZEN_DATA_SHA256,
                ),
            ):
                completed = pilot.run_minimum_pilot(repository, destination)
                self.assertEqual(destination, completed)
                self.assertEqual(
                    set(pilot.EXPECTED_OUTPUT_FILENAMES),
                    {path.name for path in completed.iterdir() if path.is_file()},
                )

                metrics = pd.read_csv(completed / "metrics.csv")
                self.assertEqual(14, len(metrics))
                self.assertEqual(2, metrics["regime"].eq("baseline").sum())
                self.assertEqual(
                    6, metrics["regime"].eq("target_excluded").sum()
                )
                self.assertEqual(
                    6, metrics["regime"].eq("seen_site_pooled").sum()
                )
                self.assertEqual(1, metrics["valid_forecast_count"].nunique())

                predictions = pd.read_csv(completed / "predictions.csv")
                key_columns = [
                    "method",
                    "regime",
                    "feature_set",
                    "timestamp_utc",
                ]
                self.assertFalse(predictions.duplicated(key_columns).any())
                series_counts = predictions.groupby(
                    ["method", "regime", "feature_set"]
                )["timestamp_utc"].nunique()
                self.assertEqual(1, series_counts.nunique())

                checklist = json.loads(
                    (completed / "leakage_checklist.json").read_text(
                        encoding="utf-8"
                    )
                )
                self.assertTrue(checklist)
                self.assertTrue(
                    all(item["passed"] for item in checklist.values())
                )

                with self.assertRaisesRegex(
                    features.PilotIntegrityError,
                    "Output directory already exists",
                ):
                    pilot.run_minimum_pilot(repository, destination)


if __name__ == "__main__":
    unittest.main()
