# Source Code

- `openaq_data_gate.py`: authenticated OpenAQ API v3 retrieval, sensor
  discovery, timestamp validation, provenance, quality-control summaries, and
  local data manifests;
- `pilot_features.py`: continuity-safe feature construction, feature-set
  definitions, split constants, metrics, and site-weighting utilities;
- `minimum_pilot.py`: frozen one-hour target-excluded and seen-site pilot;
- `full_core_experiment.py`: frozen four-site, three-horizon orchestration and
  integrity gates;
- `full_core_analysis.py`: governed aggregate analyses, sensitivities,
  bootstrap intervals, and figures.

The implementation is copied byte-for-byte from the private authoritative
source snapshot. Run the synthetic tests before using it. The experiment entry
points require omitted local data and integrity artifacts; see
[`../REPRODUCIBILITY.md`](../REPRODUCIBILITY.md).

`build_submission_evidence.py` is intentionally not included because the
conference-facing evidence package and submission workflow remain private.
