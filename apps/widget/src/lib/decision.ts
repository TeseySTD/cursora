import {
  riskAssess,
  type AssessRequest,
  type AssessResponse,
  type Decision,
  type SessionState,
} from "@cursora/api-client";

import type { WidgetView } from "@/Widget";

/**
 * A block lasts 10 minutes (MVP decisions D6), as the API's BLOCK_DURATION does.
 * TODO(team): BR-19 (2026-11-02) sets 15 minutes for every block; change the API first, then this.
 */
export const BLOCK_MINUTES = 10;
/**
 * Failed CAPTCHA answers before the session is blocked (MVP decisions D7). The API sends only the
 * attempts left, so the widget needs the total for "Attempt 2 of 3".
 */
// TODO(team): BR-18 (2026-11-02) sets 5 attempts while the API's MAX_ATTEMPTS is 3; change the
// API first, then this, so the count shown matches the block.
export const MAX_ATTEMPTS = 3;

/**
 * Asks the API to assess the session in the cookie at `stage`; at the checkbox the buffered
 * signals go with it.
 *
 * Throws on any answer but 2xx (401: no live session) and on network errors; the caller decides
 * what the visitor sees then.
 */
export async function requestAssessment(
  apiBaseUrl: string,
  stage: AssessRequest["stage"],
  signals?: AssessRequest["signals"],
): Promise<AssessResponse> {
  const { data, response } = await riskAssess({
    baseUrl: apiBaseUrl,
    body: signals ? { stage, signals } : { stage },
    credentials: "include",
  });
  if (data) return data;
  // Undefined when the request never got an answer (network error).
  const status = (response as Response | undefined)?.status;
  throw new Error(`could not get a decision (${status ?? "network error"})`);
}

const MINUTE_MS = 60_000;

/** Whole minutes until `expiresAt`, rounded up and at least 1, for the block message. */
export function minutesUntil(expiresAt: string, now: number): number {
  return Math.max(1, Math.ceil((Date.parse(expiresAt) - now) / MINUTE_MS));
}

/**
 * What the visitor sees for a fresh decision: nothing on `allow` (no friction, NFR-1), the
 * checkbox on `challenge`, the temporary-block message on `block`.
 */
export function viewForDecision(decision: Decision): WidgetView {
  switch (decision) {
    case "allow":
      return { state: "hidden" };
    case "challenge":
      return { state: "checkbox" };
    case "block":
      return { state: "blocked", reason: "risk", retryInMinutes: BLOCK_MINUTES };
  }
}

/**
 * What the visitor sees for a session restored from the cookie that needs no assessment
 * (MVP decisions, section 7): nothing when `verified`, the block with the minutes left when
 * `blocked`. Undefined for `new` and `challenge_required`, which are assessed again.
 */
export function viewForSession(
  state: SessionState,
  expiresAt: string,
  now: number,
): WidgetView | undefined {
  switch (state) {
    case "verified":
      return { state: "hidden" };
    case "blocked":
      return { state: "blocked", reason: "risk", retryInMinutes: minutesUntil(expiresAt, now) };
    case "new":
    case "challenge_required":
      return undefined;
  }
}
