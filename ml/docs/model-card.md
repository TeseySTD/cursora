# Model card: trajectory bot score

CAPTHCA-55. Source run: `20261130T215734Z` (commit `4ade176`), produced by the CAPTHCA-51
evaluation script ([report](../experiments/reports/20261130T215734Z.md),
[log](../experiments/log.csv)). Metrics and their analysis: [validation report](validation-report.md).
Requirement IDs (DR, NFR, M) come from CAPTHCA-49, specified in Confluence → Sprint 5 · Quality &
Testing → Requirements.

## Served model: `rf.joblib`

What `compose up` runs is a simpler model than the evaluated one below: a scikit-learn
`RandomForestClassifier` (300 trees, `min_samples_leaf=5`, balanced classes) on the 11 features
of `cursora_features.extract_features` (`ml/models/rf.joblib` + `rf.json`, both committed,
trained by `pnpm ml:train`). The API scores only the route CAPTCHA answer with it
(`ml_score`, mixed in as `0.6 * rules + 0.4 * ml`).

| Item               | Value (from `rf.json`)                       |
| ------------------ | -------------------------------------------- |
| Trained at         | 2026-12-01T11:59:11Z, seed 42                |
| scikit-learn       | 1.9.1 (the API refuses any other version)    |
| Dataset revision   | `c273c662488d` (CaptchaSolve30k)             |
| Training data      | 5 000 humans per split, 1 000 generated bots |
| Validation ROC-AUC | 0.9986                                       |
| Validation PR-AUC  | 0.9938                                       |
| Recall at 0.5      | 0.975                                        |
| FPR at 0.5         | 0.0132                                       |

Limits of this model:

- **Bots are synthetic**, from our own generator, so these validation numbers are an upper
  bound: they say nothing about real scripted browsers or replayed human traces.
- **Humans are CaptchaSolve30k players**, not users of our widget.
- **`webdriver` is always 0 in training**; the model ignores it and the `webdriver` rule covers it.
- **Used only at the route CAPTCHA stage**, the one measured in the training data's 200x200 grid
  units. Page-level signals are CSS pixels, so the model never scores them.
- If the model is missing or incompatible the API logs it and decides with rules only.

The sections below describe the evaluated `TrajectoryModel` (CAPTHCA-55), not this model.

## Summary

| Item             | Value                                                                          |
| ---------------- | ------------------------------------------------------------------------------ |
| Model version    | `random_forest-4ade176`                                                        |
| Contract version | `1.0` (`MODEL_CONTRACT_VERSION` in `cursora_ml/evaluation/models.py`)          |
| Algorithm        | scikit-learn `RandomForestClassifier` + Platt scaling (logistic regression)    |
| Artefact         | `ml/models/trajectory_model.joblib` (git-ignored), a pickled `TrajectoryModel` |
| Owner            | ML stream (CODEOWNERS of `ml/`)                                                |
| Scope            | **Mouse input only.** Touch sessions are out of scope for this version.        |
| Status           | Release candidate; release decision pending the sprint review                  |

## Intended use

- Give the Risk Engine an optional bot probability for one pointer trajectory, as the `ml_score`
  input behind the `MlScorer` port (FR-27, D12). Used only at the `checkbox` and `challenge`
  stages.
- One input among several: the Risk Engine must still decide without it (BR-8, NFR-2), and
  `ml_score` never decides on its own (`0.6 · rules + 0.4 · ml_score`, D12 /
  `mvp-decisions.md`).

### Out of scope

- **Touch input.** Human FPR on touch is 0.136 [0.108, 0.164], above M-3's 0.08. Touch sessions
  must get `ml_score=None`, which falls back to rules only.
- Identifying, profiling or re-identifying people. The dataset's terms forbid it (see
  [ml/README.md](../README.md#data)), and the features carry no identifiers.
- Page views, keyboard-only users, and sessions that end less than 0.5 s after the first
  pointer movement (no feature vector; see [Inputs](#inputs)).
- Any bot not resembling the three generator types (`linear_bot`, `noisy_bot`, `bezier_bot`).
  Recall on real bots is unknown.

## Contract

### Inputs

A feature vector from `cursora_features.trajectory_features(tick_inputs, tick_hz=…,
window_s=0.5)`, the only feature implementation shared by training and the API (BR-37, NFR-6).
The names and their order are `TRAJECTORY_FEATURES`:

| Feature      | Meaning (first 0.5 s after the first movement, resampled to 60 Hz) | Importance |
| ------------ | ------------------------------------------------------------------ | ---------- |
| `speed_mean` | mean pointer speed (grid units / s)                                | 0.136      |
| `speed_std`  | standard deviation of speed                                        | 0.128      |
| `speed_max`  | maximum speed                                                      | 0.290      |
| `accel_mean` | mean absolute change of speed between steps                        | 0.242      |
| `pause_frac` | share of steps shorter than 0.05 grid units (pointer still)        | 0.205      |

Coordinates are on the 200 × 200 logical grid of the training data. `trajectory_features`
returns `None` when the pointer never moves or the session ends less than 0.5 s after the first
movement (DR-6); the caller then
passes `ml_score=None`.

`TrajectoryModel.score(features)` raises `ValueError` on a missing name or a non-finite value
(`tc_con_02`). The caller treats any exception as "no score" (D12).

### Output

- A `float` in [0, 1] (`tc_con_01`): the calibrated probability that the trajectory is a bot.
- The calibration is fitted on the validation split, where 11.6 % of sessions are bots. The
  number is a probability **at that base rate**: if the real share of bots differs, so does the
  meaning of e.g. 0.3. Treat it as a ranked, calibrated score, not as a production bot rate.
- `TrajectoryModel.threshold` = 0.0491 is the lab operating point (human FPR ≤ 0.05 on
  validation). The API does not use it: the Risk Engine mixes the score with rules and applies
  the site's sensitivity thresholds. How the mixed score maps to decisions is open (OQ-16,
  OQ-17), so this card promises no FPR for production decisions.

### Latency

p95 of one `score` call: **6.4 ms** (500 calls, one vector, evaluation machine). NFR-1 limit:
20 ms. Checked in CI by `tc_con_04` on a small synthetic model.

### Versioning and metadata

The artefact carries `version` (`<model>-<git commit>`), `contract_version`, `features` and
`metadata` (`data_revision`, `seed`, `window_s`) (`tc_con_03`). A change to the feature list,
the output meaning or the input validation bumps `contract_version`.

## Training data

| Split      | Humans (CaptchaSolve30k) | Bots kept / generated | Excluded (DR-6) |
| ---------- | ------------------------ | --------------------- | --------------- |
| train      | 20 000                   | 624 / 1 000           | 376 bots        |
| validation | 5 000                    | 657 / 1 000           | 343 bots        |
| test       | 5 000                    | 633 / 1 000           | 367 bots        |

- **Humans:** [CaptchaSolve30k](https://huggingface.co/datasets/Capycap-AI/CaptchaSolve30k),
  revision `c273c662488d`, the three CapyCap games, 240 Hz ticks. A seeded sample of each
  official split. Mouse and touch users both; this version is trained on both but released for
  mouse only.
- **Bots:** the team's generator (CAPTHCA-46), equal mix of `linear_bot`, `noisy_bot`,
  `bezier_bot`, 60 Hz ticks, one seed per split so splits share no session (DR-4).
- **Exclusions:** about 36 % of generated bots and no humans are dropped because the session ends
  less than 0.5 s after the first movement. The test set therefore has no very short bots; the Risk Engine meets them
  with rules only.
- No production (widget) data was used. The widget's own task (draw a line without touching the
  shapes) is not one of the CapyCap games.

## Quality (test split, all inputs unless noted)

| Check                               | Value [95 % CI]                                        | Result                                      |
| ----------------------------------- | ------------------------------------------------------ | ------------------------------------------- |
| M-1 bot recall ≥ 0.90               | 0.951 [0.932, 0.965]                                   | pass                                        |
| M-2 human FPR ≤ 0.05                | 0.046 [0.040, 0.052]; mouse 0.034                      | pass                                        |
| M-3 FPR mouse and touch each ≤ 0.08 | mouse 0.034 [0.028, 0.039]; touch 0.136 [0.108, 0.164] | mouse pass, touch fail → touch out of scope |
| M-4 ECE ≤ 0.05 after calibration    | 0.006 [0.005, 0.011]                                   | pass                                        |
| M-5 PR-AUC > rules-only baseline    | 0.953 vs 0.406                                         | pass                                        |
| NFR-1 p95 latency ≤ 20 ms           | 6.4 ms                                                 | pass                                        |
| NFR-5 reproducibility               | `tc_mod_06` (same seed → same metrics)                 | pass (CI, synthetic data)                   |

## Limitations and risks

1. **Synthetic bots only.** Every bot in training and test comes from our generator. The scores
   show the model separates _these_ bots from CaptchaSolve30k humans (recall 1.000 on
   `linear_bot`). They say nothing about scripted browsers, replayed human traces or
   ML-driven bots.
2. **Dataset shift to the widget.** Humans played CapyCap games; production users draw a line in
   the widget. Speed and pause distributions may differ, and the FPR on real visitors is
   unknown.
3. **Different capture rates.** Humans are recorded at 240 Hz, bots at 60 Hz. Features are
   resampled to one rate (`tc_pipe_03`), but any leftover rate artefact would inflate the
   scores.
4. **Slow, steady humans look like bots.** Flagged humans move slower and pause less than passed
   humans (mean `pause_frac` 0.08 vs 0.21, `speed_max` 315 vs 771). People with motor
   impairments or using assistive pointers could be over-represented here; this was not
   measured.
5. **Calibration in the middle range is rough.** Bins between 0.1 and 0.8 hold at most 1.2 % of
   sessions each, and some under-predict the bot rate (0.15 predicted vs 0.27 observed, n = 67).
6. **Not served.** The API serves the random forest above, not this `TrajectoryModel`;
   `MlScorer` returns a bot probability in [0, 1] or `None`.

## Ethical considerations

The model works on pointer kinematics over half a second and stores nothing. Training records
carry no identifiers (`tc_data_07`). A false positive costs a human a challenge (or a block at
high sensitivity), which is why touch, where the FPR is three times the mouse FPR, is excluded
and why the score is only one input of the Risk Engine.
