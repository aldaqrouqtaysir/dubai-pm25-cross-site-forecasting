# Full Core Experiment Protocol v0.2

Status: Frozen before the remaining full-core results

Supersedes: `full_core_experiment_v0.1.md`

Freeze date: 28 July 2026

`full_core_experiment_v0.1.md` remains preserved unchanged.

First completed pilot:
Dubai Motor City, one-hour horizon, committed as `e626449`

Supervisor status: General research direction approved; this exact full-core protocol has not been claimed as reviewed or approved by the supervisor

## Changes from v0.1

Version 0.2 freezes three implementation details that were qualitative in
version 0.1:

1. bootstrap confidence interval, seed, and block-edge handling;
2. deterministic reproduction tolerance for the original Motor City one-hour
   pilot;
3. operational definitions of substantial RMSE and bias deterioration.

No other method, model, feature, split, dataset, metric, or interpretation rule
changes.

## Result-Sequencing Disclosure

The Dubai Motor City one-hour result was viewed before this full-core protocol
was frozen.

No core method, feature set, baseline, split, model family, quality-control
rule, or metric is being changed in response to that result. The remaining
methodology is preserved from the pre-result minimum-pilot protocol and prior
methods review.

The first frozen Dubai Motor City one-hour result remains the authoritative
result for that target fold and horizon. Any later reproduction must match the
original result within normal deterministic numerical tolerance or stop for
investigation. The original result must never be overwritten or replaced by a
more favourable rerun.

## Purpose

This protocol expands the completed minimum pilot into the full core
target-excluded transfer experiment while preserving the frozen scientific
design.

The full core experiment is intended to establish the complete four-target,
three-horizon result matrix. It is not a regulatory evaluation, public-health
warning system, causal environmental study, deployment assessment, or complete
representation of Dubai.

## Primary Research Question

Across four Dubai community-sensor sites and one-, three-, and six-hour
forecast horizons, do lightweight models developed without the target site
retain predictive skill over persistence, and what performance penalty results
from excluding the target site from model development?

## Primary Scientific Contrasts

For every target site and horizon:

1. Does a learned target-excluded model outperform persistence?
2. What performance is lost when the target site is excluded from model
   development?
3. Does Dubai-local time context add predictive information beyond PM2.5
   history?
4. Do co-recorded humidity and temperature add predictive information beyond
   PM2.5 history and time context?

F2 versus F1 measures the added predictive value of time context.

F3 versus F2 measures the added predictive value of co-recorded device-context
humidity and temperature. This comparison does not establish causal
environmental effects or precise ambient meteorology.

## Study Object

The dependent variable is a future hourly PM2.5 reading reported by a
community-operated low-cost optical sensor.

The target sensor's current and historical readings may be used as
forecast-time inputs when they would genuinely be available at forecast origin
`t`. The target site remains excluded from fitting, scaling, feature selection,
hyperparameter selection, threshold selection, and learned preprocessing in
the target-excluded regime.

## Target and Source Folds

The four target sites are:

- Dubai Motor City;
- Serena;
- Dubai Silicon Oasis;
- The Greens.

For each target fold, the other three retained sites are the source sites.

Each target fold must be constructed and evaluated separately. Station
identity is not a predictor.

Tilal Al Ghaf remains excluded.

## Frozen Data

Use only OpenAQ data-gate run:

`20260728T134212Z`

Processed-data SHA-256:

`e9169b815f9843c58b2abd170979560e620842c99628fdfa466f0cd119715b3c`

The full core experiment uses the same four locations, selected sensor
identities, provider and licence records, QC rules, timestamp convention, and
claim boundaries frozen in `minimum_pilot_v0.2.md`.

The canonical `timestamp_utc` is `period.datetimeTo.utc`, the exclusive end of
the represented hourly interval. Forecast-origin split dates use this
canonical end-of-hour convention.

The executable experiment must refuse a processed file whose SHA-256, site
identity, sensor identity, schema, or timestamp semantics differ from the
frozen record.

## Quality-Control Rules

Preserve the primary rules from `minimum_pilot_v0.2.md`:

- identical duplicate site-hour records resolve to one value and are recorded;
- conflicting duplicate site-hour records become missing;
- negative PM2.5 values are missing;
- runs of three or more consecutive exact-zero PM2.5 readings are suspicious
  flatlines and missing in the primary analysis;
- isolated zero readings are retained and flagged;
- nonzero extreme readings are retained;
- relative humidity outside 0–100 percent is missing;
- temperature is not restricted using an arbitrary narrow range;
- non-finite temperatures or demonstrated unit inconsistencies are missing;
- no interpolation, forward filling, backward filling, or model-based
  imputation is permitted;
- lags and rolling windows must contain consecutive valid hourly observations
  and must not bridge outages or QC-invalid intervals.

All QC decisions are applied without reference to target-test model
performance.

## Forecast Horizons

Evaluate direct forecasts at:

- one hour;
- three hours;
- six hours.

For horizon `h`, the target is:

`PM2.5(t + h)`

Fit a separate model for each target site, horizon, feature set, model family,
and development regime.

Do not recursively feed predictions into later forecasts.

All predictors must use information available at or before forecast origin
`t`.

## Forecast-Origin Splits

All boundaries below are inclusive forecast-origin timestamps.

### Training

`2025-10-02 00:00 UTC` through `2026-04-30 17:00 UTC`

### Validation

`2026-05-01 00:00 UTC` through `2026-06-15 17:00 UTC`

### Test

`2026-06-16 00:00 UTC` through `2026-07-27 16:00 UTC`

The existing six-hour buffers remain unchanged. Targets must not cross split
boundaries.

No source-site test-period row may enter fitting, scaling, or tuning.

A nominal origin is discarded when its target, baseline input, feature, lag,
rolling window, or required QC-valid interval is unavailable.

## Source-Site Row Eligibility

Training and validation rows must be constructed independently for each source
site.

A source row must not be excluded merely because the target site or another
source site is missing at the same timestamp. Every source row remains subject
to its own target, feature, continuity, missingness, and QC requirements.

The strict target evaluation mask applies only to competing methods within one
target-site and horizon comparison. It does not define source fitting or
validation rows.

## Feature Set F1 — PM2.5 History

- PM2.5 at `t`;
- PM2.5 at `t−1`;
- PM2.5 at `t−2`;
- PM2.5 at `t−3`;
- PM2.5 at `t−6`;
- PM2.5 at `t−12`;
- PM2.5 at `t−24`;
- rolling PM2.5 mean ending at `t` over 3 hours;
- rolling PM2.5 mean ending at `t` over 6 hours;
- rolling PM2.5 mean ending at `t` over 24 hours;
- rolling PM2.5 standard deviation ending at `t` over 6 hours;
- rolling PM2.5 standard deviation ending at `t` over 24 hours;
- PM2.5 change from `t−3` to `t`.

Rolling PM2.5 standard deviations use pandas sample standard deviation with
`ddof=1`, as confirmed before the first pilot result was run.

## Feature Set F2 — PM2.5 History and Time Context

Include every F1 feature plus:

- sine of Dubai-local hour of day;
- cosine of Dubai-local hour of day.

## Feature Set F3 — Full Sensor Context

Include every F2 feature plus:

### Relative Humidity

- relative humidity at `t`;
- relative humidity at `t−1`;
- relative humidity at `t−3`;
- relative humidity at `t−6`.

### Temperature

- temperature at `t`;
- temperature at `t−1`;
- temperature at `t−3`;
- temperature at `t−6`.

## Excluded Features

Do not add:

- day of week;
- station identity or target-site identifiers;
- readings from other sites at prediction time;
- future PM2.5, humidity, temperature, or weather;
- external weather;
- new lags;
- new rolling windows;
- post-result-selected features.

## Primary Baseline — Persistence

For every horizon `h`:

`prediction for t+h = PM2.5 at t`

## Secondary Baseline — Same Hour Previous Day

For a target at `t+h`, use the observed PM2.5 reading for the same target hour
on the previous day:

`prediction for t+h = PM2.5 at t+h−24`

Therefore the required inputs are:

- one-hour horizon: PM2.5 at `t−23`;
- three-hour horizon: PM2.5 at `t−21`;
- six-hour horizon: PM2.5 at `t−18`.

No rolling-mean baseline is added.

## Ridge Regression

Candidate alpha values:

- 0.1;
- 1;
- 10;
- 100.

For target-excluded tuning, fit `StandardScaler` using eligible source training
rows only and apply it unchanged to source validation rows. Select alpha using
source validation only.

After selection, fit a new scaler and Ridge model using eligible source
training plus validation rows. Motor City or any other current target site must
not enter target-excluded scaling or fitting.

Resolve an exact Ridge validation tie in favour of the larger alpha.

## Histogram Gradient Boosting

Use the frozen grid:

- maximum iterations: 200;
- learning rate: 0.05 or 0.10;
- maximum leaf nodes: 7 or 15;
- minimum samples per leaf: 20 or 50;
- L2 regularization: 0 or 1;
- early stopping: disabled.

Use the deterministic random state frozen by the implementation where
supported.

Exact hyperparameter ties are resolved in favour of:

1. fewer leaves;
2. larger minimum leaves;
3. stronger L2 regularization;
4. lower learning rate.

These tie rules were confirmed before the first pilot result was run.

## Fixed Learned Configurations

Report all six configurations:

- Ridge F1;
- Ridge F2;
- Ridge F3;
- histogram gradient boosting F1;
- histogram gradient boosting F2;
- histogram gradient boosting F3.

Do not hide a configuration because it performs poorly.

Do not add Random Forest, XGBoost, LightGBM, neural networks, graph models,
automated model search, or any other model family.

## Equal Source-Site Weighting

For target-excluded fitting, each of the three source sites receives equal
total fitting weight. If source site `j` contributes `n_j` eligible rows, each
row receives weight proportional to `1/n_j`.

For the seen-site pooled refit, each of the four sites receives equal total
fitting weight.

Weighted learned preprocessing must respect the same site balance.

## Hyperparameter Selection

For each target site, horizon, feature set, and model family:

1. fit each candidate on independently eligible training rows from the three
   source sites;
2. evaluate it on independently eligible validation rows from those sources;
3. calculate validation MAE separately for each source;
4. calculate the unweighted mean of the three source-site MAEs;
5. select the lowest macro-source validation MAE;
6. resolve exact ties using the frozen regularization and simplicity rules;
7. refit using eligible pre-test rows as specified by the development regime;
8. evaluate once on the untouched target-test mask.

The current target site's results must not influence feature definitions,
scaling, hyperparameter selection, model selection, or threshold selection.

No learned configuration may be declared primary merely because it performed
best in the Dubai Motor City one-hour pilot.

## Regime A — Target-Excluded Transfer

For every target site and horizon:

- the target site contributes no fitting, scaling, feature-selection, or
  tuning rows;
- the other three retained sites are the sources;
- recent target-site observations may be used only as legitimate
  forecast-time inputs;
- fitted parameters remain frozen during target testing.

This is the primary transfer regime.

## Regime B — Seen-Site Pooled Comparator

For every target site and horizon:

- use the source-selected feature definition and hyperparameters unchanged;
- fit using eligible pre-test rows from all four sites, including the current
  target site;
- give each site equal total fitting weight;
- do not use station identity;
- evaluate on exactly the same target timestamps as Regime A.

This comparator estimates the benefit of admitting the target site into model
development.

## Transfer Penalty

For a fixed target, horizon, feature set, and model family:

`transfer penalty = target-excluded MAE − seen-site pooled MAE`

A positive value means excluding the target site worsened MAE.

## Common Target Evaluation Masks

Construct one strict common target evaluation mask separately for each:

- target site;
- forecast horizon.

The mask must require:

- a valid target at `t+h`;
- a valid persistence input at `t`;
- a valid same-hour-previous-day input at `t+h−24`;
- every F1 feature;
- both F2 time variables;
- every F3 humidity and temperature feature;
- no target, baseline, lag, or rolling window crossing a missing or QC-invalid
  hour.

Use the same ordered target timestamps for:

- both baselines;
- all six fixed learned configurations;
- target-excluded models;
- seen-site pooled comparators.

Reject duplicate forecast-origin or target timestamps. Verify that the ordered
actual target values are identical across all competing prediction series.

No method may improve its score by dropping difficult rows.

## Primary Metrics

- mean absolute error, MAE;
- persistence-relative MAE skill.

Persistence-relative skill is:

`1 − model MAE / persistence MAE`

Positive skill means the method beats persistence; zero is a tie; negative
skill means persistence is better.

## Secondary Metrics

- RMSE;
- mean bias, defined as prediction minus observed;
- valid forecast count;
- transfer penalty;
- R² as context only.

Do not calculate or interpret:

- MAPE;
- official AQI accuracy;
- health-warning metrics;
- regulatory-exceedance metrics.

## Full-Core Reporting

Report:

- every target site separately;
- every horizon separately;
- every feature/model configuration separately;
- both development regimes separately;
- the unweighted macro-average across the four target sites for each fixed
  method, horizon, and regime;
- the minimum-to-maximum range across sites;
- the number of target sites with positive persistence-relative skill.

All six fixed learned configurations must be displayed before discussing which
configuration appears most consistent.

The first Motor City result must not determine a selectively reported primary
configuration.

## Interpretation Rules

At each horizon, evidence supporting transferable forecasting for a fixed
target-excluded learned configuration requires:

- positive persistence-relative skill at at least three of four target sites;
- positive unweighted macro-average skill;
- no substantial RMSE deterioration;
- no substantial mean-bias deterioration;
- evidence not driven by only one favourable target site.

The previously discussed 5 percent macro-average skill threshold may be
reported as a project-level supportive benchmark, not a universal scientific
standard.

A negative, mixed, or null result remains valid and must be reported.

Do not change models, grids, features, QC rules, or evaluation masks after
seeing weak results.

## Operational deterioration definitions

These are project-level conventions, not universal environmental standards.

### Substantial RMSE deterioration

A model has substantial RMSE deterioration when:

`model RMSE > 1.05 × persistence RMSE`

This means RMSE is more than 5% worse than persistence.

### Substantial mean-bias deterioration

A model has substantial bias deterioration when:

`absolute(model bias) − absolute(persistence bias) > max(0.25 µg/m³, 0.10 × persistence MAE)`

Bias is defined as mean prediction minus mean observation.

Report the underlying RMSE and bias values even when the threshold is not
crossed.

Do not use either rule to hide or remove a model result.

## Primary Result Matrix

Complete the primary four-site by three-horizon matrix before secondary
analyses.

The primary matrix consists of:

- four target-site folds;
- three direct horizons;
- two baselines;
- six learned feature/model configurations;
- target-excluded and seen-site pooled learned-model regimes.

The authoritative Motor City one-hour cell is integrated from the first frozen
run rather than replaced.

## Secondary Analysis 1 — Flatline-Retained Sensitivity

Repeat the fixed primary analysis while retaining suspicious exact-zero
flatline readings that were missing in the primary QC table.

Keep every other data, feature, split, mask, weighting, model, grid, metric, and
reporting rule unchanged.

This sensitivity must not replace the primary results.

## Secondary Analysis 2 — Common-Complete-Timestamp Sensitivity

For each horizon, restrict evaluation to forecast origins that satisfy the
strict common target mask for all four target sites.

Use those same cross-site-complete origins for every method within that
horizon. Keep fitting and hyperparameter selection unchanged.

This sensitivity assesses whether differing site-level availability influences
cross-site summaries. It must not replace the primary per-target masks or
results.

## Paired moving-block bootstrap specification

This is Secondary Analysis 3. After the primary matrix is complete, use a
paired moving-block bootstrap with the following frozen specification:

- use 2,000 replicates;
- use NumPy random seed `20260728`;
- report 95% percentile intervals using the 2.5th and 97.5th percentiles;
- use overlapping, non-circular 24-hour moving blocks;
- identify uninterrupted hourly timestamp segments before constructing blocks;
- no block may cross a missing timestamp, QC-invalid gap, or discontinuity;
- resample the same timestamp blocks jointly for every paired comparison,
  including learned model versus persistence, target-excluded versus seen-site
  pooled, and persistence-relative skill;
- sample valid blocks with replacement until at least the original evaluation
  length is reached;
- concatenate the sampled blocks and truncate to the original evaluation
  length;
- do not wrap the final test timestamps back to the start;
- if fewer than two distinct valid 24-hour blocks exist, report the interval as
  unavailable and require manual review.

Within each target site, horizon, and fixed comparison, retain the pairing of
predictions and observations on the common evaluation timestamps.

Estimate intervals for:

- model-versus-persistence MAE difference;
- persistence-relative skill;
- target-excluded versus seen-site MAE difference.

Confidence intervals describe uncertainty within the observed test period and
do not imply inference to all Dubai locations.

The bootstrap is a secondary uncertainty analysis and must not replace the
point estimates or primary result matrix.

## Optional Higher-Reading Subset

A higher-reading subset analysis remains optional. It must be labelled
secondary, use a threshold defined without target-test optimization, and must
not delay or replace the core result matrix.

## Authoritative Motor City one-hour reproduction gate

The original result committed as `e626449` remains authoritative.

Before publishing the generalized full-core results, reproduction of the Motor
City one-hour fold must confirm:

- identical ordered evaluation timestamps;
- identical valid-forecast count;
- identical ordered actual values;
- identical selected hyperparameters;
- exact equality for persistence and previous-day baseline predictions;
- learned predictions and numerical metrics equal within relative tolerance
  `1e-8` and absolute tolerance `1e-10`.

The tolerance permits only insignificant floating-point variation.

If any required comparison exceeds the tolerance:

1. stop the experiment;
2. do not overwrite the original result;
3. preserve all diagnostic output;
4. record the mismatch in `decision_log.md`;
5. investigate before proceeding.

Software and dependency versions must be recorded for the reproduction run.

## First Pilot Integration

The authoritative result directory is:

`results/minimum_pilot_v0.2/first-frozen-run`

The authoritative result commit is:

`e626449`

This result supplies the primary result for:

- target: Dubai Motor City;
- horizon: one hour.

A generalized full-core runner may reproduce this fold only as an integrity
check.

If reproduced values differ beyond normal deterministic numerical tolerance:

1. stop;
2. do not overwrite the original;
3. do not substitute the reproduction into the core matrix;
4. investigate the difference;
5. append the issue and resolution to `decision_log.md`.

The original result must not be replaced by a more favourable rerun.

## Leakage and Integrity Checks

For every target/horizon run, verify and record:

- the frozen data and protocol identities;
- target absence from target-excluded fitting, scaling, and tuning;
- source fitting labels end before the target test split;
- no source test-period origins enter model development;
- every feature timestamp is at or before `t`;
- the target is exactly `t+h`;
- no lag or rolling window crosses missing or QC-invalid hours;
- no future humidity or temperature enters predictors;
- source validation alone determines hyperparameters;
- site weights sum equally;
- all methods use identical target timestamps and actual values;
- row counts are nonzero and plausible;
- the Motor City one-hour authoritative result is preserved.

Stop and investigate any failed check.

## Output Contract

Write every future full-core run beneath a unique non-existing directory:

`results/full_core_experiment_v0.2/<run_id>/`

Expected high-level outputs:

- `site_horizon_metrics.csv`;
- `predictions.csv`;
- `selected_hyperparameters.json`;
- `source_validation_scores.csv`;
- `row_counts.csv`;
- `transfer_penalties.csv`;
- `macro_summary.csv`;
- `bootstrap_intervals.csv`;
- `sensitivity_results.csv`;
- `leakage_checklist.json`;
- `leakage_checklist.md`;
- `full_core_report.md`;
- `site_horizon_skill_plot.png`;
- `transfer_penalty_plot.png`.

Never overwrite an existing output or staging directory.

The report must display null and negative results, identify target-excluded and
seen-site regimes, distinguish primary from secondary analyses, and preserve
the claim boundaries below.

## Claim Boundaries

Preserve every boundary in `claim_boundaries.md`.

This remains a study of readings reported by community-operated low-cost
optical sensors.

It does not establish:

- regulatory-grade ambient PM2.5 measurements;
- official Dubai air-quality measurements or official AQI;
- clinical or public-health warning reliability;
- formal calibration;
- pollution-source attribution;
- causal environmental effects;
- complete neighbourhood exposure or representation of all Dubai locations;
- citywide deployment readiness.

The study may evaluate short-term predictability, persistence-relative
performance, cross-location transfer, transfer penalties, predictive value of
co-recorded device context, and sensitivity to missingness and suspicious
flatlines.

## Result Governance

Do not rerun a valid result to search for better performance, alternate
hyperparameters, more favourable timestamps, or a different conclusion.

A rerun is permitted only for a documented implementation failure or
environment interruption that occurred before a valid result was produced.
Preserve failed-run evidence and record the reason.

No conference abstract may be drafted by treating this protocol as a result.

## Versioning

No substantive change may be made silently after full-core results are viewed.

A substantive change requires:

1. a new decision-log entry;
2. an explanation of the reason;
3. a new protocol version;
4. preservation of `full_core_experiment_v0.1.md` and
   `full_core_experiment_v0.2.md`;
5. disclosure of whether any relevant results had already been viewed.

Typographical corrections that do not affect methodology must still be
documented transparently.
