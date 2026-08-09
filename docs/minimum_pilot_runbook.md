# Minimum Forecasting Pilot v0.2 Reproduction Runbook

## Purpose

This command implements the frozen, leakage-safe, one-hour minimum pilot for
community-operated low-cost PM2.5 sensor readings. It compares persistence,
same-hour-previous-day persistence, Ridge regression, and histogram gradient
boosting at Dubai Motor City under target-excluded and seen-site pooled
development regimes.

It does not establish regulatory-grade or official air-quality measurements,
medical or public-health performance, causal effects, complete neighbourhood
exposure, citywide readiness, or deployment suitability.

## Prerequisites

- a local checkout of this repository;
- a clean working tree;
- Python 3.11 or newer;
- packages installed from `requirements.txt`;
- frozen protocol `protocols/minimum_pilot_v0.2.md`;
- frozen processed run `20260728T134212Z` retained locally beneath the ignored
  `data/processed/runs/` tree.

Install dependencies from the repository root:

```powershell
& ".\.venv\Scripts\python.exe" -m pip install -r requirements.txt
```

The pilot does not use OpenAQ or an API key.

## Frozen Inputs

- Protocol: `protocols/minimum_pilot_v0.2.md`
- Protocol SHA-256:
  `05fc06c6f94ef5ba3eda05047e145f4756931e41c8c717f8ffd16526efa3d594`
- Data run: `20260728T134212Z`
- Processed-data SHA-256:
  `e9169b815f9843c58b2abd170979560e620842c99628fdfa466f0cd119715b3c`
- Target: Dubai Motor City
- Sources: Serena, Dubai Silicon Oasis, and The Greens
- Horizon: one hour

The executable refuses to continue if the processed file hash, manifest run,
site identities, selected sensor IDs, UTC timestamps, hourly grid, or required
columns differ from the frozen record.

## Frozen Implementation Details

- Rolling PM2.5 standard deviations use pandas sample standard deviation with
  `ddof=1`.
- Exact histogram-gradient-boosting hyperparameter ties are resolved in favour
  of fewer leaves, larger minimum leaves, stronger L2 regularization, and then
  lower learning rate.
- These implementation details were confirmed before the real pilot results
  were viewed.
- Neither detail changes protocol v0.2's scientific question or evaluation
  design.

## Review Before an Independent Run

Before running:

1. Confirm the implementation and synthetic tests have been reviewed.
2. Confirm protocol v0.2 still matches its frozen hash.
3. Confirm no prior result directory uses the intended run ID.
4. Confirm the ignored processed file and retrieval manifest match the frozen
   identities and hashes.
5. Treat the output as an independent reproduction attempt, not as a
   replacement for the frozen submitted result.

## Exact Command

From the repository root:

```powershell
& ".\.venv\Scripts\python.exe" src\minimum_pilot.py
```

For an explicit unique run ID:

```powershell
& ".\.venv\Scripts\python.exe" src\minimum_pilot.py --run-id first-frozen-run
```

An explicit non-existing output directory is also supported:

```powershell
& ".\.venv\Scripts\python.exe" src\minimum_pilot.py --output-dir local_outputs\pilot-run
```

The command refuses to overwrite an existing output or staging directory.

## Expected Runtime

Runtime depends on the computer and scikit-learn version. The fixed histogram
gradient boosting grid contains 16 candidates for each of F1, F2, and F3;
Ridge has four candidates per feature set. Expect minutes rather than an
instant response. Do not interrupt merely because the grid is still running.

## Generated Outputs

The default destination is:

`results/minimum_pilot_v0.2/<run_id>/`

Each completed run contains:

- `metrics.csv`;
- `predictions.csv`;
- `selected_hyperparameters.json`;
- `source_validation_scores.csv`;
- `row_counts.csv`;
- `feature_columns.json`;
- `data_and_protocol_manifest.json`;
- `leakage_checklist.json`;
- `leakage_checklist.md`;
- `pilot_report.md`;
- `observations_vs_forecasts.png`;
- `errors_over_time.png`.

Files are first written to a unique staging directory and published only after
the output contract and executable leakage checks pass.

## What a Successful Run Means

A successful command means:

- the frozen data and protocol identities passed;
- every source site contributed independently eligible rows;
- source sites received equal total fitting weight;
- source-only validation selected hyperparameters using macro-site MAE;
- target-excluded fitting and Ridge scaling excluded Motor City;
- the seen-site comparator reused source-selected hyperparameters;
- all methods used one strict F3-complete Motor City test mask;
- the registered outputs were created.

It does not mean that forecasting succeeded scientifically. Positive, null, and
negative results must all be retained and reviewed.

F2 versus F1 measures the value of Dubai-local time context. F3 versus F2
measures the added predictive value of co-recorded device-context humidity and
temperature; it does not establish causal environmental effects or precise
ambient meteorology.

## Safe Stop Conditions

Stop without bypassing a check if:

- the frozen file or manifest is missing;
- the processed-data SHA-256 differs;
- site names, IDs, sensor IDs, timestamps, columns, or row counts conflict with
  the frozen manifest;
- credentials or credential-like columns appear;
- Tilal Al Ghaf appears;
- any site-hour is duplicated or the hourly grid is ambiguous;
- a source split or the common target mask has no eligible rows;
- source weights do not sum equally by site;
- Motor City enters target-excluded fitting, scaling, or tuning;
- source test-period rows enter fitting;
- methods receive different target timestamps;
- any leakage-checklist item fails;
- the intended results or staging directory already exists.

Do not weaken a check or alter the protocol after seeing an error or result.

## Leakage Review

Open both:

- `leakage_checklist.json` for machine-readable evidence;
- `leakage_checklist.md` for the human checklist.

Then verify:

- target-excluded fitting and scaling location IDs;
- latest source fitting target timestamp;
- source-only validation location IDs;
- equal site-weight totals;
- common forecast count and timestamps;
- frozen processed-data hash;
- target offset and feature-window rules.

Also compare `row_counts.csv` across sites and feature sets. A large or
unexpected loss of eligible rows requires an audit before interpreting metrics.

## Local Output Boundaries

The public candidate already contains the reviewed implementation and
aggregate full-core evidence. New local run outputs should remain uncommitted
unless a separate public-release review explicitly approves them.

Material that could be considered for a separate future release after review:

- implementation and synthetic tests;
- this runbook;
- small result summaries, manifests, leakage checklists, and figures if the
  repository's result-governance decision permits them.

Must not be committed:

- anything beneath `data/raw/` except `.gitkeep`;
- anything beneath `data/processed/` except `.gitkeep`;
- API keys or credentials;
- temporary staging directories;
- results that have not passed human leakage and claim-boundary review.

## Reproduction Discipline

The first valid frozen run already exists in the private authoritative record.
Do not use a new public reproduction attempt to search for better performance,
alternate hyperparameters, more favourable timestamps, or a different
conclusion, and do not describe it as replacing the frozen result.

A rerun is appropriate only for a documented implementation failure or
environmental interruption that occurred before a valid result was produced.
Preserve the failed-run evidence, record the reason, and never overwrite either
run.

## Final Checklist

- [ ] Clean tree confirmed.
- [ ] Frozen protocol and processed-data hash confirmed.
- [ ] No prior destination or staging directory exists.
- [ ] Synthetic warning-as-error test suite passes.
- [ ] The output is identified as an independent reproduction attempt.
- [ ] Exact frozen command is used without changing the scientific design.
- [ ] All twelve output files exist.
- [ ] Leakage checklist passes and is independently reviewed.
- [ ] Every method has the same Motor City forecast count and timestamps.
- [ ] Null and negative results remain visible.
- [ ] Claim boundaries are preserved.
- [ ] Raw and processed hourly observations remain ignored.
- [ ] No selective rerun is performed.
