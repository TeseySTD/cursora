import { requestAssessment, viewForDecision, viewForSession } from "@/lib/decision";
import type { SessionLink } from "@/lib/session";
import type { MountedWidget } from "@/mount";
import type { WidgetView } from "@/Widget";

export interface FlowOptions {
  apiBaseUrl: string;
  session: SessionLink;
  widget: MountedWidget;
  /** The current time in ms, for the minutes left of a block. */
  now: () => number;
}

/** The widget's verification steps, each driven by the API's answer (MVP decisions, section 7). */
export interface WidgetFlow {
  /**
   * Opens the session, or restores it from the cookie, and shows what it calls for. A `verified`
   * or `blocked` session is shown from its state; any other collects signals for
   * `assessmentDelayMs`, sends what is buffered (so the assessment sees the widget's `env`
   * signal) and asks for the initial assessment.
   */
  start(assessmentDelayMs: number): Promise<void>;
  /**
   * The visitor ticked the checkbox. `signalsSent` settles once the batch with the click has
   * reached the API, so the checkbox assessment sees it (BR-14).
   */
  check(signalsSent: Promise<void>): Promise<void>;
}

const wait = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms));

/**
 * TODO(team): D11 also starts the assessment on the first protected-form submit, if that comes
 * earlier, and the widget is to send `X-Cursora-Site-Key` (D2).
 * TODO(team): fail-open or fail-closed (OQ-11). If no session or no decision can be obtained,
 * the widget stays hidden (fail-open) and logs the error; there is no request timeout.
 */
export function createFlow({ apiBaseUrl, session, widget, now }: FlowOptions): WidgetFlow {
  const show = (view: WidgetView) => widget.setView(view);

  return {
    async start(assessmentDelayMs) {
      const opened = await session.open();
      if (!opened) return;

      const restored = viewForSession(opened.state, opened.expires_at, now());
      if (restored) {
        show(restored);
        return;
      }

      await wait(assessmentDelayMs);
      await widget.flushSignals();
      try {
        const { decision } = await requestAssessment(apiBaseUrl, "initial");
        show(viewForDecision(decision));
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
            show({ state: "verified" });
            break;
          case "challenge":
            // TODO(CAPTHCA-20): issue the route challenge.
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
  };
}
