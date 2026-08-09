# Full-Core Experiment v0.2 Reproduction Runbook

## Purpose

This command implements the frozen four-site, three-horizon cross-site
forecasting experiment for readings reported by community-operated low-cost
PM2.5 sensors in Dubai. It does not call OpenAQ and does not require an API key
or internet connection.

The experiment does not establish regulatory-grade or official air-quality
measurements, official AQI, medical or public-health performance, causal
environmental effects, complete neighbourhood exposure, citywide conclusions,
or deployment readiness.

## Prerequisites

- a local checkout of this repository;
- a clean working tree;
- Python 3.11 or newer;
- the existing `.venv` with `requirements.txt` installed;
- frozen protocol `protocols/full_core_experiment_v0.2.md` at commit `edfb7e4`;
- frozen processed and raw-long files from run `20260728T134212Z`;
- a locally reconstructed authoritative first-pilot artifact set at
  `results/minimum_pilot_v0.2/first-frozen-run` that matches every frozen hash;
- completed synthetic tests and independent review of the implementation.

The processed-data SHA-256 must be:

`e9169b815f9843c58b2abd170979560e620842c99628fdfa466f0cd119715b3c`

The executable verifies the full-core protocol, processed data, raw-long data,
retrieval manifest, site identities, sensor identities, timestamps, and
authoritative pilot before publishing anything.

The processed data, raw-long data, and authoritative first-pilot artifacts are
not included in this public candidate. The runner must stop unless all required
local artifacts match the frozen hashes.

## Conditional Runner Command

From the repository root, run once with an unused ID:

```powershell
& ".\.venv\Scripts\python.exe" src\full_core_experiment.py --run-id first-full-core-run
```

The command refuses an existing destination or staging directory.

## Likely Runtime

The primary analysis fits 12 target–horizon folds, with six learned
configurations and two development regimes. It then repeats the complete
analysis for the flatline-retained sensitivity and runs 2,000-replicate paired
block bootstraps. Runtime is expected to be substantial—potentially tens of
minutes or longer depending on the workstation and installed scikit-learn
version. Do not interrupt merely because the fixed grids are still running.

## Reproduction Gate

The Dubai Motor City one-hour fold runs first as an integrity reproduction.
Before any remaining fold is run, it must match the result committed as
`e626449`:

- identical ordered forecast-origin and target timestamps;
- identical count and ordered actual values;
- identical selected hyperparameters;
- exactly equal persistence and previous-day baseline predictions;
- learned predictions and metrics within `rtol=1e-8`, `atol=1e-10`.

If the gate fails, the program stops, preserves the original result, and writes
a diagnostic beneath the ignored `data/processed/full_core_diagnostics/`
location. Investigate and document the mismatch before proceeding. Never
replace the authoritative pilot.

## Primary Analysis

For each of four targets and one-, three-, and six-hour direct horizons, the
program evaluates:

- persistence;
- same target hour on the previous day;
- Ridge F1, F2, and F3;
- histogram gradient boosting F1, F2, and F3;
- target-excluded and seen-site pooled learned-model regimes.

Every method within a target–horizon fold uses the same strict F3-complete
ordered timestamps and actual values. The expected primary metric contract is
168 rows.

## Sensitivity Analyses

The flatline-retained sensitivity reconstructs only exact-zero PM2.5 values
that the frozen data gate invalidated solely because they formed suspicious
flatline runs. Reconstruction uses the hash-verified raw-long export. If any
flagged value cannot be reconstructed exactly, or has another invalidating
reason, the experiment stops rather than guessing.

The cross-site-complete sensitivity intersects primary valid forecast origins
across all four sites separately by horizon. It restricts already generated
predictions and does not retrain or retune models.

Neither sensitivity replaces the primary results.

`sensitivity_results.csv` contains both site and macro records:

- 168 flatline-retained site rows;
- 42 flatline-retained macro rows;
- 168 cross-site-complete-timestamp site rows;
- 42 cross-site-complete-timestamp macro rows.

The `summary_level` column distinguishes `site` from `macro`, for a fixed total
of 420 rows. Shared-origin count and date-range fields are attached to both
cross-site-complete levels.

## Bootstrap Interpretation

The paired moving-block bootstrap uses:

- 2,000 replicates;
- NumPy seed `20260728`;
- overlapping, non-circular 24-hour blocks;
- uninterrupted hourly segments only;
- joint timestamp blocks for every paired comparison;
- 2.5th and 97.5th percentile limits.

Intervals describe uncertainty within the observed test period. They do not
imply inference to all Dubai locations. Fewer than two distinct valid blocks is
a mandatory manual-review stop.

## Generated Outputs

A successful run is published atomically beneath:

`results/full_core_experiment_v0.2/<run_id>/`

It contains:

- `site_horizon_metrics.csv`;
- `predictions.csv`;
- `selected_hyperparameters.json`;
- `source_validation_scores.csv`;
- `row_counts.csv`;
- `transfer_penalties.csv`;
- `macro_summary.csv`;
- `bootstrap_intervals.csv`;
- `sensitivity_results.csv`;
- `reproduction_gate.json`;
- `reproduction_gate.md`;
- `leakage_checklist.json`;
- `leakage_checklist.md`;
- `data_and_protocol_manifest.json`;
- `full_core_report.md`;
- `site_horizon_skill_plot.png`;
- `transfer_penalty_plot.png`.

## Progress Messages

The command reports frozen-input verification, each of the twelve primary
folds, the Motor City reproduction gate, primary completion, each of the twelve
flatline-sensitivity folds, shared-timestamp sensitivity, bootstrap execution,
output validation, atomic publication, and the completed path.

These messages contain no metrics, rankings, selected best method, or partial
scientific interpretation.

## Safe Stop Conditions

Do not bypass a stop if:

- any frozen hash, commit identity, manifest, site, sensor, or timestamp check
  fails;
- the authoritative reproduction gate fails;
- a source site has no eligible training or validation rows;
- the target enters target-excluded fitting, scaling, or selection;
- source test rows enter fitting;
- per-site fitting weights are unequal;
- methods use different target timestamps or actual values;
- predictions are duplicated;
- the 168-row primary contract fails;
- flatline values cannot be reconstructed losslessly;
- bootstrap blocks are insufficient;
- any leakage checklist item fails;
- the destination or staging directory exists.

## Leakage Review

Inspect both `leakage_checklist.json` and `leakage_checklist.md`. Confirm the
frozen hashes, target-exclusion evidence, source-only selection IDs, direct
horizon construction, equal site weights, common masks, row counts,
reproduction status, and unique output destination.

Also inspect `row_counts.csv` for unexpectedly severe availability loss before
interpreting performance.

## Local Output Boundaries

The public candidate already contains the reviewed implementation and selected
aggregate evidence. New local outputs should remain uncommitted unless a
separate scientific, data-licensing, privacy, and public-release review
explicitly approves them.

Do not commit:

- raw or processed hourly data;
- API keys, credentials, or secrets;
- staging or diagnostic directories;
- results that have not passed human leakage and claim-boundary review.

## Reproduction Discipline

The first valid full-core result already exists in the private authoritative
record. Do not use a new public reproduction attempt to seek better metrics,
hyperparameters, timestamps, or conclusions, and do not describe it as
replacing the frozen submitted result. Preserve failed attempts and never
overwrite a run.

## Final Checklist

- [ ] Clean starting state confirmed.
- [ ] Protocol and frozen-data hashes confirmed.
- [ ] Synthetic tests, warnings-as-errors tests, and dependency checks pass.
- [ ] The output is identified as an independent reproduction attempt.
- [ ] Unique run ID selected.
- [ ] Exact command is run once.
- [ ] Reproduction gate passes before other folds.
- [ ] All 168 primary rows and every output file exist.
- [ ] Leakage checklist and row counts receive human review.
- [ ] Primary and sensitivity findings remain distinct.
- [ ] Positive, null, and negative findings remain visible.
- [ ] Claim boundaries are preserved.
- [ ] No selective rerun is performed.
