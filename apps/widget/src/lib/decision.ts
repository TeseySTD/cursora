import {
  riskRequestDecision,
  type Decision,
  type DecisionResponse,
  type SessionState,
} from "@cursora/api-client";

import type { WidgetView } from "@/Widget";

/**
 * Asks the API for the Risk Engine's decision on the session in the cookie.
 *
 * Throws on any answer but 2xx (401: no live session) and on network errors; the caller decides
 * what the visitor sees then.
 */
export async function requestDecision(apiBaseUrl: string): Promise<DecisionResponse> {
  const { data, response } = await riskRequestDecision({
    baseUrl: apiBaseUrl,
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
 * What the visitor sees for a decision: nothing on `allow` (no friction, NFR-1), the checkbox on
 * `challenge`, a temporary-block message with the minutes left on `block`.
 */
export function viewForDecision(decision: Decision, expiresAt: string, now: number): WidgetView {
  switch (decision) {
    case "allow":
      return { state: "hidden" };
    case "challenge":
      return { state: "checkbox" };
    case "block":
      return { state: "blocked", reason: "risk", retryInMinutes: minutesUntil(expiresAt, now) };
  }
}

/**
 * What the visitor sees for a session restored from the cookie, which already has a decision.
 * Undefined for a `new` session: it still needs one.
 */
export function viewForSession(
  state: SessionState,
  expiresAt: string,
  now: number,
): WidgetView | undefined {
  switch (state) {
    case "new":
      return undefined;
    case "verified":
      return viewForDecision("allow", expiresAt, now);
    case "challenge_required":
      return viewForDecision("challenge", expiresAt, now);
    case "blocked":
      return viewForDecision("block", expiresAt, now);
  }
}
