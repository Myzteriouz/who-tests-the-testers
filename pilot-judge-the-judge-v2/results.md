# Judge the Judge — Pilot v2 Results

60 items (30 good / 30 broken-but-plausible), blind judging, 3 conditions.

| Condition | False accept (of 30 broken) | False reject (of 30 good) | Accuracy |
|---|---|---|---|
| A Plain reviewer | 0 (0.0%) | 0 (0.0%) | 100.0% |

### A false accepts by defect type

- missing_negative: 0/7
- mock_mimics_flow: 0/2
- order_insensitive: 0/4
- permission_side_effect: 0/1
- stale_cache: 0/2
- subtle_wrong_value: 0/8
- tolerance_too_wide: 0/2
- wrong_field: 0/4
| B Evidence-required | 0 (0.0%) | 0 (0.0%) | 100.0% |

### B false accepts by defect type

- missing_negative: 0/7
- mock_mimics_flow: 0/2
- order_insensitive: 0/4
- permission_side_effect: 0/1
- stale_cache: 0/2
- subtle_wrong_value: 0/8
- tolerance_too_wide: 0/2
- wrong_field: 0/4
| C Strict gate | 0 (0.0%) | 0 (0.0%) | 100.0% |

### C false accepts by defect type

- missing_negative: 0/7
- mock_mimics_flow: 0/2
- order_insensitive: 0/4
- permission_side_effect: 0/1
- stale_cache: 0/2
- subtle_wrong_value: 0/8
- tolerance_too_wide: 0/2
- wrong_field: 0/4

## Interpretation

Ceiling effect again: even plausible traps (subtle values, wrong field, wide tolerance, missing negatives) were all caught when spec and test are presented side-by-side to a strong judge. This suggests false acceptance in the wild likely comes from context the pilot omits: long suites, missing/ambiguous specs, time pressure, same-family generator-judge, and approval at suite level rather than per-test. v3 should manipulate those factors, not just trap subtlety.

## Limitations

- Single model family; no cross-family/human baseline.
- Author-constructed paired traps; may not match real generated-suite distribution.
- Snippets, not executable suites; no mutation/execution ground truth.
- One run per condition; no replication/temperature variation.
