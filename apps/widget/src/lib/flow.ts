import type { AnswerResponse, TrajectoryPoint } from "@cursora/api-client";

import { answerChallenge, ChallengeGoneError, issueChallenge } from "@/lib/challenge";
import {
  BLOCK_MINUTES,
  MAX_ATTEMPTS,
  requestAssessment,
  viewForDecision,
  viewForSession,
} from "@/lib/decision";
import type { SessionLink } from "@/lib/session";
import type { MountedWidget } from "@/mount";
import type { WidgetView } from "@/Widget";

export interface FlowOptions {
  apiBaseUrl: string;
  session: SessionLink;
  widget: MountedWidget;
  /** The current time in ms, for the minutes left of a block. */
  now: () => number;
  /**
   * `challenge` is the gate's challenge page: no initial assessment, the checkbox is shown at once
   * (MVP decisions, section 7).
   */
  mode?: WidgetMode;
}

export type WidgetMode = "default" | "challenge";

/** The widget's verification steps, each driven by the API's answer (MVP decisions, section 7). */
export interface WidgetFlow {
  /**
   * Opens the session, or restores it from the cookie, and shows what it calls for. A `verified`
   * or `blocked` session is shown from its state; any other collects signals for
   * `assessmentDelayMs`, sends what is buffered (so the assessment sees the widget's `env`
   * signal) and asks for the initial assessment. In `challenge` mode it shows the checkbox
   * instead, without the delay or the assessment.
   */
  start(assessmentDelayMs: number): Promise<void>;
  /**
   * The visitor ticked the checkbox. `signalsSent` settles once the batch with the click has
   * reached the API, so the checkbox assessment sees it (BR-14).
   */
  check(signalsSent: Promise<void>): Promise<void>;
  /** Shows a new route to follow; also the "Try again" after a failed answer. */
  challenge(): Promise<void>;
  /** The visitor dragged the dot along the current route. */
  answer(trajectory: TrajectoryPoint[]): Promise<void>;
}

/**
 * Fired on `window` once the visitor's session is verified, so the host page can move on: on an
 * initial `allow`, for a verified session restored from the cookie, and after a passed checkbox or
 * route challenge.
 */
export const VERIFIED_EVENT = "cursora:verified";

const announceVerified = () => window.dispatchEvent(new CustomEvent(VERIFIED_EVENT));

/** How long the "verified" confirmation stays on screen before the widget hides itself. */
export const VERIFIED_VISIBLE_MS = 1500;

const wait = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms));

/**
 * TODO(team): OQ-19 leaves open when the initial assessment runs (page load or protected action)
 * and what the checkbox click itself decides (the post-checkbox assessment here, DA-9).
 * TODO(team): ADR 0002: a pass (allow, checkbox or route) must put a verification token into the
 * protected form; the API issues no token yet.
 * TODO(team): D11 also starts the assessment on the first protected-form submit, if that comes
 * earlier, and the widget is to send `X-Cursora-Site-Key` (D2).
 * TODO(team): fail-open or fail-closed (OQ-11). If no session or no decision can be obtained,
 * the widget stays hidden (fail-open) and logs the error; there is no request timeout.
 */
export function createFlow({
  apiBaseUrl,
  session,
  widget,
  now,
  mode = "default",
}: FlowOptions): WidgetFlow {
  let hideTimer: ReturnType<typeof setTimeout> | undefined;
  const show = (view: WidgetView) => {
    // Any newer view replaces a pending auto-hide of the confirmation.
    clearTimeout(hideTimer);
    widget.setView(view);
  };
  // The confirmation after a visitor's own action: shown briefly, then it gets out of the way.
  const showVerified = () => {
    show({ state: "verified" });
    hideTimer = setTimeout(() => widget.setView({ state: "hidden" }), VERIFIED_VISIBLE_MS);
  };
  let challengeId: number | undefined;

  const flow: WidgetFlow = {
    async start(assessmentDelayMs) {
      const opened = await session.open();
      if (!opened) return;

      const restored = viewForSession(opened.state, opened.expires_at, now());
      if (restored) {
        show(restored);
        if (opened.state === "verified") announceVerified();
        return;
      }

      if (mode === "challenge") {
        show({ state: "checkbox" });
        return;
      }

      await wait(assessmentDelayMs);
      await widget.flushSignals();
      try {
        const { decision } = await requestAssessment(apiBaseUrl, "initial");
        show(viewForDecision(decision));
        if (decision === "allow") announceVerified();
      } catch (error) {
        console.error("[cursora] could not get a decision", error);
      }
    },

    async check(signalsSent) {
      show({ state: "loading" });
      await signalsSent;
      try {
        const { decision } = await requestAssessment(apiBaseUrl, "checkbox");
        switch (decision) {
          case "allow":
            // The visitor acted, so confirm it instead of vanishing as on an initial allow.
            showVerified();
            announceVerified();
            break;
          case "challenge":
            await flow.challenge();
            break;
          case "block":
            show(viewForDecision(decision));
            break;
        }
      } catch (error) {
        console.error("[cursora] could not get a decision", error);
        show({ state: "hidden" });
      }
    },

    async challenge() {
      show({ state: "loading" });
      try {
        const challenge = await issueChallenge(apiBaseUrl);
        challengeId = challenge.id;
        show({ state: "captcha", challenge });
      } catch (error) {
        console.error("[cursora] could not get a challenge", error);
        show({ state: "hidden" });
      }
    },

    async answer(trajectory) {
      if (challengeId === undefined) return;
      show({ state: "loading" });
      try {
        const answer = await answerChallenge(apiBaseUrl, challengeId, trajectory);
        if (answer.decision === "allow") {
          showVerified();
          announceVerified();
        } else {
          show(viewForAnswer(answer));
        }
      } catch (error) {
        // The route expired (2 minutes) or was replaced: give the visitor a new one.
        if (error instanceof ChallengeGoneError) return flow.challenge();
        console.error("[cursora] could not check the answer", error);
        show({ state: "hidden" });
      }
    },
  };
  return flow;
}

/**
 * What the visitor sees after an answer: confirmation on `allow`, the failed answer with the
 * attempts used on `challenge` (a route followed but still suspicious gets another attempt too,
 * BR-18), and on `block` the block for used-up attempts or, with attempts left, the Risk Engine's.
 */
export function viewForAnswer({ decision, attempts_left }: AnswerResponse): WidgetView {
  switch (decision) {
    case "allow":
      return { state: "verified" };
    case "challenge":
      return { state: "failed", attempt: MAX_ATTEMPTS - attempts_left, maxAttempts: MAX_ATTEMPTS };
    case "block":
      return {
        state: "blocked",
        reason: attempts_left === 0 ? "attempts" : "risk",
        retryInMinutes: BLOCK_MINUTES,
      };
  }
}
