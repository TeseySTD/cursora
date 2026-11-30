# ML Test Score self-assessment

CAPTHCA-55. Rubric: E. Breck et al., "The ML Test Score: A Rubric for ML Production Readiness and
Technical Debt Reduction", IEEE Big Data 2017. Assessed 2026-12-01 at the state of `main` after
the CAPTHCA-51 run `20261130T215734Z`.

Scoring per test: **0** not done, **0.5** done manually with results shared, **1** automated and
run repeatedly (here: in CI). Section score = sum of its tests; **final score = the lowest section
score**.

## Result

| Section                 | Score   |
| ----------------------- | ------- |
| Data and features       | 4.5 / 7 |
| Model development       | 3 / 7   |
| ML infrastructure       | 4.5 / 7 |
| Monitoring              | 1.5 / 7 |
| **ML Test Score (min)** | **1.5** |

In the paper's scale, (1, 2] means "a first pass at basic productionization, but additional
investment may be needed". Monitoring sets the score, which is expected: the model is not
served yet.

CI note: `pnpm test:ml` runs the evaluation tests on small synthetic splits
(`ml/tests/conftest.py`), so "automated" below means the pipeline is tested, not that the reported
metrics are recomputed in CI. Tests on the real dataset skip in CI.

## Data and features (4.5)

| #   | Test                                          | Score | Evidence                                                                                           |
| --- | --------------------------------------------- | ----- | -------------------------------------------------------------------------------------------------- |
| 1   | Feature expectations are captured in a schema | 0.5   | Bot schema and ranges in CI (`tc_data_01`); human schema (`tc_data_08`) runs only with the dataset |
| 2   | All features are beneficial                   | 0.5   | Importances reported per run; no ablation                                                          |
| 3   | No feature's cost is too much                 | 0.5   | Whole-vector latency measured (NFR-1); no per-feature cost                                         |
| 4   | Features adhere to meta-level requirements    | 0.5   | Kinematics only, no identifiers; checked by review                                                 |
| 5   | The data pipeline has privacy controls        | 1     | `tc_data_07` (no identifiers in training records) in CI; dataset terms in `ml/README.md`           |
| 6   | New features can be added quickly             | 0.5   | One shared implementation (`packages/features`), `cursora-new-signal` skill; not timed             |
| 7   | All input feature code is tested              | 1     | `tc_pipe_01`…`07` in CI (determinism NFR-6, names, sampling rate, pauses, exclusions)              |

## Model development (3)

| #   | Test                                            | Score | Evidence                                                                                        |
| --- | ----------------------------------------------- | ----- | ----------------------------------------------------------------------------------------------- |
| 1   | Model specs are reviewed and versioned          | 1     | Code in git, CODEOWNERS review, run logged with commit in `log.csv`                             |
| 2   | Offline metrics correlate with online impact    | 0     | No online data                                                                                  |
| 3   | All hyperparameters have been tuned             | 0     | Fixed values (300 trees, `min_samples_leaf=5`)                                                  |
| 4   | The impact of model staleness is known          | 0     | Not studied                                                                                     |
| 5   | A simpler model is not better                   | 1     | Baseline ladder every run, M-5; `tc_mod_04` checks the ladder in CI                             |
| 6   | Model quality is sufficient on important slices | 0.5   | Slices by input, game and bot type every run; reviewed by hand, not gated (M-3 failed silently) |
| 7   | The model is tested for inclusion               | 0.5   | Touch slice reviewed and excluded; no data on assistive pointers or motor impairments           |

## ML infrastructure (4.5)

| #   | Test                                      | Score | Evidence                                                                                |
| --- | ----------------------------------------- | ----- | --------------------------------------------------------------------------------------- |
| 1   | Training is reproducible                  | 1     | `tc_mod_06` (NFR-5): same seed, same metrics, in CI                                     |
| 2   | Model specs are unit tested               | 1     | `tc_mod_01`…`03` (bootstrap, threshold, ECE), `tc_con_01`…`03` (contract)               |
| 3   | The ML pipeline is integration tested     | 1     | `tc_mod_04`, `tc_mod_05` run `evaluate.main` end to end in CI                           |
| 4   | Model quality is validated before serving | 0.5   | Checks computed and reviewed by hand; the artefact is saved even if a check fails       |
| 5   | The model is debuggable                   | 0.5   | `score()` on one vector, error analysis, session replay player (`cursora_ml.replay`)    |
| 6   | Models are canaried before serving        | 0     | No serving path                                                                         |
| 7   | Serving models can be rolled back         | 0.5   | Remove or replace the file at `CURSORA_ML_MODEL_PATH` → rules only (D12, NFR-2); manual |

## Monitoring (1.5)

| #   | Test                                                  | Score | Evidence                                                            |
| --- | ----------------------------------------------------- | ----- | ------------------------------------------------------------------- |
| 1   | Dependency changes result in notification             | 0     | Dependabot updates libraries, but nothing re-validates the model    |
| 2   | Data invariants hold in training and serving inputs   | 0     | No serving inputs yet                                               |
| 3   | Training and serving features compute the same values | 0.5   | Same code by construction (`packages/features`); not monitored      |
| 4   | Models are not too stale                              | 0     | No age check                                                        |
| 5   | The model is numerically stable                       | 0.5   | `score()` rejects NaN and infinity (`tc_con_02`); not monitored     |
| 6   | The model has not regressed in speed                  | 0.5   | `tc_con_04` latency test in CI on a synthetic model; not in serving |
| 7   | The model has not regressed in prediction quality     | 0     | No production labels                                                |

## Cheapest next points

- Fail the run, or skip saving the artefact, when an M-check fails (infra 4, model 6): +1.
- Log `ml_score`, `version` and the feature vector with each decision in shadow mode (monitoring
  2, 3, 7 become possible).
- Record `model.version` and age at API start-up and warn past an agreed age (monitoring 4).
