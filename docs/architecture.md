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
  W -- "decision request" --> R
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
  site's sensitivity (0–100) and an optional ML score into allow / challenge / block.
- **cursora-features**: a single feature-extraction implementation used for both serving
  (api) and training (ml).
- **Admin**: sites (domain, allowed origins, keys), one sensitivity value per site and
  aggregate statistics.
- **PostgreSQL**: the only datastore (JSONB for flexible signal data). No Redis.

## Data model

| Table             | Module   | Holds                                                                                                                                                                         |
| ----------------- | -------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `sites`           | tenant   | Domain, allowed origins, unique public site key, SHA-256 hash of the secret key (the secret itself is shown once), sensitivity 0–100.                                         |
| `widget_sessions` | sessions | The session id from the HttpOnly cookie, its site, state (`new` / `challenge_required` / `verified` / `blocked`), `expires_at` and the client IP (its only full copy, BR-44). |
| `signal_batches`  | sessions | One widget batch of behavioural signals as JSONB, with its session id and site.                                                                                               |
| `decisions`       | risk     | One Risk Engine assessment: decision, score, optional ML score, the sensitivity in force and the client's /24 or /48 prefix, never the full IP.                               |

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
address with `core/client_ip.client_ip(request)` and pass it to services.

## Risk Engine

`RiskService.assess` gathers the inputs of one assessment (the request's User-Agent and header
names, new sessions from the client IP and its /24, the widget's `webdriver` flag, rejected
signal batches, the session state) through the sessions and tenant services, and hands them to
the pure `RiskEvaluator`:

1. Each rule in `risk/rules/` returns a hit with a score in [0, 1] and, where the team decided
   the outcome, a floor: more than 4 new sessions from one IP in a minute or more than 100 from
   one /24 in 5 minutes (at least `challenge`, BR-19, limits in `CURSORA_RISK_*`), a
   `challenge_required` session (at least `challenge`) and 5 failed attempts (`block`, BR-18).
2. The hit scores and the optional ML score combine by noisy-OR, `1 - Π(1 - s)`, so several weak
   signs add up and the score stays in [0, 1].
3. The site's sensitivity (0–100, default 50 when unset) sets two thresholds that both fall as it
   rises: below the challenge threshold `allow`, from it `challenge`, from the block threshold
   `block`. The strictest floor among the hits then raises the decision.

No ML score is passed yet. Every assessment is stored in `decisions` with the sensitivity in force
and the /24 or /48 prefix of the client IP. Rule weights, the User-Agent and header lists and the
sensitivity mapping are placeholders marked `TODO(team)` (OQ-15, OQ-16, OQ-17, OQ-21).

## Decision request

When a page with the widget loads and the session is `new`, the widget sends the signals it has
buffered (including `env`) and then calls `POST /v1/risk/decision` with the session cookie and
no body. The API answers `401` without a live session, assessing nothing; otherwise it returns
only the decision, the session state and `expires_at`, never the score, the rules or the session
id. Session states follow the decision:

| Session state        | Decision request does                                                                            |
| -------------------- | ------------------------------------------------------------------------------------------------ |
| `new`                | Assess and record; `allow` → `verified`, `challenge` → `challenge_required`, `block` → `blocked` |
| `challenge_required` | Assess and record again; never better than `challenge`, so it stays or becomes `blocked`         |
| `verified`           | Answer `allow` from the state, no new assessment                                                 |
| `blocked`            | Answer `block` from the state, no new assessment                                                 |

A block moves `expires_at` to 15 minutes after the decision and sets the cookie again to expire
with it, so when it ends the next page load simply gets a new session. It applies to the session
only, never to the IP (BR-19). The state change is a conditional `UPDATE` on the state the
request saw, so a parallel request can never turn `blocked` back into another state.

The widget shows nothing on `allow`, the checkbox on `challenge` and a temporary-block message
with the minutes left on `block`. A session restored from the cookie is shown from its state
without a new request. If the decision cannot be obtained, the widget stays hidden. The
decision-to-state mapping (OQ-18), the page-load timing (OQ-19), whether `verified` is ever
re-assessed (OQ-10) and fail-open (OQ-11) are still `TODO(team)`.

Open decisions (status codes, signals, rules, thresholds) are marked `TODO(team)` in the code.
