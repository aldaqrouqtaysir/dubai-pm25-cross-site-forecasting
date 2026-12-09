# Reproducibility

## Scope

This clean-history public repository provides public-facing protocols, implementation,
network-free tests, data-structure documentation, and reviewed aggregate evidence.
It intentionally omits raw API responses, processed observations, row-level
predictions, private logs, submission artifacts, and the private Git history.

The frozen submitted results belong to the private authoritative record. This
public repository was curated from source snapshot
`591905fdf8928fbe7ca3584cc951448468dd7172`; that private commit object is not
part of this repository's fresh history.

## Frozen scientific identities

| Item | SHA-256 |
| --- | --- |
| Minimum-pilot protocol v0.2 | `05fc06c6f94ef5ba3eda05047e145f4756931e41c8c717f8ffd16526efa3d594` |
| Full-core protocol v0.2 | `ad783546f850ae200cba7ca2baa5527268f7a2c60645e13e69ee9e9a3801a1d3` |
| Processed hourly table, not included | `e9169b815f9843c58b2abd170979560e620842c99628fdfa466f0cd119715b3c` |
| Raw long-format table, not included | `ea3d1be0bb095077ccba7ceb27759d074575ce871520cc6dc2b7615b0cff722c` |

Each public protocol file is byte-identical to its corresponding frozen file in
the private authoritative repository; the recorded hashes verify that identity.
Historical administrative references inside them are explained in
[protocols/README.md](protocols/README.md); the referenced private records are
deliberately absent.

## Environment and non-network tests

The successful 117-test public-repository run used this exact environment:

| Component | Validated version |
| --- | --- |
| Python | 3.13.14 |
| NumPy | 2.5.1 |
| pandas | 3.0.5 |
| scikit-learn | 1.9.0 |
| Matplotlib | 3.11.1 |

This exact environment was validated. Other compatible versions may be usable,
but this public-repository test record does not validate them.

The December 2026 documentation update added `tests/test_published_claims.py`
(5 tests that check the README's headline numbers against the saved aggregate
tables), bringing the suite to 122 tests. On 2026-12-09 all 122 passed with
warnings treated as errors under Python 3.12.16, NumPy 2.5.5, pandas 3.1.2,
scikit-learn 1.9.1 and Matplotlib 3.11.2. GitHub Actions runs the suite on
Python 3.13.

To create an environment and run the suite:

```powershell
python -m venv .venv
& ".\.venv\Scripts\python.exe" -m pip install -r requirements.txt
$env:PYTHONDONTWRITEBYTECODE = "1"
& ".\.venv\Scripts\python.exe" -W error -m unittest discover -s tests -p "test_*.py" -v
Remove-Item Env:PYTHONDONTWRITEBYTECODE
```

All included tests use synthetic fixtures or the saved aggregate tables. They
do not call the OpenAQ API, download data, or run the frozen experiment entry
points.

## Independent data access

The data gate uses OpenAQ API v3 and the `X-API-Key` header. Register through
OpenAQ, keep the key out of files and visible arguments, and run:

```powershell
python src/openaq_data_gate.py
```

If `OPENAQ_API_KEY` is absent, the program requests it through a hidden
`getpass` prompt. The fixed UTC retrieval window is
`2025-10-01T00:00:00Z` through `2026-07-28T00:00:00Z`. See the
[data-gate runbook](docs/data_gate_runbook.md) and [data notes](data/README.md).

OpenAQ documents API-key use, API v3 endpoints, rate limits, and licence
metadata. Users must review the [API documentation](https://docs.openaq.org/api),
[terms of use](https://docs.openaq.org/about/terms), and the licence information
returned for each source. Both OpenAQ and underlying providers must be
attributed as required.

## Steps requiring omitted local artifacts

- The data gate writes raw responses under `data/raw/` and processed hourly
  tables under `data/processed/`; both are ignored.
- The minimum-pilot runner requires the frozen processed table and retrieval
  manifest to match the recorded identities and hashes.
- The full-core runner additionally verifies the raw-long table and the omitted
  authoritative minimum-pilot artifacts, including row-level predictions.
- The aggregate-analysis layer expects generated result tables from a valid
  run.

Consequently, the public repository supports code audit and synthetic testing
without data, but exact end-to-end execution requires locally obtained inputs
and integrity artifacts that match the frozen record. The program is designed
to stop on a mismatch rather than silently produce a different result.

## Frozen aggregate evidence

Reviewed aggregate tables, the selected hyperparameters, integrity summaries,
and two figures are under
[`results/full_core_experiment_v0.2/aggregate/`](results/full_core_experiment_v0.2/aggregate/).
They contain no raw observations or row-level predictions. See
[RESULTS.md](RESULTS.md) for interpretation and claim boundaries.

## Future reproducibility limits

Future API retrieval can differ because OpenAQ or an upstream provider may
correct, remove, relicense, or stop serving records. API availability and terms
can also change. Record retrieval time, metadata, licences, hashes, and runtime
versions for every independent attempt; never describe a later retrieval as
the frozen submitted dataset unless all required identities and hashes match.
