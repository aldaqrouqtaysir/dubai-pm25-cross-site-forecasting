# OpenAQ Sensor Identity and Context-Data Gate Runbook

## Purpose

This gate retrieves and checks hourly PM2.5, relative-humidity, and temperature
readings for the four retained community-operated low-cost sensor locations. It
establishes sensor identity, provenance, hourly timestamp semantics, coverage,
QC flags, stream distinctness, and reproducible file hashes before modelling.

It does not train models, build forecasting features, produce predictions, or
establish regulatory or official air-quality measurements.

## Prerequisites

- Python 3.11 or newer;
- a local checkout of this repository;
- an OpenAQ account and API key;
- packages installed from `requirements.txt`;
- sufficient local space for ignored raw API responses and hourly tables.

From the repository root:

```powershell
python -m pip install -r requirements.txt
```

## Secure API-Key Entry

Preferred interactive entry leaves the key out of command history:

```powershell
python src/openaq_data_gate.py
```

If `OPENAQ_API_KEY` is absent, the program requests the key through a hidden
`getpass` prompt. The key is sent only in the `X-API-Key` header. It is never a
command-line argument, printed, saved, or included in generated manifests.

Alternatively, set `OPENAQ_API_KEY` using a secure session-level mechanism
provided by the operating environment. Do not place it in `.env`, source files,
notebooks, shell scripts, or documentation.

## Local Execution

Run from the repository root:

```powershell
python src/openaq_data_gate.py
```

The fixed retrieval window is `2025-10-01T00:00:00Z` through
`2026-07-28T00:00:00Z`. The program discovers sensor IDs from location metadata
and stops rather than silently choosing ambiguous candidates.

Hourly retrieval is divided into deterministic UTC calendar-month chunks. Each
chunk is paginated independently, and its start and end appear in every raw page
filename. The chunks cover the fixed interval without gaps or planned overlap.
If OpenAQ repeats an identical boundary row, the existing duplicate rules
retain one processed value; a conflicting repeat becomes missing.

## Google Colab

1. Open a private Colab notebook and upload a local copy of this repository or,
   after release, clone its public URL without exposing credentials.
2. Install `requirements.txt`.
3. Mount persistent storage only if its access controls are appropriate.
4. Run the script and enter the API key only through the hidden prompt.
5. Download or securely retain ignored raw/processed files before the runtime
   ends.
6. Never place the key in a code cell, notebook output, or shared drive file.

Example invocation:

```python
%run src/openaq_data_gate.py
```

## Generated Local Data Paths

Ignored by Git:

- `data/raw/runs/<run_id>/api/`: full hourly pages and direct metadata responses;
- `data/raw/runs/<run_id>/openaq_sensor_context_hourly_long.csv`;
- `data/processed/runs/<run_id>/sensor_context_hourly_analysis_ready.csv`.

Every UTC run ID has the form `YYYYMMDDTHHMMSSZ`, with a numeric suffix if
another run began in the same second. Existing run directories are never
overwritten, so API pages and combined tables from separate runs cannot be
mixed.

The processed table contains a complete UTC hourly grid. Missing or QC-invalid
values remain missing; no interpolation, forward fill, backward fill, or
model-based imputation occurs.

## Generated Review Summary Paths

- `data/feasibility/sensor_context_coverage_summary.csv`;
- `data/feasibility/feature_set_availability_summary.csv`;
- `data/feasibility/sensor_identity_and_provenance.csv`;
- `data/feasibility/duplicate_and_flatline_summary.csv`;
- `data/feasibility/distinct_stream_checks.csv`;
- `data/feasibility/timestamp_semantics_check.md`;
- `data/manifests/sensor_identity_manifest.csv`;
- `data/manifests/discovered_sensor_inventory.csv`;
- `data/manifests/data_retrieval_manifest.json`;
- `figures/sensor_context_coverage.png`.

Review these files before using them. They must contain only metadata,
aggregated QC summaries, and hashes—not full hourly observations or credentials.
The gate stages them beneath the ignored run directory and atomically replaces
the latest review summaries only after retrieval and all core identity,
licence, continuity, timestamp, unit, and distinct-stream checks succeed.

Most generated review summaries are ignored in this public candidate. The
included `data/manifests/data_retrieval_manifest.json` is the frozen metadata
record and will be modified by a new gate run, so use a disposable clone or
working copy and do not commit the replacement without a separate provenance
and licensing review.

## Expected Runtime

Runtime depends on hourly pagination, rate limits, network latency, and data
volume. Expect several minutes rather than an instant response. The hourly
client uses 1,000 rows per page, request timeouts, bounded retries, and bounded
429 backoff; it never polls indefinitely. Location sensor discovery is one
direct request without undocumented `limit` or `page` parameters.

HTTP 500, 502, 503, and 504 indicate transient upstream or gateway failures.
The client makes no more than four total attempts using exponential backoff,
small random jitter, and a reasonable `Retry-After` value when supplied. HTTP
401, 403, 404, and 422 are not retried automatically. HTTP 429 retains its
rate-limit-specific bounded handling.

After retry exhaustion, stop and inspect the sanitized error. It identifies the
endpoint, status, attempt count, stage, and—when applicable—location, parameter,
sensor ID, chunk boundaries, and page. It never includes the API key, headers,
or a credential-bearing request object. A controlled rerun should happen only
after retry exhaustion and review; repeated manual reruns can worsen an upstream
incident or rate-limit condition.

## Gate Interpretation

- **Identity/provenance:** confirm location, owner, provider, every licence and
  effective period, coordinates, instruments, units, all candidates, selected
  sensor IDs, selected metadata coverage, and textual continuity statuses.
- **Timestamp semantics:** every accepted period must have an explicit UTC start
  and end separated by exactly one hour; `timestamp_utc` is the exclusive end.
- **Coverage/QC:** compare raw observed coverage with valid-after-QC coverage,
  then inspect missingness, duplicate records, conflicts, negative values, zero
  runs, distributions, units, and API flags for every parameter/site.
- **OpenAQ lifetime coverage metadata:** preserve it for provenance only. Values
  such as `percentCoverage` or `percentComplete` are not study-period coverage;
  values outside 0–100 are explicitly labelled non-interpretable metadata and
  are never plotted as valid percentages.
- **Feature availability:** compare PM2.5 availability, PM2.5-plus-time-context
  availability, and full PM2.5/humidity/temperature availability by site.
- **Duplicate resolution:** the raw export retains every record. Identical
  duplicates resolve to one value; conflicting duplicates become missing.
  `qc_other` records deterministic reason codes such as
  `conflicting_duplicate`, `negative_pm25`, `invalid_relative_humidity`, and
  `nonfinite_temperature`.
- **Flatlines:** PM2.5 runs of three or more exact zeros are flagged and missing
  in the processed primary table; nonzero extremes are retained.
- **Sensor context:** relative humidity outside 0–100 is invalid; temperature is
  not restricted to an arbitrary narrow range.
- **Distinct streams:** high correlation alone is not duplication. Review
  identical IDs, coordinates, near-exact equality, and metadata alias signals.
- **Hashes:** confirm the run-aware manifest matches raw and processed combined
  exports and its aggregate digest covers every retained raw API response.

## Explicit Stop Conditions

Stop before modelling if:

- a required parameter has zero or multiple plausible sensor candidates;
- selected sensor metadata does not cover the requested period or continuity
  remains unverifiable;
- no licence overlaps the study period or conflicting licences overlap it;
- a required monthly chunk remains unavailable after all four attempts;
- a retained stream cannot be confirmed as stable and distinct;
- sensor IDs change without documented evaluation;
- feeds appear aliased or copied;
- hourly periods are missing, reversed, or not exactly one hour;
- duplicate records contain inconsistent sensor identity or parameter metadata;
- hourly parameter ID, name, or units disagree with selected sensor metadata;
- units are absent or inconsistent;
- location/provider/owner/licence provenance is materially incomplete;
- duplicate conflicts or QC anomalies remain unexplained;
- the timestamp convention conflicts with earlier work or the frozen protocol.

## Removing the API Key Afterward

PowerShell:

```powershell
Remove-Item Env:OPENAQ_API_KEY -ErrorAction SilentlyContinue
```

Python/Colab:

```python
import os
os.environ.pop("OPENAQ_API_KEY", None)
```

If a key was ever exposed, rotate it in the OpenAQ account rather than relying
only on environment removal.

## Public-Candidate Commit Boundaries

May be considered for a separate future release only after manual review:

- source code and synthetic tests;
- runbook and schemas;
- small feasibility summaries;
- the metadata/hash retrieval manifest;
- the aggregate coverage figure.

Must not be committed:

- anything beneath `data/raw/` except `.gitkeep`;
- anything beneath `data/processed/` except `.gitkeep`;
- API keys, request headers, credentials, or secret-bearing logs;
- full hourly observations.

## Troubleshooting

### HTTP 401

The key may be missing, invalid, expired, or revoked. Remove it from the
environment, obtain or rotate it through the OpenAQ account, and retry using the
hidden prompt. Do not print the key while diagnosing.

### HTTP 500, 502, 503, or 504

These are server-side or gateway failures, not evidence that the local data are
invalid. Let the built-in four-attempt sequence finish. If it still stops,
record the sanitized endpoint, sensor, parameter, chunk, page, status, and
attempt count. Perform at most one controlled rerun after reviewing service
status and ensuring the failure was transient. Partial API responses remain
isolated beneath the failed ignored run directory; they are not mixed into the
next run and do not publish tracked summaries.

### HTTP 429

The account has reached a rate limit. The client applies bounded backoff using
rate-limit headers where available. If retries are exhausted, stop and wait for
the documented reset period; do not loop repeatedly or increase concurrency.

## Final Checklist

- [ ] Clean pre-run working tree confirmed.
- [ ] API key entered without appearing in code, command history, or output.
- [ ] Exactly one PM2.5, humidity, and temperature sensor validated per site.
- [ ] All candidates, selected metadata coverage, and continuity statuses reviewed.
- [ ] Every licence and effective period reviewed; exactly one effective licence supported.
- [ ] Explicit one-hour UTC periods and exclusive-end timestamp convention verified.
- [ ] Every monthly UTC chunk and page completed after no more than four attempts.
- [ ] Any server failure was located using sanitized context, without exposing credentials.
- [ ] Raw and valid-after-QC coverage plus feature-set availability reviewed.
- [ ] OpenAQ lifetime coverage metadata was not interpreted as study-period coverage.
- [ ] Duplicate counts, flatlines, missingness, reason codes, distributions, and flags reviewed.
- [ ] Four PM2.5 streams confirmed stable and distinct.
- [ ] Run ID, runtime versions, combined-file hashes, and raw-response digest verified.
- [ ] Ignored full observations remain unstaged.
- [ ] Only small, non-sensitive summaries considered for commit.
- [ ] Any protocol timestamp conflict recorded before modelling.
- [ ] `OPENAQ_API_KEY` removed from the environment.
