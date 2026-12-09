# Dubai PM₂.₅ Cross-Site Forecasting

Can a model trained on three community sensors improve forecasts at a fourth? In this first-author study, six Ridge and histogram gradient-boosting configurations reduced **six-hour mean absolute error by 12.1–18.5%**, averaged across four held-out Dubai sites, compared with carrying forward the latest reading. Each target site was excluded from model fitting and selection. Its observations up to forecast time were available as inputs.

[**Results and interpretation**](RESULTS.md) · [Aggregate figures and tables](results/full_core_experiment_v0.2/aggregate/README.md) · [Reproduction guide](REPRODUCIBILITY.md) · [Geospatial companion notebook](https://github.com/aldaqrouqtaysir/dubai-geospatial-grid-demo)

[![Tests](https://github.com/aldaqrouqtaysir/dubai-pm25-cross-site-forecasting/actions/workflows/tests.yml/badge.svg)](https://github.com/aldaqrouqtaysir/dubai-pm25-cross-site-forecasting/actions/workflows/tests.yml)

Accepted for poster presentation at [IFIP-IoT 2026](https://www.ifip-iotconference.org/cfpos.php) in Al Ain, UAE.

## Authors

- **Taysir Al Daqrouq** — First author; Independent Researcher, Dubai, United Arab Emirates
- **Prof. Balamurugan Balusamy** — Supervisor and co-author; Dean of School of Engineering and IT, Manipal Academy of Higher Education, Dubai Campus, Dubai, United Arab Emirates

This public repository contains research code, protocols, and reviewed
aggregate evidence. Conference submission files, raw measurements, processed
observations, and row-level predictions are maintained separately.

## Research question

Can lightweight models developed without the current target site improve
direct one-, three-, and six-hour forecasts of readings reported by four
community-operated low-cost PM2.5 sensors in Dubai, relative to persistence?

## Data scope

- Retrieval interval: 2025-10-01 through 2026-07-28 UTC.
- 84,417 raw long-format rows and 28,800 processed site-hours.
- Four streams: Dubai Motor City, Serena, Dubai Silicon Oasis, and The Greens.
- Approximately 97–99% post-QC PM₂.₅ availability across the four streams.
- No interpolation, forward fill, backward fill, or model-based imputation.

## Evaluation design

The frozen experiment used four-site leave-one-site-out evaluation with
chronological training, validation, and test periods. For each held-out site,
learned-model fitting, scaling, feature selection, and hyperparameter selection
used only the other three sites. Source-site validation selected
hyperparameters using macro-site mean absolute error (MAE).

Issue-time PM2.5 history from the target sensor was allowed because it would be
available when a forecast is issued. Future target readings and future
temperature or humidity values were not used. Methods within each held-out
site and horizon were evaluated on the same strict timestamp mask.

The learned configurations were:

- Ridge regression with F1, F2, and F3;
- histogram gradient boosting (HGB) with F1, F2, and F3.

F1 contains PM2.5 history. F2 adds Dubai-local sine and cosine time-of-day
context. F3 adds co-recorded relative-humidity and temperature history. The
models produced direct 1-, 3-, and 6-hour forecasts. Persistence and the same
target hour on the previous day were the two baselines.

## Principal results

The principal result covers all six target-excluded learned configurations:

- **1 hour:** all six had positive macro-average persistence-relative MAE
  skill, ranging from **1.0% to 4.0%**; **3/6** were positive at all four sites.
- **3 hours:** all six had positive macro-average skill, ranging from
  **4.0% to 8.9%**; **6/6** were positive at all four sites.
- **6 hours:** all six had positive macro-average skill, ranging from
  **12.1% to 18.5%**; **6/6** were positive at all four sites.

The [results summary](RESULTS.md) also reports the fixed HGB-F3 comparison,
site variation, uncertainty, sensitivity checks, transfer penalties, and bias
limitations. The included tables and figures preserve the frozen submitted
results; no experiments were rerun for this documentation update.

![Persistence-relative MAE skill by held-out site, forecast horizon, and model configuration](results/full_core_experiment_v0.2/aggregate/site_horizon_skill_plot.png)

## Reproducibility

1. Create a Python 3.11+ environment and install `requirements.txt`.
2. Run the synthetic, non-network tests:

   ```powershell
   $env:PYTHONDONTWRITEBYTECODE = "1"
   python -W error -m unittest discover -s tests -p "test_*.py" -v
   Remove-Item Env:PYTHONDONTWRITEBYTECODE
   ```

3. Read [REPRODUCIBILITY.md](REPRODUCIBILITY.md) and the public runbooks before
   retrieving or processing data.
4. Obtain data independently through OpenAQ API v3. Do not place an API key in
   a file or visible command-line argument.

Exact reproduction requires the omitted local data and integrity artifacts to
match the frozen hashes. API availability, source corrections, and source
terms may affect future retrievals. No live retrieval or experiment rerun was
performed while preparing this public repository.

## Repository structure

- `src/`: data-gate, feature, forecasting, and aggregate-analysis code;
- `tests/`: synthetic non-network tests;
- `protocols/`: byte-identical current v0.2 scientific protocols;
- `docs/`: public technical runbooks;
- `data/`: data-access guidance and safe manifest documentation;
- `results/full_core_experiment_v0.2/aggregate/`: reviewed aggregate tables,
  integrity summaries, and figures only.

## Data access and attribution

The study used hourly PM2.5, relative-humidity, and temperature readings
accessed through [OpenAQ API v3](https://docs.openaq.org/api). This repository
does not redistribute those measurements. Independent users must comply with
the [OpenAQ terms of use](https://docs.openaq.org/about/terms), attribute
OpenAQ, inspect the licence metadata returned by the API, and follow the terms
and attribution requirements of each underlying data provider.

See [ATTRIBUTION.md](ATTRIBUTION.md) for the frozen provider, licence, and
licence-specific attribution record.

The data represent four community-sensor streams during the observed period.
They are not claimed to be official Dubai air-quality or regulatory-monitoring
data.

## Licensing and citation

- Original code under `src/` and `tests/` is available under the
  [MIT License](LICENSE).
- Original repository documentation and project-generated figures are
  available under [CC BY 4.0](LICENSE-DOCUMENTATION), unless a file explicitly
  states otherwise.
- Third-party data and metadata remain governed by applicable OpenAQ and
  upstream-provider terms; this repository does not redistribute measurement
  rows.

See [LICENSING.md](LICENSING.md) for the complete scope boundaries,
[ATTRIBUTION.md](ATTRIBUTION.md) for data-source attribution, and
[CITATION.cff](CITATION.cff) for repository citation metadata.

## Limitations and claim boundaries

The results do not establish regulatory-grade measurement, official AQI,
clinical warning reliability, formal calibration, pollution-source
attribution, causal humidity or temperature effects, complete neighbourhood
exposure, citywide validity, deployment readiness, or state-of-the-art
performance. The evaluation is limited to four devices and the observed
period. See [claim_boundaries.md](claim_boundaries.md).

## Testing and project status

The curated public suite contains 117 synthetic non-network tests. They do not
call OpenAQ or execute the frozen full-core entry point. Release-safety
validation additionally checks Markdown links, secrets, personal information,
status wording, and file size.

Current project status is recorded in [STATUS.md](STATUS.md). The work has
been accepted for poster presentation at IFIP-IoT 2026. The separate DECE 2026
abstract and poster submission remains pending. The scientific results remain frozen.
