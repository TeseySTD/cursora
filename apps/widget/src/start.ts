import { createFlow, type WidgetMode } from "./lib/flow";
import { createSessionLink } from "./lib/session";
import { createApiTransport } from "./lib/signals";
import { mountWidget, type MountedWidget } from "./mount";

export { VERIFIED_EVENT } from "./lib/flow";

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
  /** `challenge` starts directly in the checkbox state (the gate's challenge page). */
  mode?: WidgetMode;
}

/**
 * Mounts the widget after `script` (any element in the dev harness), opens the visitor's session and shows what its decision
 * calls for, then follows the visitor's actions (`lib/flow.ts`). Resolves with the mounted
 * widget once the initial view is settled.
 */
export async function startWidget(
  script: Element,
  {
    siteKey,
    apiBaseUrl,
    now = Date.now,
    assessmentDelayMs = INITIAL_ASSESSMENT_DELAY_MS,
    mode = "default",
  }: StartOptions,
): Promise<MountedWidget> {
  // TODO(team): mount position — right after the <script> tag, or into an explicit container?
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
      // Only called after the mount, once `flow` exists.
      onCheck: (signalsSent) => void flow.check(signalsSent),
      onAnswer: (trajectory) => void flow.answer(trajectory),
      onTryAgain: () => void flow.challenge(),
      // Restores the session: the block with the minutes left, or a fresh assessment once over.
      onRetry: () => void flow.start(0),
    },
    "afterend",
  );
  const flow = createFlow({ apiBaseUrl, session, widget, now, mode });

  await flow.start(assessmentDelayMs);
  return widget;
}
