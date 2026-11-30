import { requestAssessment, viewForDecision, viewForSession } from "./lib/decision";
import { createSessionLink } from "./lib/session";
import { createApiTransport } from "./lib/signals";
import { mountWidget, type MountedWidget } from "./mount";

/** The initial assessment runs 3 s after the widget starts (MVP decisions D11). */
export const INITIAL_ASSESSMENT_DELAY_MS = 3000;

export interface StartOptions {
  siteKey: string;
  /** The Cursora API, e.g. https://cursora.example/api. */
  apiBaseUrl: string;
  /** The current time in ms, for the minutes left of a block. */
  now?: () => number;
  /** How long to collect signals before the initial assessment. */
  assessmentDelayMs?: number;
}

/** Fired on `window` once the visitor's session is verified, so the host page can move on. */
export const VERIFIED_EVENT = "cursora:verified";

const announceVerified = () => window.dispatchEvent(new CustomEvent(VERIFIED_EVENT));

const wait = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms));

/**
 * Mounts the widget after `script`, opens the visitor's session and shows what its decision
 * calls for (MVP decisions, section 7). Resolves with the mounted widget once the view is
 * settled.
 *
 * A `verified` or `blocked` session restored from the cookie is shown from its state. Any other
 * session collects signals for a few seconds, sends what is buffered (so the assessment sees the
 * widget's `env` signal) and asks for the initial assessment.
 *
 * TODO(team): D11 also starts the assessment on the first protected-form submit, if that comes
 * earlier, and the widget is to send `X-Cursora-Site-Key` (D2); both belong to the widget state
 * machine (T8). The checkbox click (stage `checkbox`) is T8 as well.
 * TODO(team): fail-open or fail-closed (OQ-11). If no session or no decision can be obtained,
 * the widget stays hidden (fail-open) and logs the error; there is no request timeout.
 */
export async function startWidget(
  script: HTMLScriptElement,
  {
    siteKey,
    apiBaseUrl,
    now = Date.now,
    assessmentDelayMs = INITIAL_ASSESSMENT_DELAY_MS,
  }: StartOptions,
): Promise<MountedWidget> {
  // TODO(team): mount position вЂ” right after the <script> tag, or into an explicit container?
  // One session request at a time, shared with the signal transport: batches wait for it, a
  // batch rejected for a lost session (401) opens a new one instead of being retried
  // (CAPTHCA-17 AC4), and an unknown site key stops collection for good.
  const session = createSessionLink(apiBaseUrl, siteKey, {
    onUnknownSite: () => widget.stopSignals(),
  });
  const widget = mountWidget(
    script,
    {
      siteKey,
      view: { state: "hidden" },
      signalTransport: createApiTransport(apiBaseUrl, session),
    },
    "afterend",
  );

  const opened = await session.open();
  if (!opened) return widget;

  const restored = viewForSession(opened.state, opened.expires_at, now());
  if (restored) {
    widget.setView(restored);
    if (opened.state === "verified") announceVerified();
    return widget;
  }

  await wait(assessmentDelayMs);
  await widget.flushSignals();
  try {
    const { decision } = await requestAssessment(apiBaseUrl, "initial");
    widget.setView(viewForDecision(decision));
    if (decision === "allow") announceVerified();
  } catch (error) {
    console.error("[cursora] could not get a decision", error);
  }
  return widget;
}
