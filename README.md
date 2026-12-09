# Cross-Site PM₂.₅ Forecasting Across Four Dubai Community Air-Quality Sensors

[![Tests](https://github.com/aldaqrouqtaysir/dubai-pm25-cross-site-forecasting/actions/workflows/tests.yml/badge.svg)](https://github.com/aldaqrouqtaysir/dubai-pm25-cross-site-forecasting/actions/workflows/tests.yml)

**Third place in the Best Poster Award** at [IFIP-IoT 2026](https://www.ifip-iotconference.org/cfpos.php), Al Ain, UAE.

Can a model trained on three community sensors improve forecasts at a fourth?
In this first-author study, six Ridge and histogram gradient-boosting
configurations reduced **six-hour mean absolute error by 12.1–18.5%**, averaged
across four held-out Dubai sites, versus carrying forward the latest reading.
The study uses chronological splits and direct 1-, 3- and 6-hour forecasts.

**Authors**

- **Taysir Al Daqrouq** — First author; Independent Researcher, Dubai, United Arab Emirates
- **Prof. Balamurugan Balusamy** — Supervisor and co-author; School of Engineering and IT, Manipal Academy of Higher Education, Dubai Campus, Dubai, United Arab Emirates

**Jump to:** [Results](#results) · [Evaluation design](#evaluation-design) ·
[Engineering](#engineering-and-reproducibility) · [Quickstart](#quickstart) ·
[Limitations](#limitations) · [Full results write-up](RESULTS.md) ·
[Geospatial companion notebook](https://github.com/aldaqrouqtaysir/dubai-geospatial-grid-demo)

## Results

Skill is the reduction in mean absolute error (MAE) relative to persistence,
which repeats the latest reading: `skill = 1 − model MAE / persistence MAE`.
It is computed at each held-out site, then averaged equally across the four
sites (macro skill).

| Horizon | Macro skill across the six configurations | Configurations improving at all four held-out sites |
| --- | ---: | ---: |
| 1 hour | 1.0%–4.0% | 3/6 |
| 3 hours | 4.0%–8.9% | 6/6 |
| 6 hours | 12.1%–18.5% | 6/6 |

![Macro MAE skill for each of the six configurations at 1, 3 and 6 hours](figures/macro_skill_by_horizon.png)

All 18 macro skills are positive, and the gain grows with the forecast
horizon. The results also have clear limits:

- One-hour gains are small and less consistent across sites.
- 41/72 site-level paired moving-block bootstrap 95% skill intervals lie wholly
  above zero. No macro-level interval was computed, so no macro-level
  significance claim is made.
- 15/72 site–horizon–configuration results crossed the prespecified threshold
  for worsening absolute mean bias. Lower MAE did not always mean lower bias.
- Adding humidity and temperature (F3) helped gradient boosting more
  consistently than Ridge.

The [results write-up](RESULTS.md) covers the fixed HGB-F3 reference,
transfer penalties, sensitivity checks and per-site results. The
[aggregate tables](results/full_core_experiment_v0.2/aggregate/README.md)
hold the machine-readable numbers behind every figure.

## Evaluation design

```mermaid
flowchart LR
    A["3 source sensors<br/>(training sites)"] --> B["Fit, scale and tune<br/>each configuration"]
    B --> C["Frozen model"]
    D["Held-out sensor:<br/>readings available by forecast time"] --> C
    C --> E["1, 3 and 6 h forecasts<br/>at the held-out sensor"]
    E --> F["Score against persistence<br/>on identical timestamps"]
```

Each of the four sensors takes one turn as the held-out site.

- **Spatial split (leave one site out).** Each target-excluded model uses the
  three source sites for fitting, scaling and hyperparameter tuning. The three
  feature sets are predefined and evaluated separately. Hyperparameters are
  chosen by unweighted mean site MAE on source-site validation data.
- **Temporal split.** Chronological forecast-origin dates (UTC): training 2 Oct 2025 – 30 Apr
  2026, validation 1 May – 15 Jun 2026, test 16 Jun – 27 Jul 2026. There is no
  random split.
- **Prediction-time inputs only.** Each configuration can use current and recent
  PM₂.₅ measurements from the target sensor. F3 can also use its co-recorded
  humidity and temperature up to forecast issue time. Feature construction uses
  no future readings, interpolation, forward or backward fill, or lag and
  rolling windows that cross data gaps.
- **Fair comparison.** Within each held-out site and horizon, every method is
  scored on the same timestamp mask.
- **Configurations.** Ridge regression and histogram gradient boosting (HGB),
  each with three feature sets. F1 is PM₂.₅ history. F2 adds Dubai-local
  time-of-day terms. F3 adds co-recorded relative-humidity and temperature
  history. Persistence and same-hour-previous-day are the baselines.
- **Breakdowns.** The aggregate results give per-site, per-horizon and
  per-configuration metrics (MAE, RMSE and bias),
  transfer penalties and sensitivity checks. The separate seen-site comparison
  fits on pre-test observations from all four sites.

**Data:** hourly PM₂.₅, relative humidity and temperature from four OpenAQ
community-sensor streams (Dubai Motor City, Serena, Dubai Silicon Oasis and The
Greens), retrieved for 1 Oct 2025 – 28 Jul 2026 UTC. That is 84,417 raw rows and
28,800 processed site-hours, with about 97–99% post-QC PM₂.₅ availability.

## Engineering and reproducibility

- **Written protocol.** The analysis follows
  [`protocols/full_core_experiment_v0.2.md`](protocols/full_core_experiment_v0.2.md).
  The experiment code checks its SHA-256 hash before running.
- **Integrity gates.** The pipeline checks the hashes of the processed data, the
  raw retrieval and the pilot artifacts. It refuses to run if an input has
  changed.
- **Tests and CI.** 122 network-free tests use synthetic fixtures or saved aggregate
  tables. GitHub Actions runs them on pushes and pull requests. They cover the data gate, feature construction, the
  experiment pipeline, its leakage checklist and the aggregate analysis.
  `tests/test_published_claims.py` checks the headline numbers in this README
  against the saved result tables.
- **Leakage checklist.** See
  [`leakage_checklist.md`](results/full_core_experiment_v0.2/aggregate/leakage_checklist.md).

## Quickstart

Requires Python 3.11 or newer.

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt

# Run the test suite (no network access, no raw data needed)
python -W error -m unittest discover -s tests -p "test_*.py"

# Redraw the README results chart from the saved aggregate table
python scripts/plot_macro_skill.py
```

Rerunning the full experiment needs the raw OpenAQ data, which this repository
does not redistribute. Retrieve it yourself through OpenAQ API v3, keep the API
key out of files and command lines, and follow
[REPRODUCIBILITY.md](REPRODUCIBILITY.md). An exact reproduction also requires
the retrieved data to match the frozen hashes.

## Repository layout

| Path | Contents |
| --- | --- |
| `src/` | OpenAQ data gate, feature construction, pilot, full experiment and aggregate analysis |
| `tests/` | Network-free tests for the pipeline and published claims |
| `scripts/` | Presentation scripts (the README chart) |
| `figures/` | Presentation figures derived from the aggregate tables |
| `protocols/` | The frozen study protocols |
| `results/full_core_experiment_v0.2/aggregate/` | Saved aggregate tables, integrity summaries and original figures |
| `docs/` | Runbooks and the [public-release checklist](docs/public_release_checklist.md) |
| `data/` | Data-access guidance and manifest templates (no measurements) |

## Limitations

This study covers four community sensors over less than a year. It does not
establish regulatory-grade or official air-quality measurement, AQI
compliance, health-warning reliability, sensor calibration, pollution-source
attribution, causal effects of humidity or temperature, citywide validity,
deployment readiness or state-of-the-art performance. See
[claim_boundaries.md](claim_boundaries.md).

## Data, licensing and citation

- Measurements were accessed through [OpenAQ API v3](https://docs.openaq.org/api)
  and are not redistributed here. Users must follow the
  [OpenAQ terms](https://docs.openaq.org/about/terms) and each provider's
  licence. See [ATTRIBUTION.md](ATTRIBUTION.md).
- Code in `src/`, `tests/` and `scripts/` is under the [MIT License](LICENSE).
  Documentation and project-generated figures are under
  [CC BY 4.0](LICENSE-DOCUMENTATION). See [LICENSING.md](LICENSING.md).
- To cite this repository, use [CITATION.cff](CITATION.cff).

Project status and conference history are in [STATUS.md](STATUS.md).
