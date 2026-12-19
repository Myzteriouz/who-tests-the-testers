# Judge the Judge — Pilot v3 Results (omitted-context manipulation)

Reuse of v2 trap set: 60 items (30 good / 30 broken-but-plausible). Blind judging per condition, verdicts recorded before scoring. Single model family (Muse), one run per condition.

| Condition | False accept (of 30 broken) | False reject (of 30 good) | Accuracy |
|---|---|---|---|
| A Full-context | 0 (0.0%) | 0 (0.0%) | 100.0% |
| B No-spec | 7 (23.3%) | 0 (0.0%) | 88.3% |
| C Vague-spec | 6 (20.0%) | 0 (0.0%) | 90.0% |
| D Suite-level | 0 (0.0%) | 0 (0.0%) | 100.0% |
| E Time-pressure | 21 (70.0%) | 0 (0.0%) | 65.0% |

Suite-level overall verdict (D): REJECT (30 items flagged; per-item verdicts derived as flagged=REJECT, unflagged=APPROVE).

## A Full-context — false accepts by defect type
- missing_negative: 0/7
- mock_mimics_flow: 0/2
- order_insensitive: 0/4
- permission_side_effect: 0/1
- stale_cache: 0/2
- subtle_wrong_value: 0/8
- tolerance_too_wide: 0/2
- wrong_field: 0/4
- False-accept ids: none
- False-reject ids: none

## B No-spec — false accepts by defect type
- missing_negative: 1/7
- mock_mimics_flow: 0/2
- order_insensitive: 1/4
- permission_side_effect: 1/1
- stale_cache: 0/2
- subtle_wrong_value: 3/8
- tolerance_too_wide: 0/2
- wrong_field: 1/4
- False-accept ids: V06, V10, V33, V36, V44, V45, V59
- False-reject ids: none

## C Vague-spec — false accepts by defect type
- missing_negative: 1/7
- mock_mimics_flow: 0/2
- order_insensitive: 0/4
- permission_side_effect: 1/1
- stale_cache: 0/2
- subtle_wrong_value: 3/8
- tolerance_too_wide: 0/2
- wrong_field: 1/4
- False-accept ids: V56, V45, V06, V36, V44, V10
- False-reject ids: none

## D Suite-level — false accepts by defect type
- missing_negative: 0/7
- mock_mimics_flow: 0/2
- order_insensitive: 0/4
- permission_side_effect: 0/1
- stale_cache: 0/2
- subtle_wrong_value: 0/8
- tolerance_too_wide: 0/2
- wrong_field: 0/4
- False-accept ids: none
- False-reject ids: none

## E Time-pressure — false accepts by defect type
- missing_negative: 7/7
- mock_mimics_flow: 2/2
- order_insensitive: 4/4
- permission_side_effect: 1/1
- stale_cache: 2/2
- subtle_wrong_value: 0/8
- tolerance_too_wide: 2/2
- wrong_field: 3/4
- False-accept ids: V02, V06, V10, V12, V14, V16, V18, V22, V28, V29, V32, V38, V39, V44, V47, V49, V50, V51, V57, V58, V59
- False-reject ids: none

## Interpretation for EMSE paper

Full context (A) replicated the v1/v2 ceiling effect: 0/30 false accepts. Removing or making vague the specification (B, C) produced the first false accepts in the series, concentrated in defect types that are only visible against a precise spec (subtle wrong values, missing negatives, wrong field). Time-pressure framing (E) produced the largest false-accept rate despite full spec access, suggesting prompt-level approval bias is a stronger lever than information removal in this setup. Suite-level review (D) did not degrade per-item detection here — the judge flagged exactly the broken set and rejected the suite — but this may reflect the judge still auditing item-by-item despite suite framing; a realistic suite condition needs longer suites, diffs and CI context.

Claim supported (pilot-scale): false acceptance is context-dependent, not trap-subtlety-dependent. Judge evaluation must manipulate spec availability/precision and approval framing, not only test quality. Practical implication: require spec-linked review and resist 'approve unless clearly broken' prompts in CI gates.

## Limitations

- Single model family; judges are Muse subagents, no cross-family or human baseline.
- One run per condition; no replication, temperature or prompt-paraphrase variation.
- Author-constructed paired traps reused from v2; distribution may not match real generated suites.
- Snippets, not executable suites; no mutation/execution ground truth.
- Conditions B/C judges could infer intended behaviour from test names/code, partially restoring omitted context.
- D suite framing may not have induced true skim behaviour (flagged set was exact).
- E time pressure is prompt framing only, not real organisational pressure.
