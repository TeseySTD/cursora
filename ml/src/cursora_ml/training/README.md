# training

Trains the random forest baseline (docs/mvp-decisions.md, D12 and T12) on feature vectors
produced by `cursora_features.extract_features`, the function the API calls. The API loads the
committed model at startup and scores the route CAPTCHA answer with it (`risk/ml_sklearn.py`).
To retrain, see [Retrain the model](../../../README.md#retrain-the-model) in `ml/README.md`.

- `signals.py` turns CaptchaSolve30k humans and generator bots into the widget's `Signal` list
  (moves throttled like the widget, a click on each button release, and an `env` signal with
  `webdriver: false` at the game start, standing in for the page start).
- `train_rf.py` trains on the train split, prints validation metrics and saves
  `ml/models/rf.joblib` (compressed) and `ml/models/rf.json` (scikit-learn version, feature names,
  validation metrics), both committed: a plain `RandomForestClassifier` whose
  `feature_names_in_` equals `FEATURE_NAMES`; `predict_proba(X)[:, 1]` is the bot probability.

```sh
uv run --package cursora-ml python -m cursora_ml.training.train_rf \
    --humans-dir ml/data/captchasolve30k --max-humans 5000 --seed 42
```

Known limits:

- The model is used only at the route CAPTCHA stage, where the coordinates are in grid units.
- `webdriver` is always 0 in training (the datasets have no browser environment), so the model
  ignores it; the `webdriver` risk rule covers it.
- CaptchaSolve30k coordinates are a 200x200 grid, the widget sends CSS pixels, so `mean_speed`
  and `max_speed` are in different units at training and serving time.
  TODO(team): a grid-to-pixel scale, or train on scale-free features only.
