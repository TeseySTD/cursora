# Validation report: trajectory bot score

CAPTHCA-55. Input: CAPTHCA-51 evaluation run `20261130T215734Z`
([generated report](../experiments/reports/20261130T215734Z.md), [log](../experiments/log.csv)).
Model: `random_forest-4ade176`, described in the [model card](model-card.md). Thresholds M-1…M-5
and NFR-1…NFR-7: CAPTHCA-49 (Confluence → Sprint 5 · Quality & Testing → Requirements).

## Setup

- Commit `4ade176`, data revision `c273c662488d`, seed 42, feature window 0.5 s.
- Humans: CaptchaSolve30k, a seeded sample of each official split. Bots: the CAPTHCA-46
  generator, one seed per split (DR-4).
- Test split: 5 000 humans (≈ 4 397 mouse, ≈ 603 touch) and 633 bots.
- Protocol: fit on train; fit Platt calibration, choose the threshold (human FPR ≤ 0.05) and
  pick the release candidate (best validation PR-AUC among learned models) on validation; report
  on test once. The test split chose nothing.
- Intervals: 95 % bootstrap over test sessions.

## Baseline ladder (test split)

| Model              | Recall               | FPR                  | Precision            | PR-AUC               | ROC-AUC | ECE   |
| ------------------ | -------------------- | -------------------- | -------------------- | -------------------- | ------- | ----- |
| `always_human`     | 0.000                | 0.000                | n/a                  | 0.112                | 0.500   | 0.004 |
| `rules_only`       | 0.404 [0.363, 0.441] | 0.025 [0.021, 0.029] | 0.674 [0.629, 0.719] | 0.406 [0.374, 0.439] | 0.801   | 0.008 |
| `isolation_forest` | 0.000                | 0.046 [0.040, 0.052] | 0.000                | 0.171 [0.161, 0.182] | 0.697   | 0.055 |
| `random_forest`    | 0.951 [0.932, 0.965] | 0.046 [0.040, 0.052] | 0.724 [0.698, 0.749] | 0.953 [0.942, 0.963] | 0.992   | 0.006 |

- `rules_only` is two fixed rules in the ladder (near-constant speed, never pauses), not the API's
  Risk Engine rules. M-5 says the model adds over simple rules, not over the production engine.
- `isolation_forest` (trained on humans only) ranks above chance (ROC-AUC 0.70) but catches no
  bot at the FPR-matched threshold: the bots are not unusual _humans_, they are a different
  population, so labels are needed.
- The Random Forest is a large step over the ladder on every metric. That step is suspiciously
  large given the data (see [Threats to validity](#threats-to-validity)).

## Metrics by class and slice (`random_forest`, test split)

### Humans: false-positive rate

| Slice                    | FPR [95 % CI]            | Against M-3 (≤ 0.08) |
| ------------------------ | ------------------------ | -------------------- |
| all humans               | 0.046 [0.040, 0.052]     | (M-2: pass)          |
| **input = mouse**        | **0.034 [0.028, 0.039]** | pass                 |
| input = touch            | 0.136 [0.108, 0.164]     | fail                 |
| game = polygon-stacking  | 0.051 [0.041, 0.063]     |                      |
| game = sheep-herding     | 0.044 [0.035, 0.055]     |                      |
| game = thread-the-needle | 0.043 [0.034, 0.053]     |                      |

Touch is 12 % of humans but 36 % of false positives (82 of 230); its CI lies entirely above 0.08,
so this is not sampling noise. The game slices overlap and show no game-specific problem.

### Bots: recall

| Slice              | Recall [95 % CI]     |
| ------------------ | -------------------- |
| all bots           | 0.951 [0.932, 0.965] |
| bot = `linear_bot` | 1.000 [1.000, 1.000] |
| bot = `bezier_bot` | 0.960 [0.930, 0.985] |
| bot = `noisy_bot`  | 0.904 [0.866, 0.937] |

`noisy_bot` is the hardest type and the only one whose interval reaches below M-1's 0.90.

### Mouse-only scope

The release scope is mouse input. Bots carry no input type, so recall is unchanged; at the same
threshold the mouse-only operating point is:

| Metric    | Value                | Source                                 |
| --------- | -------------------- | -------------------------------------- |
| Recall    | 0.951 [0.932, 0.965] | unchanged                              |
| FPR       | 0.034 [0.028, 0.039] | mouse slice                            |
| Precision | ≈ 0.80 (602 / 750)   | derived from error counts, no interval |

PR-AUC, ECE and calibration were not computed for mouse only, and the model was trained and its
threshold chosen with touch humans included. Release condition C2 below asks for a mouse-only run.

## Error analysis (`random_forest`, test split)

- **230 false positives** (humans flagged): 148 mouse, 82 touch; spread evenly over the three
  games (83 / 72 / 75).
- **31 false negatives** (bots missed): 23 `noisy_bot`, 8 `bezier_bot`, 0 `linear_bot`.
- Mean features of each group:

| Group          | `speed_mean` | `speed_std` | `speed_max` | `accel_mean` | `pause_frac` |
| -------------- | ------------ | ----------- | ----------- | ------------ | ------------ |
| flagged humans | 150          | 85          | 315         | 2 560        | 0.080        |
| passed humans  | 202          | 194         | 771         | 4 900        | 0.211        |
| missed bots    | 156          | 97          | 344         | 3 380        | 0.178        |

- Reading: flagged humans are slow, steady and rarely pause, which is the profile of the
  generator's bots. Missed bots are the noisy and curved ones that pause like humans. The two
  error groups sit close to each other in feature space, so moving the threshold trades one for
  the other; more features (OQ-15) are the way to separate them, not tuning.
- Most important features: `speed_max` 0.29, `accel_mean` 0.24, `pause_frac` 0.21.
- Not analysed (no data): users with motor impairments or assistive pointers, trackpads vs mice,
  screen sizes. Hypothesis to test on widget data: slow, steady humans in these groups are the
  ones being flagged.

## Calibration

- ECE before calibration 0.016; after Platt scaling **0.006 [0.005, 0.011]** (M-4: ≤ 0.05).
- Reliability (test split):

| Mean predicted | Observed bot rate | n     |
| -------------- | ----------------- | ----- |
| 0.009          | 0.008             | 4 885 |
| 0.147          | 0.269             | 67    |
| 0.249          | 0.405             | 42    |
| 0.351          | 0.417             | 24    |
| 0.447          | 0.300             | 20    |
| 0.553          | 0.409             | 22    |
| 0.646          | 0.750             | 24    |
| 0.762          | 0.688             | 32    |
| 0.854          | 0.860             | 57    |
| 0.969          | 0.970             | 460   |

- The ECE is low mostly because 95 % of sessions sit in the two end bins, which are well
  calibrated. The bins from 0.1 to 0.8 hold 231 sessions together and under-predict bots in the
  0.1–0.4 range by 7–16 points; with 20–70 sessions per bin these are noisy.
- The probability is calibrated at the validation base rate (11.6 % bots). In production the base
  rate is unknown, so the score is calibrated in rank, not in absolute meaning (model card,
  Output).

## Threats to validity

1. **Synthetic bots, one generator.** The test bots come from the same generator as the training
   bots, so the test measures recall on known bot types. Recall of 1.000 on `linear_bot` shows how
   easy they are.
2. **Different populations, not only different behaviour.** Humans and bots differ in source
   (dataset vs generator) and capture rate (240 Hz vs 60 Hz). Resampling is tested
   (`tc_pipe_03`), but the model could still learn a source artefact. A useful check: score
   generator bots replayed through the human pipeline, or real scripted sessions.
3. **Task shift.** CapyCap games are not the widget's line-drawing task; nothing here measures
   FPR on widget users.
4. **DR-6 exclusion.** 36 % of generated bots (no humans) are dropped as too short. Metrics apply
   only to sessions lasting at least 0.5 s after the first movement.
5. **Single run.** One seed; the intervals cover test sampling, not training variance.

## Release decision

Options for the sprint review: release / release with conditions / reject.

**Recommendation: release with conditions** _(draft for the team; decision pending the sprint
review)._

- For: every M-check passes for mouse input; PR-AUC 0.953 vs 0.406 for the rules baseline;
  p95 latency 6.4 ms; reproducible (NFR-5); the engine keeps working without it (NFR-2).
- Against a plain release: touch fails M-3, all bots are synthetic, and nothing has been measured
  on widget traffic.
- Against rejecting: the model is an optional input with a rules-only fallback, so a guarded
  release carries little risk and is the only way to get widget data for the next model.

| #   | Condition                                                                                                                                                      | Owner       |
| --- | -------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------- |
| C1  | Score mouse sessions only; touch sessions get `ml_score=None`. Needs the input type at serving time: `TODO(team)` whether the widget sends it (OQ-15).         | API, widget |
| C2  | Re-run the evaluation with touch excluded from all splits, report mouse-only PR-AUC, ECE and intervals, and confirm M-1…M-5.                                   | ML          |
| C3  | Implement `MlScorer` in the API from the joblib artefact and settle the score semantics in `ml_port.py` (OQ-16).                                               | API         |
| C4  | Until FPR on widget traffic is known, log `ml_score` with each decision before it can change one (shadow mode). `TODO(team)`: the weight or period this needs. | team        |
| C5  | Gate the artefact on the checks: `evaluate.py` saves the model even when a check fails.                                                                        | ML          |

Decision: _pending sprint review._
