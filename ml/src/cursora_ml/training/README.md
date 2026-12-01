# training

Trains the random forest the API scores sessions with (docs/mvp-decisions.md, D12 and T12) on
feature vectors produced by `cursora_features.extract_features`, the function the API calls.

- `signals.py` turns CaptchaSolve30k humans and generator bots into the widget's `Signal` list
  (moves throttled like the widget, a click on each button release, no `env` signal).
- `train_rf.py` trains on the train split, prints validation metrics and saves
  `ml/models/rf.joblib` (git-ignored): a plain `RandomForestClassifier` whose
  `feature_names_in_` equals `FEATURE_NAMES`; `predict_proba(X)[:, 1]` is the bot probability.

```sh
uv run --package cursora-ml python -m cursora_ml.training.train_rf \
    --humans-dir ml/data/captchasolve30k --max-humans 5000 --seed 42
```

Known limits:

- `webdriver` is always 0 in training (the datasets have no browser environment), so the model
  ignores it; the `webdriver` risk rule covers it.
- CaptchaSolve30k coordinates are a 200x200 grid, the widget sends CSS pixels, so `mean_speed`
  and `max_speed` are in different units at training and serving time.
  TODO(team): a grid-to-pixel scale, or train on scale-free features only.
