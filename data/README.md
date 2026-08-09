# Data Access and Provenance

No raw measurement, processed observation, API-response, or prediction data is
included in this repository candidate.

## Independent retrieval

The project used OpenAQ API v3 for hourly PM2.5, relative-humidity, and
temperature readings. The retained location IDs were:

| Location | OpenAQ location ID |
| --- | ---: |
| Dubai Motor City | 3099020 |
| Serena | 3092518 |
| Dubai Silicon Oasis | 5531836 |
| The Greens | 5774561 |

The fixed UTC query window was `2025-10-01T00:00:00Z` through
`2026-07-28T00:00:00Z`, using an inclusive start and exclusive end. The start
includes history needed for later 24-hour lag requirements.

Run the [data-gate procedure](../docs/data_gate_runbook.md) to discover sensor
IDs from live location metadata and retrieve data independently. Do not
hardcode an API key or save it in this repository.

## Timestamp convention

The gate preserves both `period.datetimeFrom.utc` and
`period.datetimeTo.utc`, verifies a one-hour interval, and defines
`timestamp_utc` as the exclusive interval end. It does not infer a missing end
time or interpolate missing measurements.

## Included metadata documentation

- [`manifests/data_retrieval_manifest_schema.md`](manifests/data_retrieval_manifest_schema.md)
  documents the hash/provenance record.
- [`manifests/data_retrieval_manifest.json`](manifests/data_retrieval_manifest.json)
  records filenames, shapes, hashes, source IDs, runtime, and retrieval timing,
  but contains no observations, coordinates, owner details, or credentials.
- [`manifests/sensor_identity_manifest_template.csv`](manifests/sensor_identity_manifest_template.csv)
  documents the expected identity/provenance fields without populated site
  metadata.

The populated sensor-identity and discovered-sensor inventories remain in the
private authoritative record because they contain coordinates and detailed
owner/provider metadata.

## Terms and attribution

OpenAQ requires users of its service to follow its
[terms of use](https://docs.openaq.org/about/terms) and attribute OpenAQ. Users
must also inspect and follow the current terms and attribution requirements of
the underlying providers, available through OpenAQ licence metadata. The
[OpenAQ licence resource](https://docs.openaq.org/resources/licenses) documents
the relevant fields.

No code or documentation licence chosen for this repository will automatically
license third-party measurements. Review current terms before any data
redistribution.
