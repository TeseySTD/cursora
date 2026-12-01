# Architecture

```mermaid
flowchart LR
  subgraph Browser
    W["Widget (widget.js, Shadow DOM)"]
    A[Admin SPA]
  end
  subgraph Site ["Customer site"]
    O[Customer backend]
  end
  subgraph API ["Cursora API (FastAPI)"]
    S[sessions]
    R["risk: RiskEvaluator + rules"]
    T[tenant]
    I[insights]
    G["gate (legacy)"]
  end
  F[[cursora-features]]
  ML["ml (scikit-learn training)"]
  DB[(PostgreSQL)]

  W -- signals --> S
  W -- "assess" --> R
  W -- "form + token" --> O
  O -- "verify token (secret key)" --> API
  A -- settings / stats --> T & I
  S --> F --> R
  R -. optional ml_score .-> ML
  ML --> F
  T & S & I --> DB
```

- **Widget**: embedded with `<script src=".../widget.js" data-site-key="...">`. It renders
  in a Shadow DOM so host-page CSS can't affect it, collects signals, shows a challenge
  when one is needed and, after a pass, puts a short-lived verification token into the
  host page's form.
- **Customer backend**: sends the token with the site's secret key to the Cursora verify
  API and accepts the protected action only if the token is valid; each token is accepted
  once ([ADR 0002](adr/0002-token-verification-integration.md)). Which module issues and
  verifies tokens is still `TODO(team)`.
- **Nginx**: only a reverse proxy for Cursora's own services (admin, `widget.js`, `/api/`).
  It holds no business logic. The `gate` module and the sample site's `auth_request`
  config are left from the earlier design and are replaced by token verification.
- **API**: a modular monolith, one module per bounded context (`tenant`, `sessions`, `risk`,
  `gate`, `insights`). `RiskEvaluator` is pure and deterministic. It combines rules, the
  site's sensitivity (0вЂ“100) and an optional ML score into allow / challenge / block.
- **cursora-features**: a single feature-extraction implementation used for both serving
  (api) and training (ml).
- **Admin**: sites (domain, allowed origins, keys), one sensitivity value per site and
  aggregate statistics.
- **PostgreSQL**: the only datastore (JSONB for flexible signal data). No Redis.

## Data model

| Table             | Module   | Holds                                                                                                                                                                                                   |
| ----------------- | -------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `sites`           | tenant   | Domain, allowed origins, unique public site key, SHA-256 hash of the secret key (the secret itself is shown once), sensitivity 0вЂ“100.                                                                 |
| `widget_sessions` | sessions | The session id from the HttpOnly cookie, its site, state (`new` / `challenge_required` / `verified` / `blocked`), `expires_at`, the keyed hash of the client IP (never the address) and the User-Agent. |
| `signal_batches`  | sessions | One widget batch of behavioural signals as JSONB, with its session id and site.                                                                                                                         |
| `decisions`       | risk     | One Risk Engine assessment: decision, score, optional ML score, the sensitivity in force and the client's /24 or /48 prefix, never the full IP.                                                         |

The widget sends its site key when it opens a session, and every session belongs to that one
site.

## Signal ingestion

The widget sends a batch of signals every 2 s while there are new ones, when 100 are buffered,
when the visitor ticks the checkbox and when the page is hidden, to
`POST /v1/sessions/signals`. The browser attaches the session cookie. Each batch carries the time
on page (`t`) and a list of `move`, `click` and coarse `env` signals; the API accepts nothing
else, so typed text, form values and fingerprint attributes cannot reach the database. The API
checks, in this order:

1. a live session in the cookie, or `401`: the widget opens a new session and drops the batch;
2. the batch rate of the session, or `429` with `Retry-After`;
3. the body size, read no further than the limit, or `413`;
4. the shape, or `422`; then the number of signals, or `413`.

A stored batch gets `204`. Rejections for size or rate are counted in
`widget_sessions.rejected_signal_batches`, a request signal for the Risk Engine. The limits are
settings (`CURSORA_SIGNAL_*` in `.env.example`) with placeholder values until the team decides
them. `signal_batches` and `decisions` keep `session_id` as a plain column without a foreign key,
so they stay grouped after the session row is deleted (BR-44 in
[project-context.md](project-context.md)). Deleting a site deletes all its rows. The retention
clean-up and the admin API for sites are still to come; for local development,
`pnpm api:create-site --domain localhost` registers a site and prints its keys.

## Client IP

The API takes the client IP from the TCP peer. Only when the peer is listed in
`CURSORA_TRUSTED_PROXIES` does it use `X-Forwarded-For`, and then the rightmost entry that is not
itself a trusted proxy, i.e. the address that proxy appended; entries the client wrote are
ignored. In Docker Compose only Cursora's Nginx, at a fixed address, is trusted. Routers read the
address with `core/client_ip.client_ip(request)` and pass it to services. Sessions keep only its
HMAC (`hash_ip`, key `CURSORA_HMAC_SECRET`), and assessments its /24 or /48 prefix.

## Risk Engine

The rules, weights, thresholds and transitions are decided in
[mvp-decisions.md](mvp-decisions.md), section 5. The widget calls `POST /v1/risk/assess` with the
session cookie and `{stage}`: `initial` 3 s after it starts, `checkbox` with its buffered signals
when the visitor ticks the checkbox. `AssessmentService` gathers the inputs through the sessions
and tenant services (User-Agent and `Accept-Language` of the request, assessments from the same
IP hash in the last minute, the widget's `webdriver` flag, the session's behavioural features)
and hands them to the pure `RiskEvaluator`:

1. Each rule in `risk/rules/` that applies at the stage and fires adds its weight; the score is
   the sum clamped to [0, 1]. At the route CAPTCHA stage (`challenge`) the ML score of the committed
   random forest (`risk/ml_sklearn.py`) is mixed in as `0.6 * rules + 0.4 * ml`; it is stored in
   `decisions.ml_score`, and without a model the rules decide alone.
2. The site's sensitivity sets `challenge_at = 0.60 - 0.40 * s/100` and
   `block_at = 0.95 - 0.25 * s/100`; a higher sensitivity is never more lenient.
3. A `challenge_required` session is never let through by a new initial assessment (a reload);
   the checkbox and the CAPTCHA move it on.

Every assessment is stored in `decisions` with its stage, the ids of the fired rules
(`reasons`), the sensitivity in force and the client's /24 or /48 prefix. The response is only
`{decision, state}`, never the score, the rules or the session id; no live session gives `401`
and nothing is assessed. The model is loaded once at startup from `CURSORA_ML_MODEL_PATH`; a missing or
incompatible model (another scikit-learn version, other feature names) is logged and the API goes
on with rules only.

| Session state        | Assessment request does                                                                                |
| -------------------- | ------------------------------------------------------------------------------------------------------ |
| `new`                | Assess and record; `allow` в†’ `verified`, `challenge` в†’ `challenge_required`, `block` в†’ `blocked` |
| `challenge_required` | Assess and record again; at `initial` never better than `challenge`                                    |
| `verified`           | Answer `allow` from the state, no new assessment                                                       |
| `blocked`            | Answer `block` from the state, no new assessment                                                       |

A block moves `expires_at` to 10 minutes after the assessment and sets the cookie again to expire
with it, so when it ends the next page load simply gets a new session. It applies to the session
only, never to the IP. The state change is a conditional `UPDATE` on the state the request saw,
so a parallel request can never turn `blocked` back into another state. The widget shows nothing
on `allow`, the checkbox on `challenge` and a temporary-block message with the minutes left on
`block`; a restored `verified` or `blocked` session is shown from its state. If the decision
cannot be obtained, the widget stays hidden (OQ-11).

Open decisions (status codes, signals, rules, thresholds) are marked `TODO(team)` in the code.

## Run the demo

`docker compose -f infra/compose/compose.yml up --build` starts everything; the api applies the
migrations and the idempotent demo-site seed (`demo-site-key`) on start. The demo shop is
http://localhost:8081/ (`infra/demo-site`), Nginx mounts the API and the widget same-origin under
`/cursora/` and gates `/protected/` ([MVP decisions](mvp-decisions.md) D1-D4, D8). In a browser:
open `/protected/`, you are sent to `/cursora/challenge?next=/protected/`, the widget fires the
`cursora:verified` event once the session is verified and the page moves on to `next`.

Checking it by hand (`J` is a cookie jar):

```sh
curl -i localhost:8081/                          # 200, contains the widget <script data-site-key=...>
curl -i localhost:8081/protected/                # 302 -> /cursora/challenge?next=/protected/
curl -i -c J -X POST -H 'Content-Type: application/json' -d '{"site_key":"demo-site-key"}'   localhost:8081/cursora/api/v1/sessions         # 201 + Set-Cookie: cursora_session=...
curl -i -b J localhost:8081/protected/           # still 302: the session is `new`
SID=$(awk '/cursora_session/ {print $7}' J)
PSQL="docker compose -f infra/compose/compose.yml exec -T postgres psql -U cursora -d cursora"
$PSQL -c "update widget_sessions set state='verified' where id='$SID'"
curl -i -b J localhost:8081/protected/           # 200, "Secret page"
$PSQL -c "update widget_sessions set state='blocked' where id='$SID'"
curl -i -b J localhost:8081/protected/           # 403, the static blocked page
docker compose -f infra/compose/compose.yml exec nginx nginx -t
```

The demo runs over plain http, so compose sets `CURSORA_SESSION_COOKIE_SECURE=false` (override
both cookie variables behind https). The challenge page shows the widget like any other page:
starting it directly in the checkbox state is part of the widget state machine (T8).
