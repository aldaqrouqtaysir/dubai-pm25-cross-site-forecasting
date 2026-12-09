# Public-Release Validation Checklist

Validation date: 2026-08-09

Status: **Approved for controlled public release on 2026-08-09.**

## Source and history

- [x] Curated from authoritative source commit
  `591905fdf8928fbe7ca3584cc951448468dd7172`.
- [x] The authoritative private source remained clean and unchanged.
- [x] This repository was initialized independently with a fresh root commit.
- [x] No private `.git` directory or private commit history was copied.
- [x] Commit metadata uses a GitHub no-reply address rather than a personal
  email address.
- [x] The controlled publication workflow began with no pre-existing Git
  remote and no previously pushed public history.

## Scientific and data boundaries

- [x] No data retrieval or scientific experiment was run during curation.
- [x] Both current v0.2 protocol files match their frozen SHA-256 hashes.
- [x] Core implementation and synthetic tests match the authoritative source
  files byte-for-byte.
- [x] Included result files are aggregate tables, metadata, integrity summaries,
  and two reviewed figures only.
- [x] No raw API response, raw measurement, processed observation, row-level
  prediction, source-validation table, or minimum-pilot result artifact is
  present in the working tree or Git history.

## Automated validation

- [x] Non-network test suite: **117 tests passed** with warnings treated as
  errors.
- [x] Markdown relative-link validation passed.
- [x] Heuristic secret scan reported **0 findings**.
- [x] Personal-information and private-path scan passed.
- [x] Unsupported acceptance/publication/presentation-language scan passed.
- [x] Excluded-path scan passed for both the current tree and all local commits.
- [x] Large-file scan passed; the largest tracked file is 214,863 bytes.
- [x] Git whitespace checks passed before every commit.

## Deliberate exclusions

- [x] Internal AI, decision, research, review, and work-note records.
- [x] Supervisor correspondence and submission records.
- [x] Submitted abstract and poster artifacts.
- [x] Detailed populated provenance tables containing coordinates or owner
  metadata.
- [x] Conference-facing evidence-generation code and files.
- [x] Superseded protocols, archives, caches, and local environments.

## Completed release gates

- [x] The exact proposed public contents were reviewed.
- [x] Conference and posting-policy compatibility was reviewed on the limited
  basis documented below.
- [x] Current OpenAQ and upstream-provider terms and attribution were reviewed.
- [x] Code and documentation licences were selected while keeping third-party
  data licensing separate.
- [x] The final privacy and claims review was completed.
- [x] Co-author/supervisor notification and approval were received.
- [x] Controlled creation of an initially private remote was authorized, with
  public visibility permitted only after remote verification and passing CI.

## Conference-policy basis

- No explicit prohibition on a separate public code and methodology repository
  was identified on the [official DECE website](https://www.dece.ae/) or its
  [public Call for Papers](https://www.dece.ae/Call%20For%20Papers%20DECE2026.pdf)
  as reviewed on 2026-08-09. This is not a statement that DECE explicitly
  approved GitHub publication.
- The repository excludes all submitted conference artifacts.
- The structured abstract and poster were submitted, and the conference
  decision remains pending.
- Co-author approval for publishing the cleaned repository was received.
- Publication proceeds only on this limited and documented basis.
