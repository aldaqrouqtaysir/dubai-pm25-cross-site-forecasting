# Frozen Aggregate Results

These results come from the frozen evidence in the private authoritative
record. Values were transferred from machine-readable aggregate evidence, not
from OCR. No experiment was rerun while creating this repository candidate.

## Principal six-configuration result

The principal reporting basis is the complete set of six target-excluded
learned configurations: Ridge F1/F2/F3 and HGB F1/F2/F3.

| Horizon | Positive macro-average configurations | Macro persistence-relative MAE skill range | Positive at all four sites |
| --- | ---: | ---: | ---: |
| 1 hour | 6/6 | 1.0%–4.0% | 3/6 |
| 3 hours | 6/6 | 4.0%–8.9% | 6/6 |
| 6 hours | 6/6 | 12.1%–18.5% | 6/6 |

This full-set comparison avoids choosing a different post-result best model at
each horizon.

## Fixed HGB-F3 comparison

The fixed HGB-F3 comparison is retained as a stable descriptive reference, not
as a winning or final model:

| Horizon | Macro MAE | Macro persistence-relative MAE skill | Positive sites |
| --- | ---: | ---: | ---: |
| 1 hour | 2.48 | 4.0% | 4/4 |
| 3 hours | 4.97 | 8.7% | 4/4 |
| 6 hours | 6.44 | 18.5% | 4/4 |

## Site variation, uncertainty, and sensitivities

- One-hour site-level consistency was weaker than at three and six hours.
- Forty-one site–horizon–configuration paired-bootstrap skill intervals were
  fully above zero. No macro bootstrap was defined, so no macro-level
  statistical-significance claim is made.
- Fifteen target-excluded site–horizon–configuration results crossed the
  frozen substantial-bias deterioration threshold. Improved MAE therefore does
  not necessarily mean improved calibration.
- Retaining flagged zero flatlines did not change whether all six macro skills
  were positive at any horizon.
- The cross-site-complete-timestamp sensitivity changed that all-six-positive
  conclusion at one hour, but not at three or six hours.

Transfer penalties and uncertainty intervals are descriptive for the observed
sites and period; they do not establish general performance across Dubai or
future periods.

## Included evidence

The [aggregate result index](results/full_core_experiment_v0.2/aggregate/README.md)
describes the included tables and figures. Raw measurements, processed
observations, source-validation rows, row-level predictions, and submitted
conference artifacts are not included.

## Interpretation boundary

The findings support only a bounded statement about short-horizon
predictability and cross-site transfer for four community-sensor streams during
the observed period. See [claim_boundaries.md](claim_boundaries.md).
