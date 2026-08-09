# Reviewed Full-Core Aggregate Evidence

This directory contains a curated aggregate-only snapshot from the first frozen
full-core v0.2 run. No file contains hourly observations or row-level
predictions.

## Tables and metadata

| File | Rows | Purpose |
| --- | ---: | --- |
| [`macro_summary.csv`](macro_summary.csv) | 42 | Macro metrics across four sites for baselines and six learned configurations |
| [`site_horizon_metrics.csv`](site_horizon_metrics.csv) | 168 | Metrics aggregated within each site, horizon, method, regime, and feature set |
| [`bootstrap_intervals.csv`](bootstrap_intervals.csv) | 216 | Site-level paired moving-block bootstrap intervals |
| [`transfer_penalties.csv`](transfer_penalties.csv) | 72 | Target-excluded minus seen-site pooled MAE comparisons |
| [`sensitivity_results.csv`](sensitivity_results.csv) | 420 | Flatline-retained and cross-site-complete sensitivity summaries |
| [`selected_hyperparameters.json`](selected_hyperparameters.json) | — | Source-validation selections for every target-site/horizon fold |
| [`data_and_protocol_manifest.json`](data_and_protocol_manifest.json) | — | Frozen input identities, hashes, runtime, and relative data paths |

## Integrity summaries

- [`reproduction_gate.md`](reproduction_gate.md) records that the authoritative
  Motor City one-hour integrity reproduction passed at the frozen tolerances.
- [`leakage_checklist.md`](leakage_checklist.md) records that every mandatory
  executable full-core leakage and output-integrity check passed.

These checks validate the implementation contract; they are not external
validation or evidence of regulatory suitability.

## Figures

![Target-excluded skill by site and horizon](site_horizon_skill_plot.png)

![Transfer penalties](transfer_penalty_plot.png)

The figures are direct frozen outputs. They were inspected for public-release
safety and contain aggregate metrics, site names, configuration labels, and
horizons only.

## Deliberate exclusions

The generated full report is omitted because it largely duplicates these
tables. Raw and processed measurements, source-validation rows, row counts,
row-level predictions, and minimum-pilot result artifacts remain private.
Interpretation is provided in [`../../../RESULTS.md`](../../../RESULTS.md).
