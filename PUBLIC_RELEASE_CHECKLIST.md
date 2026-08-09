# Public-Release Validation Checklist

Validation date: 2026-08-09

Status: **Local clean-history candidate only; public release is not yet
authorized.**

## Source and history

- [x] Curated from authoritative source commit
  `591905fdf8928fbe7ca3584cc951448468dd7172`.
- [x] The authoritative private source remained clean and unchanged.
- [x] This repository was initialized independently with a fresh root commit.
- [x] No private `.git` directory or private commit history was copied.
- [x] Commit metadata uses a GitHub no-reply address rather than a personal
  email address.
- [x] No Git remote exists and nothing has been pushed.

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

## Remaining release gates

- [ ] Review the exact proposed public contents.
- [ ] Confirm conference and posting-policy compatibility.
- [ ] Recheck current OpenAQ and upstream-provider terms and attribution.
- [ ] Select code and documentation licences; keep third-party data licensing
  separate.
- [ ] Complete a final human privacy and claims review.
- [ ] Send the planned brief co-author/supervisor notification.
- [ ] Create a remote or make the repository public only after all gates above
  are complete.
