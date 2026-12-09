"""Check that headline numbers in the README match the frozen aggregate tables.

These tests read only README.md and two files in
results/full_core_experiment_v0.2/aggregate/ (macro_summary.csv and
bootstrap_intervals.csv). They do not rerun an experiment or call a network
service.
"""

from __future__ import annotations

import csv
import re
import unittest
from itertools import product
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MACRO_SUMMARY = ROOT / "results/full_core_experiment_v0.2/aggregate/macro_summary.csv"
BOOTSTRAP = ROOT / "results/full_core_experiment_v0.2/aggregate/bootstrap_intervals.csv"
README = ROOT / "README.md"

# horizon -> (displayed macro-skill range, configurations positive at all four sites)
EXPECTED = {
    1: ("1.0%–4.0%", 3),
    3: ("4.0%–8.9%", 6),
    6: ("12.1%–18.5%", 6),
}
CONFIGURATIONS = tuple(product(("ridge", "histogram_gradient_boosting"), ("F1", "F2", "F3")))
RESULT_ROW = re.compile(
    r"^\| (\d+) hours? \| ([^|]+?) \| (\d+)/(\d+) \|$",
    re.MULTILINE,
)


def target_excluded_rows() -> list[dict[str, str]]:
    with MACRO_SUMMARY.open(newline="", encoding="utf-8") as handle:
        return [row for row in csv.DictReader(handle) if row["regime"] == "target_excluded"]


class PublishedClaimsTest(unittest.TestCase):
    def test_six_configurations_per_horizon(self) -> None:
        rows = target_excluded_rows()
        actual = [
            (int(row["horizon_hours"]), (row["method"], row["feature_set"]))
            for row in rows
        ]
        self.assertCountEqual(actual, product(EXPECTED, CONFIGURATIONS))

    def test_macro_skill_ranges_and_site_consistency(self) -> None:
        rows = target_excluded_rows()
        for horizon, (expected_range, expected_consistent) in EXPECTED.items():
            at_horizon = [row for row in rows if int(row["horizon_hours"]) == horizon]
            skills = [float(row["mean_persistence_relative_mae_skill"]) * 100 for row in at_horizon]
            self.assertTrue(all(skill > 0 for skill in skills), horizon)
            displayed = f"{min(skills):.1f}%–{max(skills):.1f}%"
            self.assertEqual(displayed, expected_range, horizon)
            consistent = sum(int(row["positive_skill_site_count"]) == 4 for row in at_horizon)
            self.assertEqual(consistent, expected_consistent, horizon)

    def test_bias_deterioration_flag_total(self) -> None:
        total = sum(
            int(row["substantial_bias_deterioration_site_count"])
            for row in target_excluded_rows()
        )
        self.assertEqual(total, 15)

    def test_site_level_skill_intervals_above_zero(self) -> None:
        with BOOTSTRAP.open(newline="", encoding="utf-8") as handle:
            rows = [
                row for row in csv.DictReader(handle)
                if row["comparison"] == "persistence_relative_mae_skill"
            ]
        sites = {row["target_location_id"] for row in rows}
        self.assertEqual(len(sites), 4)
        actual = [
            (row["target_location_id"], int(row["horizon_hours"]), (row["method"], row["feature_set"]))
            for row in rows
        ]
        self.assertCountEqual(actual, product(sites, EXPECTED, CONFIGURATIONS))
        self.assertTrue(all(row["available"] == "True" for row in rows))
        self.assertEqual(sum(float(row["lower_95"]) > 0 for row in rows), 41)

    def test_readme_states_the_verified_values(self) -> None:
        readme = README.read_text(encoding="utf-8")
        _, heading, after_heading = readme.partition("\n## Results\n")
        self.assertTrue(heading, "README must have a Results section.")
        results = after_heading.partition("\n## ")[0]
        expected_rows = [
            (str(horizon), skill_range, str(consistent), str(len(CONFIGURATIONS)))
            for horizon, (skill_range, consistent) in EXPECTED.items()
        ]
        self.assertCountEqual(RESULT_ROW.findall(results), expected_rows)
        self.assertIn("15/72 site–horizon–configuration results", results)
        self.assertIn("41/72 site-level paired moving-block bootstrap", results)


if __name__ == "__main__":
    unittest.main()
