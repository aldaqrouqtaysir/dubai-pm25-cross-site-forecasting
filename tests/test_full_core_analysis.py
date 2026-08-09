"""Synthetic, non-network tests for full-core analysis helpers."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPOSITORY_ROOT / "src"))

import full_core_analysis as core  # noqa: E402
from pilot_features import FEATURE_COLUMNS, PilotIntegrityError  # noqa: E402


def synthetic_processed_site(
    location_id: int,
    *,
    start: str = "2026-05-30T00:00:00Z",
    hours: int = 800,
) -> pd.DataFrame:
    timestamps = pd.date_range(start, periods=hours, freq="h", tz="UTC")
    values = np.arange(hours, dtype=float) + location_id % 100
    return pd.DataFrame(
        {
            "location_id": location_id,
            "location_name": core.LOCATION_NAMES.get(location_id, "Synthetic"),
            "timestamp_utc": timestamps,
            "timestamp_dubai": timestamps.tz_convert("Asia/Dubai"),
            "pm25": values,
            "relative_humidity": np.full(hours, 50.0),
            "temperature": np.full(hours, 30.0),
            "pm25_sensor_id": location_id + 1,
            "humidity_sensor_id": location_id + 2,
            "temperature_sensor_id": location_id + 3,
            "qc_zero_flatline": False,
            "qc_duplicate": False,
            "qc_missing": False,
            "qc_other": "",
        }
    )


def synthetic_prediction_contract(
    origins_by_target: dict[int, pd.DatetimeIndex] | None = None,
) -> pd.DataFrame:
    parts = []
    series = [
        ("persistence", "baseline", "none"),
        ("same_hour_previous_day", "baseline", "none"),
    ] + [
        (family, regime, feature_set)
        for family in core.MODEL_FAMILIES
        for feature_set in core.FEATURE_SETS
        for regime in ("target_excluded", "seen_site_pooled")
    ]
    for target_id in core.TARGET_LOCATION_IDS:
        for horizon in core.HORIZONS:
            origins = (
                origins_by_target[target_id]
                if origins_by_target is not None
                else pd.date_range(
                    "2026-06-16T00:00:00Z", periods=48, freq="h", tz="UTC"
                )
            )
            actual = np.linspace(10, 20, len(origins))
            persistence = actual + 1.0
            for index, (method, regime, feature_set) in enumerate(series):
                prediction = (
                    persistence
                    if method == "persistence"
                    else actual + (0.5 + index / 100.0)
                )
                parts.append(
                    pd.DataFrame(
                        {
                            "target_location_id": target_id,
                            "target_location_name": core.LOCATION_NAMES[target_id],
                            "horizon_hours": horizon,
                            "timestamp_utc": origins,
                            "target_timestamp_utc": origins
                            + pd.Timedelta(hours=horizon),
                            "actual_pm25": actual,
                            "prediction_pm25": prediction,
                            "method": method,
                            "regime": regime,
                            "feature_set": feature_set,
                        }
                    )
                )
    return pd.concat(parts, ignore_index=True)


class HorizonFeatureTests(unittest.TestCase):
    def test_all_four_target_folds_have_other_three_sources(self) -> None:
        for target in core.TARGET_LOCATION_IDS:
            sources = core.source_location_ids(target)
            self.assertEqual(len(sources), 3)
            self.assertNotIn(target, sources)
            self.assertEqual(set(sources) | {target}, set(core.TARGET_LOCATION_IDS))

    def test_direct_targets_for_all_three_horizons(self) -> None:
        site = synthetic_processed_site(3099020)
        for horizon in core.HORIZONS:
            frame = core.build_horizon_feature_frames(site, horizon)[3099020]
            np.testing.assert_array_equal(
                frame["target_pm25"].iloc[:-horizon].to_numpy(),
                frame["pm25_t"].shift(-horizon).iloc[:-horizon].to_numpy(),
            )
            self.assertTrue(
                frame["target_timestamp_utc"].eq(
                    frame["timestamp_utc"] + pd.Timedelta(hours=horizon)
                ).all()
            )

    def test_previous_day_baseline_lags_are_23_21_and_18(self) -> None:
        site = synthetic_processed_site(3099020)
        for horizon, lag in ((1, 23), (3, 21), (6, 18)):
            frame = core.build_horizon_feature_frames(site, horizon)[3099020]
            row = frame.iloc[40]
            self.assertEqual(core.baseline_lag_hours(horizon), lag)
            self.assertEqual(
                row["seasonal_persistence_prediction"],
                frame.iloc[40 - lag]["pm25_t"],
            )

    def test_horizon_mask_is_specific_and_f3_complete(self) -> None:
        site = synthetic_processed_site(3099020)
        frame = core.build_horizon_feature_frames(site, 6)[3099020]
        frame.loc[frame.index[420], FEATURE_COLUMNS["F3"][-1]] = np.nan
        common = core.common_target_rows(frame, 6)
        self.assertNotIn(frame.loc[420, "timestamp_utc"], set(common["timestamp_utc"]))
        self.assertTrue(
            (
                common["target_timestamp_utc"] - common["timestamp_utc"]
                == pd.Timedelta(hours=6)
            ).all()
        )


class MetricAndSummaryTests(unittest.TestCase):
    def test_primary_contract_has_168_rows(self) -> None:
        metrics = core.build_primary_metrics(synthetic_prediction_contract())
        core.validate_primary_metric_contract(metrics)
        self.assertEqual(len(metrics), 168)

    def test_primary_contract_rejects_missing_row(self) -> None:
        metrics = core.build_primary_metrics(synthetic_prediction_contract()).iloc[:-1]
        with self.assertRaises(PilotIntegrityError):
            core.validate_primary_metric_contract(metrics)

    def test_macro_average_is_unweighted_across_four_sites(self) -> None:
        metrics = core.build_primary_metrics(synthetic_prediction_contract())
        macro = core.build_macro_summary(metrics)
        row = macro[
            macro["method"].eq("ridge")
            & macro["regime"].eq("target_excluded")
            & macro["feature_set"].eq("F1")
            & macro["horizon_hours"].eq(1)
        ].iloc[0]
        site_values = metrics[
            metrics["method"].eq("ridge")
            & metrics["regime"].eq("target_excluded")
            & metrics["feature_set"].eq("F1")
            & metrics["horizon_hours"].eq(1)
        ]["mae"]
        self.assertAlmostEqual(row["mean_mae"], site_values.mean())
        self.assertEqual(row["target_site_count"], 4)

    def test_positive_skill_site_count(self) -> None:
        metrics = core.build_primary_metrics(synthetic_prediction_contract())
        macro = core.build_macro_summary(metrics)
        learned = macro[
            macro["method"].eq("ridge")
            & macro["regime"].eq("target_excluded")
            & macro["feature_set"].eq("F1")
        ]
        self.assertTrue(learned["positive_skill_site_count"].eq(4).all())

    def test_transfer_penalty_calculation(self) -> None:
        metrics = core.build_primary_metrics(synthetic_prediction_contract())
        penalties = core.build_transfer_penalties(metrics)
        first = penalties.iloc[0]
        self.assertAlmostEqual(
            first["transfer_penalty"],
            first["target_excluded_mae"] - first["seen_site_pooled_mae"],
        )

    def test_substantial_rmse_rule(self) -> None:
        self.assertFalse(core.substantial_rmse_deterioration(10.5, 10.0))
        self.assertTrue(core.substantial_rmse_deterioration(10.50001, 10.0))

    def test_substantial_bias_rule(self) -> None:
        self.assertFalse(core.substantial_bias_deterioration(0.35, 0.1, 2.0))
        self.assertTrue(core.substantial_bias_deterioration(0.351, 0.1, 2.0))
        self.assertTrue(core.substantial_bias_deterioration(1.2, 0.1, 10.0))


class FlatlineSensitivityTests(unittest.TestCase):
    def test_flatline_zero_is_reconstructed_losslessly(self) -> None:
        processed = synthetic_processed_site(3099020, hours=3)
        processed.loc[1, "pm25"] = np.nan
        processed.loc[1, "qc_zero_flatline"] = True
        processed.loc[1, "qc_missing"] = True
        raw = pd.DataFrame(
            {
                "location_id": [3099020],
                "timestamp_utc": [processed.loc[1, "timestamp_utc"]],
                "canonical_parameter": ["pm25"],
                "value": [0.0],
            }
        )
        restored = core.restore_flatline_only(processed, raw)
        self.assertEqual(restored.loc[1, "pm25"], 0.0)
        self.assertFalse(restored.loc[1, "qc_zero_flatline"])

    def test_other_invalid_reason_is_never_restored(self) -> None:
        processed = synthetic_processed_site(3099020, hours=3)
        processed.loc[1, ["pm25", "qc_zero_flatline"]] = [np.nan, True]
        processed.loc[1, "qc_other"] = "conflicting_duplicate"
        raw = pd.DataFrame(
            {
                "location_id": [3099020],
                "timestamp_utc": [processed.loc[1, "timestamp_utc"]],
                "canonical_parameter": ["pm25"],
                "value": [0.0],
            }
        )
        with self.assertRaises(PilotIntegrityError):
            core.restore_flatline_only(processed, raw)

    def test_nonzero_raw_value_is_not_guessed_as_flatline(self) -> None:
        processed = synthetic_processed_site(3099020, hours=3)
        processed.loc[1, ["pm25", "qc_zero_flatline"]] = [np.nan, True]
        raw = pd.DataFrame(
            {
                "location_id": [3099020],
                "timestamp_utc": [processed.loc[1, "timestamp_utc"]],
                "canonical_parameter": ["pm25"],
                "value": [1.0],
            }
        )
        with self.assertRaises(PilotIntegrityError):
            core.restore_flatline_only(processed, raw)


class SharedOriginTests(unittest.TestCase):
    def test_shared_origin_sensitivity_uses_intersection_without_retraining(self) -> None:
        base = pd.date_range(
            "2026-06-16T00:00:00Z", periods=50, freq="h", tz="UTC"
        )
        origins = {
            target: base[index : 48 + index]
            for index, target in enumerate(core.TARGET_LOCATION_IDS)
        }
        predictions = synthetic_prediction_contract(origins)
        restricted, metadata = core.shared_origin_sensitivity(predictions)
        self.assertTrue(metadata["shared_origin_count"].eq(45).all())
        for _, group in restricted.groupby(
            ["horizon_hours", "target_location_id"], sort=True
        ):
            self.assertEqual(group["timestamp_utc"].nunique(), 45)


class SensitivityContractTests(unittest.TestCase):
    def test_sensitivity_table_has_420_site_and_macro_rows(self) -> None:
        predictions = synthetic_prediction_contract()
        flatline_metrics = core.build_primary_metrics(predictions)
        shared_predictions, metadata = core.shared_origin_sensitivity(predictions)
        shared_metrics = core.build_primary_metrics(shared_predictions)
        results = core.build_sensitivity_results(
            flatline_metrics, shared_metrics, metadata
        )
        self.assertEqual(len(results), 420)
        counts = results.groupby(
            ["sensitivity", "summary_level"], sort=False
        ).size()
        self.assertEqual(counts["flatline_retained", "site"], 168)
        self.assertEqual(counts["flatline_retained", "macro"], 42)
        self.assertEqual(
            counts["cross_site_complete_timestamps", "site"], 168
        )
        self.assertEqual(
            counts["cross_site_complete_timestamps", "macro"], 42
        )
        shared = results[
            results["sensitivity"].eq("cross_site_complete_timestamps")
        ]
        self.assertTrue(shared["shared_origin_count"].notna().all())
        flatline = results[results["sensitivity"].eq("flatline_retained")]
        self.assertTrue(flatline["shared_origin_count"].isna().all())
        self.assertEqual(
            results["summary_level"].iloc[:168].unique().tolist(), ["site"]
        )

    def test_sensitivity_macro_rows_preserve_deterioration_counts(self) -> None:
        predictions = synthetic_prediction_contract()
        metrics = core.build_primary_metrics(predictions)
        _, metadata = core.shared_origin_sensitivity(predictions)
        results = core.build_sensitivity_results(metrics, metrics, metadata)
        macro = results[results["summary_level"].eq("macro")]
        self.assertEqual(len(macro), 84)
        for column in (
            "target_site_count",
            "mean_mae",
            "minimum_mae",
            "maximum_mae",
            "positive_skill_site_count",
            "substantial_rmse_deterioration_site_count",
            "substantial_bias_deterioration_site_count",
        ):
            self.assertTrue(macro[column].notna().all(), column)
        self.assertTrue(macro["target_location_id"].isna().all())
        self.assertTrue(macro["target_location_name"].isna().all())


class BootstrapTests(unittest.TestCase):
    def test_uninterrupted_segments_split_at_gap(self) -> None:
        timestamps = pd.DatetimeIndex(
            [
                pd.Timestamp("2026-01-01T00:00:00Z"),
                pd.Timestamp("2026-01-01T01:00:00Z"),
                pd.Timestamp("2026-01-01T03:00:00Z"),
            ]
        )
        self.assertEqual(
            [segment.tolist() for segment in core.uninterrupted_segments(timestamps)],
            [[0, 1], [2]],
        )

    def test_moving_blocks_are_overlapping_and_non_circular(self) -> None:
        timestamps = pd.date_range(
            "2026-01-01T00:00:00Z", periods=26, freq="h", tz="UTC"
        )
        blocks = core.moving_blocks(timestamps)
        self.assertEqual(len(blocks), 3)
        self.assertEqual(blocks[0].tolist(), list(range(24)))
        self.assertEqual(blocks[-1].tolist(), list(range(2, 26)))

    def test_bootstrap_is_deterministic_at_2000_replicates(self) -> None:
        timestamps = pd.date_range(
            "2026-01-01T00:00:00Z", periods=48, freq="h", tz="UTC"
        )
        arrays = {"values": np.arange(48, dtype=float)}
        statistic = lambda values: np.mean(values)
        first = core.paired_block_bootstrap(timestamps, arrays, statistic)
        second = core.paired_block_bootstrap(timestamps, arrays, statistic)
        self.assertEqual(first, second)
        self.assertEqual(first["replicates"], 2000)

    def test_paired_bootstrap_preserves_joint_difference(self) -> None:
        timestamps = pd.date_range(
            "2026-01-01T00:00:00Z", periods=48, freq="h", tz="UTC"
        )
        result = core.paired_block_bootstrap(
            timestamps,
            {"left": np.arange(48), "right": np.arange(48) + 2},
            lambda left, right: np.mean(right - left),
        )
        self.assertAlmostEqual(result["lower_95"], 2.0)
        self.assertAlmostEqual(result["upper_95"], 2.0)

    def test_insufficient_blocks_require_manual_review(self) -> None:
        timestamps = pd.date_range(
            "2026-01-01T00:00:00Z", periods=24, freq="h", tz="UTC"
        )
        result = core.paired_block_bootstrap(
            timestamps,
            {"values": np.arange(24)},
            lambda values: np.mean(values),
        )
        self.assertFalse(result["available"])
        self.assertTrue(result["manual_review_required"])


class ReproductionGateTests(unittest.TestCase):
    @staticmethod
    def _pilot_frames() -> tuple[pd.DataFrame, pd.DataFrame, dict]:
        full = synthetic_prediction_contract()
        predictions = full[
            full["target_location_id"].eq(3099020)
            & full["horizon_hours"].eq(1)
        ].drop(columns=["horizon_hours"])
        metrics = core.build_primary_metrics(
            full[
                full["target_location_id"].eq(3099020)
                & full["horizon_hours"].eq(1)
            ]
        ).drop(
            columns=[
                "target_location_id",
                "horizon_hours",
                "r_squared",
            ]
        )
        parameters = {"ridge_F1": {"alpha": 1.0}}
        return predictions, metrics, parameters

    def test_exact_authoritative_reproduction_passes(self) -> None:
        predictions, metrics, parameters = self._pilot_frames()
        result = core.compare_reproduction(
            predictions,
            metrics,
            parameters,
            predictions.copy(),
            metrics.copy(),
            json.loads(json.dumps(parameters)),
        )
        self.assertTrue(result["passed"])

    def test_exact_baseline_reproduction_is_required(self) -> None:
        predictions, metrics, parameters = self._pilot_frames()
        candidate = predictions.copy()
        index = candidate[candidate["regime"].eq("baseline")].index[0]
        candidate.loc[index, "prediction_pm25"] += 1e-12
        result = core.compare_reproduction(
            predictions, metrics, parameters, candidate, metrics, parameters
        )
        self.assertFalse(result["passed"])

    def test_learned_predictions_accept_frozen_tolerance(self) -> None:
        predictions, metrics, parameters = self._pilot_frames()
        candidate = predictions.copy()
        index = candidate[candidate["regime"].eq("target_excluded")].index[0]
        candidate.loc[index, "prediction_pm25"] += 1e-11
        result = core.compare_reproduction(
            predictions, metrics, parameters, candidate, metrics, parameters
        )
        self.assertTrue(result["passed"])

    def test_learned_predictions_fail_above_tolerance(self) -> None:
        predictions, metrics, parameters = self._pilot_frames()
        candidate = predictions.copy()
        index = candidate[candidate["regime"].eq("target_excluded")].index[0]
        candidate.loc[index, "prediction_pm25"] += 1e-3
        result = core.compare_reproduction(
            predictions, metrics, parameters, candidate, metrics, parameters
        )
        self.assertFalse(result["passed"])


class AtomicPublicationTests(unittest.TestCase):
    def test_atomic_publication_and_existing_destination_refusal(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            staging = root / ".run.staging"
            destination = root / "run"
            staging.mkdir()
            (staging / "required.csv").write_text("a\n1\n", encoding="utf-8")
            core.publish_staging_atomically(
                staging, destination, ["required.csv"]
            )
            self.assertTrue((destination / "required.csv").is_file())
            replacement = root / ".replacement.staging"
            replacement.mkdir()
            (replacement / "required.csv").write_text("a\n2\n", encoding="utf-8")
            with self.assertRaises(PilotIntegrityError):
                core.publish_staging_atomically(
                    replacement, destination, ["required.csv"]
                )

    def test_deterministic_prediction_ordering(self) -> None:
        predictions = synthetic_prediction_contract().sample(
            frac=1, random_state=7
        )
        ordered = core.deterministic_sort(
            predictions,
            [*core.PREDICTION_SERIES_COLUMNS, "timestamp_utc"],
        )
        second = core.deterministic_sort(
            predictions.sample(frac=1, random_state=8),
            [*core.PREDICTION_SERIES_COLUMNS, "timestamp_utc"],
        )
        pd.testing.assert_frame_equal(ordered, second)


if __name__ == "__main__":
    unittest.main()
