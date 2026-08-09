# Data Retrieval Manifest Schema

The live data gate creates `data_retrieval_manifest.json`. It contains metadata
and hashes, not observations or credentials.

## Top-Level Fields

- `schema_version`: manifest schema version.
- `run_id`: UTC run identifier in `YYYYMMDDTHHMMSSZ` form, with an optional
  numeric suffix when another run began in the same second.
- `retrieval_period`: fixed inclusive-start/exclusive-end UTC query boundaries.
- `retrieval_timestamp_utc`: time the live gate began.
- `api_base_url`: OpenAQ API v3 base URL.
- `location_ids`: fixed retained location names and IDs.
- `selected_sensor_ids`: selected PM2.5, humidity, and temperature sensor IDs by
  location.
- `runtime`: Python, pandas, and matplotlib versions.
- `raw_api_responses`: count and deterministic aggregate SHA-256 digest of all
  retained raw API response files for the run.
- `files`: raw and processed local-file records.
- `credential_fields_included`: must remain `false`.

## File Record

Each file record contains:

- `filename`: repository-relative local path;
- `byte_size`: exact file size;
- `row_count`: number of tabular rows;
- `column_names`: ordered column names;
- `sha256`: lowercase SHA-256 digest.

The manifest also hashes the generated sensor-identity manifest and complete
discovered-sensor inventory. Each identity/inventory manifest includes the run
ID. Raw and processed observation files remain ignored by Git. The retrieval
manifest must never contain the API key, request headers, or full observations.

Hourly API response filenames encode deterministic UTC calendar-month chunk
start and end boundaries plus page number. Their aggregate digest therefore
covers every successfully retained location, sensor, parameter, chunk, and
page response in the completed run.

## Licence Representation

`sensor_identity_manifest.csv` stores all location licence records as stable
JSON in `licences_json`. Every object preserves its ID, name, attribution name,
attribution URL, `dateFrom`, and `dateTo`. The manifest also records overlapping
licence IDs, overlap count, and one of these review statuses:

- `single_effective_licence`;
- `no_licence_manual_review`;
- `no_overlapping_licence_manual_review`;
- `multiple_conflicting_overlapping_licences_manual_review`.

## Sensor Continuity Representation

For each required parameter, the identity manifest records candidate count,
selected sensor ID, selected first/last timestamps, whether metadata covers the
requested period, and a textual continuity status. Uncertainty is never encoded
as a hardcoded “no sensor change” Boolean.

## API Coverage Metadata

Selected-sensor coverage metadata is stored as stable JSON with:

- `raw`: the unmodified OpenAQ metadata object;
- `interpretation`: a conservative label.

`percentCoverage` and `percentComplete` are treated as lifetime provenance
metadata rather than study-period coverage. A percentage outside 0–100 is
labelled `non_interpretable_metadata_percentage_outside_0_100`. Study-period raw
and post-QC coverage are calculated separately from retrieved hourly timestamps.
