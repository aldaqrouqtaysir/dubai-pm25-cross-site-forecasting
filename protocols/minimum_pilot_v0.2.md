# Minimum Pilot Protocol v0.2

Status: Frozen before model results

Freeze date: 28 July 2026

Supersedes: `minimum_pilot_v0.1.md`

Study stage: Minimum one-site, one-hour pilot

Supervisor status: General research direction approved; exact protocol not yet reviewed or approved by the supervisor

> **Warning:** This protocol was written before the first forecasting results were generated. Substantive changes must be recorded in `decision_log.md` and released as a new protocol version rather than silently editing v0.2 after results are known.

Protocol v0.1 remains preserved as the original pre-data-gate protocol.

## Changes from v0.1

- OpenAQ hourly timestamps were verified from live API responses.
- `timestamp_utc` is defined as `period.datetimeTo.utc`, the exclusive end of the represented hourly interval.
- The preliminary feasibility notebook used `period.datetimeFrom.utc` and therefore labelled the same intervals by their start time.
- All pilot split dates are now explicitly interpreted as canonical end-of-hour forecast-origin timestamps.
- The split boundaries themselves remain unchanged.
- A nominal origin is discarded when a required lag or rolling feature is unavailable; therefore the first eligible training origin may occur after the nominal split start.
- The pilot is frozen to successful data-gate run `20260728T134212Z`.
- The processed-data SHA-256 is:
  `e9169b815f9843c58b2abd170979560e620842c99628fdfa466f0cd119715b3c`.
- The raw-response aggregate SHA-256 is:
  `6139b3e8a1452c34abd1e869f1c4684e12ecf1f3c6d6debb1deff073d12bae15`.

## Purpose

The pilot tests whether the complete forecasting pipeline is scientifically valid before expanding to all four locations and all forecast horizons.

The pilot is not intended to establish final conference findings.

## Primary Research Question

Can lightweight forecasting models developed using three Dubai community-sensor sites improve one-hour-ahead PM2.5 forecasts at a fourth monitoring site excluded from model development, relative to persistence?

## Primary Scientific Contrasts

1. Does a learned model outperform persistence?
2. What performance is lost when the target site is excluded from model development?
3. Do co-recorded temperature and relative-humidity readings add predictive information beyond PM2.5 history and time-of-day context?

## Study Object

The dependent variable is the future hourly PM2.5 reading reported by a community-operated low-cost optical sensor.

The study does not predict PM2.5 at a location without an operating sensor.

The target sensor's own current and historical readings may be used as forecast inputs when they would genuinely be available at forecast issue time.

The target site remains excluded from all model fitting, scaling, feature selection, hyperparameter tuning, threshold selection, and learned preprocessing in the target-excluded experiment.

See [`claim_boundaries.md`](../claim_boundaries.md) for the complete claim boundaries.

The pilot does not establish:

- regulatory-grade ambient PM2.5 concentration;
- official Dubai air-quality measurements;
- AQI compliance;
- public-health warning reliability;
- formal sensor calibration;
- pollution-source attribution;
- complete neighbourhood representation;
- causal effects of humidity or temperature;
- citywide deployment readiness.

## Data Source

OpenAQ API observations reported by community AirGradient sensors.

Canonical timeline:

UTC

Dubai local time may be derived as UTC+4 only for time-of-day features and reporting.

## Target Site

Dubai Motor City

## Source Sites

- Serena
- Dubai Silicon Oasis
- The Greens

## Excluded Site

Tilal Al Ghaf remains outside the pilot because of prolonged missingness, reporting interruption, low coverage, and suspicious extreme values.

## Required Fields

The modelling table should eventually contain:

- `location_id`
- PM2.5 sensor ID
- `timestamp_utc`
- `timestamp_dubai`
- `pm25`
- `relative_humidity`
- `temperature`
- `qc_zero_flatline`
- `qc_duplicate`
- `qc_missing`
- `qc_other`

Humidity and temperature are co-recorded device-context readings, not claimed to be exact ambient meteorological measurements.

## Pre-Modelling Sensor Identity and Provenance Gate

Before feature generation or modelling, verify and record:

- OpenAQ location ID;
- PM2.5 sensor ID;
- humidity sensor ID;
- temperature sensor ID;
- coordinates;
- provider;
- owner;
- reported units;
- data licence;
- retrieval date;
- first and last timestamps;
- sensor-ID continuity during the study period;
- duplicate or aliased feeds;
- a checksum or hash for the retained raw-data export or manifest.

Modelling must stop if the four retained streams cannot be confirmed as stable and distinct.

A sensor-ID change must be documented and evaluated before combining records across the change.

No two feeds may be treated as independent sites if they are discovered to be aliases or copies of one device.

## Forecast-Origin Split

All dates below refer to forecast issue times, not target timestamps.

### Training Forecast Origins

2025-10-02 00:00 UTC through 2026-04-30 17:00 UTC

### Validation Forecast Origins

2026-05-01 00:00 UTC through 2026-06-15 17:00 UTC

### Test Forecast Origins

2026-06-16 00:00 UTC through 2026-07-27 16:00 UTC

The dates preserve six-hour boundary buffers so that the same split can later support one-, three-, and six-hour horizons.

For the minimum pilot, only the one-hour horizon is evaluated.

No source-site fitting or tuning rows from the test period may enter model development.

## Duplicate Timestamps

- If duplicate records for one site-hour are identical, retain one and record the duplication.
- If duplicate records conflict, mark that site-hour missing.
- Do not choose one conflicting value opportunistically.

## PM2.5 Rules

- Negative PM2.5 readings are missing.
- Runs of three or more consecutive exact-zero PM2.5 readings are flagged as suspicious flatlines and treated as missing in the primary pilot.
- Isolated zero readings are retained and flagged.
- Nonzero extreme readings remain in the primary analysis.
- Do not apply IQR deletion, percentile trimming, or test-set outlier removal.

## Relative Humidity

- Values outside 0–100 percent are missing.
- Values are treated as device-context measurements.

## Temperature

- Do not impose arbitrary narrow temperature limits.
- Flag only values shown to be physically impossible or inconsistent with documented units.
- Values are treated as device-context measurements.

## Missing Data

- No interpolation in the primary pilot.
- No forward filling.
- No backward filling.
- No model-based imputation.
- A row is invalid if any required feature or target is missing or QC-invalid.
- Lag and rolling windows must contain consecutive valid hourly observations.
- Feature windows must not cross outages or suspicious flatlines.

## Flatline Sensitivity

Retaining suspicious zero flatlines is a later mandatory sensitivity analysis, not part of the first minimum-pilot run.

## Forecast Target

One-hour-ahead PM2.5:

target at forecast origin t = PM2.5 at t + 1 hour

Fit a direct one-hour model.

Do not recursively feed model predictions into later predictions.

## Feature Set F1 — PM2.5 History

- PM2.5 at t
- PM2.5 at t−1
- PM2.5 at t−2
- PM2.5 at t−3
- PM2.5 at t−6
- PM2.5 at t−12
- PM2.5 at t−24
- rolling PM2.5 mean ending at t over 3 hours
- rolling PM2.5 mean ending at t over 6 hours
- rolling PM2.5 mean ending at t over 24 hours
- rolling PM2.5 standard deviation ending at t over 6 hours
- rolling PM2.5 standard deviation ending at t over 24 hours
- PM2.5 change from t−3 to t

## Feature Set F2 — PM2.5 History and Time Context

Include every F1 feature plus:

### Local-Time Context

- sine of Dubai-local hour of day
- cosine of Dubai-local hour of day

## Feature Set F3 — Full Sensor Context

Include every F2 feature plus:

### Relative Humidity

- relative humidity at t
- relative humidity at t−1
- relative humidity at t−3
- relative humidity at t−6

### Temperature

- temperature at t
- temperature at t−1
- temperature at t−3
- temperature at t−6

F2 versus F1 measures the added value of time-of-day context.

F3 versus F2 measures the added predictive value of co-recorded humidity and temperature.

These comparisons do not establish causal environmental effects.

Do not include:

- future PM2.5;
- future temperature;
- future humidity;
- other sites' current readings as target predictors;
- station identity;
- target-site identifiers;
- arbitrary features selected after viewing target results.

## Primary Baseline — Persistence

For a forecast issued at t:

predicted PM2.5 at t+1 = PM2.5 at t

## Secondary Baseline — Same Hour Previous Day

For the one-hour target at t+1:

predicted PM2.5 at t+1 = observed PM2.5 at t−23

The t−23 observation corresponds to the same target hour on the previous day.

No rolling-mean baseline is required in the minimum pilot.

## Ridge Regression

Candidate alpha values:

- 0.1
- 1
- 10
- 100

Standardization must be fitted using source training rows only.

Apply the fitted scaler unchanged to validation and target-test rows.

After selecting alpha, refit a new scaler and Ridge model using eligible source training plus validation rows.

Never fit or update the scaler using target-site rows in the target-excluded regime.

## Histogram Gradient Boosting

Use this fixed grid:

- maximum iterations: 200
- learning rate: 0.05 or 0.10
- maximum leaf nodes: 7 or 15
- minimum samples per leaf: 20 or 50
- L2 regularization: 0 or 1
- early stopping: disabled

Do not add Random Forest, XGBoost, LSTM, GRU, Transformer, graph models, or automated model search to the minimum pilot.

## Regime A — Target-Excluded Transfer

- Fit and tune using Serena, Dubai Silicon Oasis, and The Greens only.
- Dubai Motor City contributes no rows to model development.
- Dubai Motor City recent readings may be used only as real-time forecast inputs during target-site testing.
- Model parameters remain frozen during target testing.

This is the primary regime.

## Regime B — Seen-Site Pooled Comparator

- Use the same selected feature definition and hyperparameters.
- Fit using pre-test rows from all four sites, including Dubai Motor City.
- Do not use station identity.
- Evaluate on exactly the same Dubai Motor City target-test timestamps.

This estimates the benefit of allowing the target site into model development.

## Transfer Penalty

Transfer penalty = target-excluded MAE − seen-site pooled MAE

A positive value means excluding the target site worsened forecast accuracy.

Local-only models and target-site recalibration are outside the minimum pilot.

## Source-Site Row Eligibility

- Training and validation rows must be constructed independently for Serena, Dubai Silicon Oasis, and The Greens.
- A source-site row must not be excluded merely because Dubai Motor City is missing at the same timestamp.
- Target-site availability must not determine the source training or validation table.
- Source rows remain subject to their own feature, target, continuity, missingness, and QC requirements.
- Equal total weighting across source sites remains required.
- The strict common evaluation mask applies to competing methods on the Dubai Motor City test set, not to source-row construction.

## Source-Site Weighting

Each source site should receive equal total training weight.

A site with slightly more valid rows must not dominate the objective simply because it has higher coverage.

## Hyperparameter Selection

For each feature set and model:

1. Fit candidate configurations on the three source sites' training origins.
2. Evaluate on the three source sites' validation origins.
3. Calculate MAE separately for every source site.
4. Select the configuration with the lowest unweighted mean source-site MAE.
5. Resolve ties in favour of the simpler or more regularized configuration.
6. Refit using source training plus validation origins.
7. Evaluate once on the untouched Dubai Motor City test period.

Dubai Motor City results may not influence:

- feature selection;
- model selection;
- scaling;
- hyperparameters;
- reported primary method.

## Common Target Evaluation Rows

Every method in the pilot must be scored on identical Dubai Motor City timestamps.

Construct one strict target evaluation mask requiring:

- a valid one-hour target;
- valid persistence input;
- valid same-hour-previous-day input;
- all F1 features;
- all F3 humidity and temperature features;
- no required feature window crossing a missing or flagged interval.

Use the same target timestamps for:

- both baselines;
- Ridge F1;
- Ridge F2;
- Ridge F3;
- histogram gradient boosting F1;
- histogram gradient boosting F2;
- histogram gradient boosting F3;
- target-excluded models;
- seen-site pooled comparators.

No method may improve its score by dropping difficult rows.

## Primary Metric

Mean Absolute Error, MAE.

## Primary Skill Measure

Persistence-relative MAE skill:

Skill = 1 − model MAE / persistence MAE

Interpretation:

- positive: model beats persistence;
- zero: tie;
- negative: persistence is better.

## Secondary Metrics

- RMSE
- mean bias, defined as mean prediction minus observed value
- valid forecast count
- transfer penalty

R² may be recorded as context but must not be the primary conclusion.

Do not use:

- MAPE;
- official AQI accuracy;
- health-warning sensitivity;
- regulatory exceedance measures.

## Supportive Pilot Signal

A supportive one-site pilot would show:

- target-excluded MAE skill of approximately 5 percent or greater over persistence;
- no major RMSE deterioration;
- no major mean-bias deterioration;
- and a conclusion that is not reversed merely by including or excluding humidity and temperature.

The 5 percent threshold is a project decision threshold, not a universal scientific law.

## Scientifically Useful Transfer Finding

A meaningful finding also exists when:

- the seen-site pooled model beats persistence;
- the target-excluded model is weaker;
- and the difference produces a clear transfer penalty.

## Useful Null Result

A valid null result occurs when neither Ridge nor histogram gradient boosting consistently beats persistence under the strict target-excluded protocol.

Do not hide a null result by adding more complex models.

## Methodological Alarm Conditions

Stop and audit the pipeline if:

- MAE is implausibly close to zero;
- test-row counts differ across methods;
- target-site data entered scaling or model development;
- source-site test-period rows entered model fitting;
- future observations entered any feature;
- seasonal persistence uses unavailable future information;
- performance changes drastically because methods were scored on different timestamps;
- model performance disappears after duplicate removal;
- shuffling targets does not destroy model performance.

## Leakage Checklist

### Temporal

- [ ] All source fitting labels end before the first target test forecast origin.
- [ ] No source-site test-period rows enter fitting.
- [ ] All features have timestamps at or before forecast origin t.
- [ ] Targets do not cross split boundaries.

### Target Site

- [ ] No Dubai Motor City rows enter target-excluded model fitting.
- [ ] No Dubai Motor City rows enter target-excluded scaling.
- [ ] No Dubai Motor City results influence hyperparameter selection.
- [ ] Target-local lags are used only as forecast-time inputs.

### Preprocessing

- [ ] QC rules are frozen before results.
- [ ] Scaling is fitted on source training only.
- [ ] No global normalization is calculated before the fold.
- [ ] No target-test percentile is used.

### Missing Data

- [ ] No interpolation.
- [ ] Lag windows do not cross gaps.
- [ ] One common evaluation mask is used.

### Hyperparameters

- [ ] Grids are declared before target results.
- [ ] Selection uses source validation macro-MAE.
- [ ] Target results are inspected only after final fitting.

## Expected Pilot Outputs

The pilot should eventually produce:

- data-integrity summary;
- exact source and target row counts;
- first and last forecast-origin timestamps;
- first and last target timestamps;
- selected hyperparameters;
- metrics CSV;
- predictions CSV;
- one chronological observations-versus-forecast figure;
- one concise pilot report;
- leakage-checklist result;
- go, re-audit, or reframe recommendation.

No result values belong in protocol v0.2.

## Out-of-Scope Items

The following are explicitly deferred until after the minimum pilot is validated:

- the other three held-out sites;
- three-hour and six-hour horizons;
- local-only models;
- target-site recalibration;
- elevated-reading subset analysis;
- block-bootstrap uncertainty;
- rolling-origin repetition;
- permutation importance;
- SHAP;
- Random Forest;
- external weather data;
- interpolation;
- probabilistic forecasts;
- public-warning or deployment claims;
- conference abstract writing.

## Versioning Rule

Protocol v0.2 must not be silently rewritten after results are observed.

For any substantive change:

1. Append a new entry to `decision_log.md`.
2. Explain why the change is needed.
3. Create a new protocol version, such as `minimum_pilot_v0.3.md`.
4. Preserve v0.2 unchanged.
5. State whether the change was made before or after viewing results.

Typographical corrections that do not affect methodology may be documented clearly without creating a new experiment version.
