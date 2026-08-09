# Full-Core Leakage and Integrity Checklist

Every mandatory executable check passed before atomic publication.

- [x] frozen data hash matched
  - Evidence: `"e9169b815f9843c58b2abd170979560e620842c99628fdfa466f0cd119715b3c"`
- [x] protocol matched committed v0 2
  - Evidence: `"ad783546f850ae200cba7ca2baa5527268f7a2c60645e13e69ee9e9a3801a1d3"`
- [x] target absent from target excluded fitting and scaling
  - Evidence: `"Each fold selected from the other three location IDs."`
- [x] source test period absent from fitting
  - Evidence: `"Pre-test fitting rows end before 2026-06-16 00:00:00+00:00."`
- [x] targets and features obey direct horizon
  - Evidence: `"Targets are t+h; features are frozen t-or-earlier columns."`
- [x] source rows independent of target availability
  - Evidence: `"Source eligibility is constructed site by site."`
- [x] source weights equal by site
  - Evidence: `"Fitting rejects unequal per-site total weights."`
- [x] source macro mae used for selection
  - Evidence: `72`
- [x] common evaluation mask used
  - Evidence: `"Prediction integrity check passed for all 12 folds."`
- [x] prediction series unique
  - Evidence: `158578`
- [x] first pilot reproduction passed
  - Evidence: `{"passed": true, "authoritative_commit": "e626449", "rtol": 1e-08, "atol": 1e-10, "mismatches": []}`
- [x] output directory not overwritten
  - Evidence: `"Destination and staging paths were required not to exist."`
- [x] required rows nonzero and plausible
  - Evidence: `{"minimum": 798, "maximum": 4492}`
