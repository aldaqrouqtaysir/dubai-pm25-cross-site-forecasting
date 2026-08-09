"""Synthetic, non-network tests for frozen pilot feature construction."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPOSITORY_ROOT / "src"))

import pilot_features as features  # noqa: E402


def synthetic_processed_site(
    *,
    location_id: int = 1,
    location_name: str = "Synthetic",
    start: str = "2026-01-01T00:00:00Z",
    hours: int = 40,
) -> pd.DataFrame:
    timestamps = pd.date_range(start, periods=hours, freq="h", tz="UTC")
    values = np.arange(hours, dtype=float) + 1.0
    return pd.DataFrame(
        {
            "location_id": location_id,
            "location_name": location_name,
            "timestamp_utc": timestamps,
            "timestamp_dubai": timestamps.tz_convert("Asia/Dubai"),
            "pm25": values,
            "relative_humidity": 40.0 + values / 100.0,
            "temperature": 25.0 + values / 100.0,
            "pm25_sensor_id": location_id * 10 + 1,
            "humidity_sensor_id": location_id * 10 + 2,
            "temperature_sensor_id": location_id * 10 + 3,
            "qc_zero_flatline": False,
            "qc_duplicate": False,
            "qc_missing": False,
            "qc_other": "",
        }
    )


class FeatureConstructionTests(unittest.TestCase):
    def test_canonical_timestamp_and_one_hour_target(self) -> None:
        built = features.build_site_features(synthetic_processed_site())
        row = built.iloc[10]
        self.assertEqual(pd.Timestamp("2026-01-01T10:00:00Z"), row["timestamp_utc"])
        self.assertEqual(
            row["timestamp_utc"] + pd.Timedelta(hours=1),
            row["target_timestamp_utc"],
        )
        self.assertEqual(12.0, row["target_pm25_t_plus_1"])

    def test_all_lag_definitions_and_change(self) -> None:
        built = features.build_site_features(synthetic_processed_site())
        row = built.iloc[24]
        self.assertEqual(25.0, row["pm25_t"])
        for lag in (1, 2, 3, 6, 12, 24):
            self.assertEqual(25.0 - lag, row[f"pm25_lag_{lag}"])
        self.assertEqual(3.0, row["pm25_change_3"])

    def test_rolling_windows_end_at_t(self) -> None:
        built = features.build_site_features(synthetic_processed_site())
        row = built.iloc[24]
        self.assertEqual(np.mean([23.0, 24.0, 25.0]), row["pm25_roll_mean_3"])
        self.assertEqual(np.mean(np.arange(20.0, 26.0)), row["pm25_roll_mean_6"])
        self.assertEqual(np.mean(np.arange(2.0, 26.0)), row["pm25_roll_mean_24"])
        self.assertAlmostEqual(
            np.std(np.arange(20.0, 26.0), ddof=1), row["pm25_roll_std_6"]
        )

    def test_feature_window_does_not_cross_a_missing_hour(self) -> None:
        rows = synthetic_processed_site()
        missing_timestamp = rows.loc[10, "timestamp_utc"]
        rows = rows[rows["timestamp_utc"] != missing_timestamp]
        built = features.build_site_features(rows).set_index("timestamp_utc")
        self.assertTrue(
            np.isnan(
                built.loc[
                    pd.Timestamp("2026-01-01T12:00:00Z"), "pm25_roll_mean_3"
                ]
            )
        )
        self.assertTrue(
            np.isnan(
                built.loc[pd.Timestamp("2026-01-01T11:00:00Z"), "pm25_lag_1"]
            )
        )

    def test_long_lags_do_not_bridge_an_interior_gap(self) -> None:
        rows = synthetic_processed_site()
        gap_timestamp = rows.loc[12, "timestamp_utc"]
        rows = rows[rows["timestamp_utc"] != gap_timestamp]
        built = features.build_site_features(rows).set_index("timestamp_utc")
        origin = pd.Timestamp("2026-01-01T16:00:00Z")
        self.assertTrue(np.isnan(built.loc[origin, "pm25_lag_6"]))
        self.assertTrue(np.isnan(built.loc[origin, "relative_humidity_lag_6"]))
        self.assertTrue(np.isnan(built.loc[origin, "temperature_lag_6"]))
        seasonal_origin = pd.Timestamp("2026-01-02T11:00:00Z")
        self.assertTrue(
            np.isnan(
                built.loc[seasonal_origin, "seasonal_persistence_prediction"]
            )
        )

    def test_feature_window_does_not_cross_flagged_flatline(self) -> None:
        rows = synthetic_processed_site()
        rows.loc[10, "pm25"] = 0.0
        rows.loc[10, "qc_zero_flatline"] = True
        built = features.build_site_features(rows).set_index("timestamp_utc")
        self.assertTrue(
            np.isnan(
                built.loc[
                    pd.Timestamp("2026-01-01T12:00:00Z"), "pm25_roll_mean_3"
                ]
            )
        )
        self.assertTrue(
            np.isnan(
                built.loc[pd.Timestamp("2026-01-01T11:00:00Z"), "pm25_lag_1"]
            )
        )
        self.assertTrue(
            np.isnan(
                built.loc[pd.Timestamp("2026-01-01T16:00:00Z"), "pm25_lag_6"]
            )
        )

    def test_frozen_feature_set_membership(self) -> None:
        self.assertEqual(13, len(features.feature_columns("F1")))
        self.assertEqual(
            features.feature_columns("F1") + features.F2_TIME_COLUMNS,
            features.feature_columns("F2"),
        )
        self.assertEqual(
            features.feature_columns("F2") + features.F3_CONTEXT_COLUMNS,
            features.feature_columns("F3"),
        )
        forbidden = {"location_id", "location_name", "day_of_week", "target_site"}
        self.assertTrue(forbidden.isdisjoint(features.feature_columns("F3")))

    def test_dubai_local_hour_sine_and_cosine(self) -> None:
        rows = synthetic_processed_site(start="2026-01-01T20:00:00Z")
        built = features.build_site_features(rows)
        self.assertAlmostEqual(0.0, built.loc[0, "dubai_hour_sin"], places=12)
        self.assertAlmostEqual(1.0, built.loc[0, "dubai_hour_cos"], places=12)

    def test_persistence_and_same_hour_previous_day_formulas(self) -> None:
        built = features.build_site_features(synthetic_processed_site())
        row = built.iloc[23]
        self.assertEqual(row["pm25_t"], row["persistence_prediction"])
        self.assertEqual(1.0, row["seasonal_persistence_prediction"])
        self.assertEqual(25.0, row["target_pm25_t_plus_1"])


class EligibilityTests(unittest.TestCase):
    def test_split_boundaries_are_inclusive_and_buffers_excluded(self) -> None:
        timestamps = pd.Series(
            [
                features.TRAIN_START - pd.Timedelta(hours=1),
                features.TRAIN_START,
                features.TRAIN_END,
                features.TRAIN_END + pd.Timedelta(hours=1),
                features.VALIDATION_START,
                features.VALIDATION_END,
                features.TEST_START,
                features.TEST_END,
                features.TEST_END + pd.Timedelta(hours=1),
            ]
        )
        self.assertEqual(
            [False, True, True, False, False, False, False, False, False],
            features.split_mask(timestamps, "train").tolist(),
        )
        self.assertEqual(
            [False, False, False, False, True, True, False, False, False],
            features.split_mask(timestamps, "validation").tolist(),
        )
        self.assertEqual(
            [False, False, False, False, False, False, True, True, False],
            features.split_mask(timestamps, "test").tolist(),
        )

    def test_source_rows_do_not_depend_on_target_availability(self) -> None:
        source = synthetic_processed_site(
            location_id=10,
            location_name="Source",
            start="2026-05-01T00:00:00Z",
            hours=100,
        )
        target = synthetic_processed_site(
            location_id=20,
            location_name="Target",
            start="2026-05-01T00:00:00Z",
            hours=100,
        )
        target.loc[:, ["pm25", "relative_humidity", "temperature"]] = np.nan
        source_features = features.build_site_features(source)
        before = features.concatenate_site_rows(
            {10: source_features}, [10], "F1", ["validation"]
        )
        _unused_target = features.build_site_features(target)
        after = features.concatenate_site_rows(
            {10: source_features}, [10], "F1", ["validation"]
        )
        pd.testing.assert_frame_equal(before, after)
        self.assertGreater(len(before), 0)

    def test_common_target_mask_requires_complete_f3_and_baselines(self) -> None:
        rows = synthetic_processed_site(
            start="2026-06-14T00:00:00Z",
            hours=100,
        )
        broken_timestamp = pd.Timestamp("2026-06-16T10:00:00Z")
        rows.loc[
            rows["timestamp_utc"].eq(broken_timestamp), "relative_humidity"
        ] = np.nan
        built = features.build_site_features(rows)
        common = features.common_target_rows(built)
        self.assertNotIn(broken_timestamp, set(common["timestamp_utc"]))
        self.assertTrue(
            common[features.COMMON_TARGET_REQUIRED].notna().all(axis=1).all()
        )

    def test_equal_source_weighting(self) -> None:
        rows = pd.DataFrame({"location_id": [1, 1, 1, 2, 2, 3]})
        weights = features.equal_site_weights(rows)
        totals = features.site_weight_totals(rows, weights)
        self.assertEqual({1: 1.0, 2: 1.0, 3: 1.0}, totals)

    def test_deterministic_output_ordering(self) -> None:
        frame = pd.DataFrame({"a": [2, 1, 2], "b": [1, 2, 0]})
        ordered = features.deterministic_sort(frame, ["a", "b"])
        self.assertEqual([(1, 2), (2, 0), (2, 1)], list(ordered.itertuples(index=False, name=None)))


if __name__ == "__main__":
    unittest.main()
