# MVP decisions and contracts (vibe-coding day)

Status: **decided** (30 Nov 2026). These close the `TODO(team)` items that block the MVP.
Change them only by editing this file in a PR, so every agent and person codes against the same contract.

Goal of the day: the demo path works end to end in `compose up`:
visitor opens demo site → widget → Risk Engine decision → (checkbox → route CAPTCHA) → `/protected/` passes through Nginx; admin sees counts and can move sensitivity.

## 1. Decisions

| #   | Topic                              | Decision                                                                                                                                                                                                              |
| --- | ---------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| D1  | Where the API lives for the widget | The customer Nginx (port 8081) mounts the API **same-origin** at `/cursora/api/` and serves the widget at `/cursora/widget.js`. The cookie is first-party: `SameSite=Lax`, `HttpOnly`, `Path=/`. No CORS work needed. |
| D2  | Site identification                | Each protected `server` block sets `proxy_set_header X-Cursora-Site-Key <key>` on both the API mount and the gate. Widget also sends `X-Cursora-Site-Key` (from `data-site-key`). Origin check is skipped in MVP.     |
| D3  | Gate codes                         | `verified` → **204**. Missing/expired/unknown/other-site session, `new`, `challenge_required` → **401**. `blocked` → **403**.                                                                                         |
| D4  | Nginx on deny                      | `401` → `302` to `/cursora/challenge?next=$request_uri` (a page with the widget forced into checkbox mode). `403` → static `blocked.html` with status 403.                                                            |
| D5  | Session lifetime                   | Absolute **30 min** (`session_ttl_s=1800`), not extended on reuse. `verified` lasts until expiry.                                                                                                                     |
| D6  | Block                              | Block = state `blocked` + `expires_at = now + 10 min`. When it expires the visitor gets a new session (status never carried over).                                                                                    |
| D7  | Attempts                           | Max **3** failed route attempts per session → `blocked`. System default, not admin-editable.                                                                                                                          |
| D8  | Protected routes                   | Configured **only in Nginx** (`location /protected/`). Not stored in DB for MVP.                                                                                                                                      |
| D9  | Admin                              | **No auth**, one seeded site. Admin edits only sensitivity. Users/projects/roles are post-MVP.                                                                                                                        |
| D10 | Fingerprint / reputation           | **Dropped from MVP.** Only `webdriver` flag and UA are used. IP is stored only as an HMAC hash (`CURSORA_HMAC_SECRET`).                                                                                               |
| D11 | Initial assessment timing          | Widget calls initial assessment **3 s** after start (or on first protected-form submit, whichever is earlier).                                                                                                        |
| D12 | ML                                 | In-process `RandomForestClassifier` loaded with `joblib` from `CURSORA_ML_MODEL_PATH`. Missing file / exception → `ml_score=None`, rules only. ML is used only at stage `challenge` (see below).                      |
| D13 | Default sensitivity                | **50**.                                                                                                                                                                                                               |

## 2. Data model (one Alembic migration)

The schema already on `main` wins over the first draft of this section: **integer identity ids**
(not uuid), the table is **`decisions`** (not `risk_assessments`) and the signal column is
**`payload`**. The migration `3c1f7a9d2e54` adds only what was missing (`+`).

```text
sites            id int PK, name (+), site_key varchar unique, secret_key_hash, domain, allowed_origins,
                 sensitivity smallint NOT NULL default 50 (0..100; NULLs backfilled to 50, +), created_at
widget_sessions  id (the cookie value) PK, site_id FK, state, created_at, expires_at, rejected_signal_batches,
                 + failed_attempts int default 0, + verified_at timestamptz null,
                 + ip_hash varchar(64) null, + user_agent varchar(512) null
signal_batches   id bigint PK, session_id, site_id FK, received_at, payload JSONB, signal_count
decisions        id bigint PK, session_id, site_id FK, decision, score float, ml_score float null,
                 sensitivity, ip_prefix, created_at,
                 + stage varchar(16) (initial|checkbox|challenge, default initial),
                 + reasons JSONB default []
challenges (+)   id bigint PK, session_id FK -> widget_sessions (cascade), route JSONB, issued_at, expires_at,
                 status varchar(16)  -- pending|passed|failed
```

Seed (`pnpm api:seed`, idempotent): one site `name="Demo shop"`, `site_key="demo-site-key"`,
`domain="localhost"`, `sensitivity=50`.

## 3. API (all under `/v1`, cookie `cursora_session`, header `X-Cursora-Site-Key`)

| Method & path                                          | Body                                                 | Response                                                                                                                                    |
| ------------------------------------------------------ | ---------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------- |
| `POST /sessions`                                       | `{site_key}` (as on `main`)                          | `{state, expires_at}` (exists). Now also binds `site_id`, `ip_hash`, `user_agent`. A cookie session from another site is ignored → new one. |
| `POST /sessions/signals`                               | `{t, signals: Signal[]}` (as on `main`)              | `204`                                                                                                                                       |
| `POST /risk/assess`                                    | `{stage: "initial"\|"checkbox", signals?: Signal[]}` | `{decision: "allow"\|"challenge"\|"block", state}`                                                                                          |
| `POST /challenges`                                     | –                                                    | `{id: int, width: 320, height: 160, tolerance: 22, route: [[x,y], ...]}` (only if state is `challenge_required`, else 409)                  |
| `POST /challenges/{id}/answer`                         | `{trajectory: [{t, x, y}, ...]}`                     | `{decision, state, attempts_left}`                                                                                                          |
| `GET /gate/check`                                      | headers from Nginx                                   | `204` / `401` / `403` (D3)                                                                                                                  |
| `GET /sites` · `GET /sites/{id}` · `PATCH /sites/{id}` | `{sensitivity}`                                      | `Site {id: int, name, site_key, sensitivity}`                                                                                               |
| `GET /insights/summary?site_id=&days=7`                | –                                                    | `{total, allow, challenge, block, daily: [{date, allow, challenge, block}]}`                                                                |

`signals` in the batch = **exactly the widget `Signal` union** from `apps/widget/src/lib/signals/types.ts` (`move`, `click`, `env`), no mapping. The ML adapter for the bot generator must output the same shape.

Insights count **one row per assessment** (all stages).

## 4. Features (`packages/features`, single source of truth)

`extract_features(payload)` takes `{"signals": [...all batches of the session, ordered by t...], "request": {"user_agent", "accept_language", "requests_last_min"}}` and returns, in this order (the order is the model's column order — export it as `FEATURE_NAMES`):

```text
duration_ms        last t - first t
n_moves, n_clicks
mean_speed, max_speed, speed_cv      px/ms between consecutive moves; cv = std/mean
straightness       straight distance / path length over all moves (1.0 = perfectly straight)
direction_changes  turns > 45° per 100 moves
pause_count        gaps > 200 ms between consecutive events
mean_pause_ms
webdriver          0/1 from env signal
```

Missing data → `0.0`, never NaN.

## 5. Risk Engine

Score = clamp(sum of fired rule weights, 0, 1). `reasons` stores the ids of fired rules.

| Rule id                 | Stage               | Condition                                                                                                  | Weight |
| ----------------------- | ------------------- | ---------------------------------------------------------------------------------------------------------- | ------ |
| `webdriver`             | all                 | `webdriver == 1`                                                                                           | 0.6    |
| `bot_ua`                | all                 | UA empty or matches `headless\|bot\|crawl\|spider\|curl\|python\|selenium\|playwright\|puppeteer\|phantom` | 0.5    |
| `no_accept_language`    | all                 | header missing                                                                                             | 0.2    |
| `rate`                  | all                 | > 20 assessments from the same `ip_hash` in 60 s                                                           | 0.3    |
| `low_activity`          | all                 | `n_moves < 5`                                                                                              | 0.25   |
| `no_moves_before_click` | checkbox            | `n_moves == 0 and n_clicks > 0`                                                                            | 0.4    |
| `too_straight`          | checkbox, challenge | `n_moves >= 10 and straightness > 0.98`                                                                    | 0.3    |
| `constant_speed`        | checkbox, challenge | `n_moves >= 10 and speed_cv < 0.1`                                                                         | 0.2    |
| `too_fast_page`         | checkbox            | `duration_ms < 1000`                                                                                       | 0.3    |

With ML (stage `challenge` only): `score = 0.6 * rules + 0.4 * ml_score`. The model is trained on
CaptchaSolve30k drags in 200x200 grid units, and only the route CAPTCHA answer is measured in those units
(the `frame` path of `AssessmentService`); the checkbox's page-level signals are CSS pixels, so scoring them
would be noise. `ml_score` is stored in `decisions.ml_score`; `reasons` stays rule ids only. The model and its
`rf.json` are committed (`ml/models/`), retrained with `pnpm ml:data && pnpm ml:train`.

Sensitivity `s` → thresholds (`SensitivityMapper`):

```text
challenge_at = 0.60 * (1 - s/100)   # s=0: 0.60, s=50: 0.30, s=100: 0.0 (challenge everyone)
block_at     = 0.95 - 0.25 * s/100   # s=0: 0.95, s=50: 0.825, s=100: 0.70
decision = block if score >= block_at else challenge if score >= challenge_at else allow
# stage `challenge` (after a passed route): block_at only, so s=100 does not loop
```

Demo note: a still human on the page gets `low_activity` (0.25) → `allow` at 50, `challenge` at s ≥ 59. That is how we show sensitivity in the demo.

Session transitions: `allow` → `verified` (+`verified_at`), `challenge` → `challenge_required`, `block` → `blocked` (D6).

## 6. Route CAPTCHA

- Server generates a polyline of 4 points inside 320×160 (margin 20 px), stored in `challenges.route`, expires in 2 min.
- Widget draws the route, the visitor drags a dot from the first point to the last; the widget sends the pointer trajectory (canvas coordinates).
- **Pass** (deterministic) = starts ≤ tolerance from the first point, ends ≤ tolerance from the last, ≥ 90 % of samples within tolerance of the polyline, duration 800 ms – 20 s.
- Fail → `failed_attempts += 1`; at 3 → `blocked`; otherwise stays `challenge_required` and the widget asks for a new challenge.
- Pass → run assessment at stage `challenge` on the trajectory features. `score < block_at` → `verified`, else `blocked`.

## 7. Widget flow

```text
load → POST /sessions
  verified → hidden          blocked → blocked view
  else → start collector, flush batches every 2 s → POST /sessions/signals
       → after 3 s POST /risk/assess {stage: initial}
            allow → hidden · challenge → checkbox · block → blocked
checkbox click → POST /risk/assess {stage: checkbox, signals: <buffer>}
            allow → verified · challenge → route CAPTCHA · block → blocked
route done → POST /challenges/{id}/answer
            verified → verified view; if ?next= → location = next
            challenge_required → failed view (attempt n of 3) → new challenge
            blocked → blocked view (retry in 10 min)
```

On `/cursora/challenge` the widget starts directly in the checkbox state.
"Try another way" is hidden for the MVP.

## 8. Out of scope today

Fingerprint/reputation, auth and roles, several sites in the UI, protected routes in DB, Redis, token verification (ADR-0002), second CAPTCHA type, sequence model, retention jobs.

## 9. Tasks for the day

Contract first: **T1 must be merged in the first ~1.5 h**, then everything runs in parallel against the regenerated `api-client`.

| #   | Task                                                                                                                                                           | Owner                          | Depends on  |
| --- | -------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------ | ----------- |
| T1  | Migration + ORM models + Pydantic schemas + stub routers for all endpoints in §3, regenerate `openapi.json`/api-client, seed site                              | Oles                           | –           |
| T2  | Sessions: bind site/ip_hash/UA, `POST /sessions/signals`, session state transitions (`apply_decision`)                                                         | Oles                           | T1          |
| T3  | `extract_features` + `FEATURE_NAMES` + unit tests                                                                                                              | Vladyslav                      | –           |
| T4  | Rules, `SensitivityMapper`, `RiskEvaluator`, `AssessmentService`, `POST /risk/assess`                                                                          | Andrii                         | T1, T3      |
| T5  | Challenges: route generation, validation, attempts, endpoints                                                                                                  | Andrii → or Oles after T2      | T1, T4      |
| T6  | Gate `/gate/check` (D3)                                                                                                                                        | Oles                           | T2          |
| T7  | Tenant `GET/PATCH /sites` + insights summary                                                                                                                   | Oles / Andrii, whoever is free | T1          |
| T8  | Widget: state machine wired to API (§7), batch transport, `/cursora/challenge` mode                                                                            | Yelyzaveta                     | T1          |
| T9  | Widget: route CAPTCHA component (canvas, drag, trajectory)                                                                                                     | Yelyzaveta                     | T1          |
| T10 | Admin: sites list, sensitivity slider saves, statistics page                                                                                                   | Yelyzaveta (or anyone free)    | T1          |
| T11 | Nginx: same-origin `/cursora/` mount, site-key header, `error_page` 401/403 (D4), `blocked.html`; replace `whoami` with a tiny demo site (`/` + `/protected/`) | Yustinian                      | –           |
| T12 | Bot-generator → `Signal` adapter, train RF on human + bot data with `extract_features`, save `ml/models/rf.joblib`; `SklearnScorer` implementing `MlScorer`    | Mykola                         | T3          |
| T13 | Playwright E2E: human passes, Playwright-bot gets challenge/block, `/protected/` denied without `verified`; sensitivity 100 → challenge                        | Oleh                           | T6, T8, T11 |

Critical path: T1 → T2/T4 → T6 → T11 → T13. ML (T12) is not on it: without the model the system runs on rules.
