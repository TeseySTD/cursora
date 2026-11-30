import { requestDecision, viewForDecision, viewForSession } from "./lib/decision";
import { createSessionLink } from "./lib/session";
import { createApiTransport } from "./lib/signals";
import { mountWidget, type MountedWidget } from "./mount";

export interface StartOptions {
  siteKey: string;
  /** The Cursora API, e.g. https://cursora.example/api. */
  apiBaseUrl: string;
  /** The current time in ms, for the minutes left of a block. */
  now?: () => number;
}

/**
 * Mounts the widget after `script`, opens the visitor's session and shows what its decision
 * calls for. Resolves with the mounted widget once the view is settled.
 *
 * A new session first sends the signals buffered so far, so the assessment sees the widget's
 * `env` signal, then asks for the decision. A session restored from the cookie already has one:
 * its state decides the view without a new request.
 *
 * TODO(team): when the assessment runs (OQ-19). v0 asks right after the page loads; asking just
 * before the protected action would see more behaviour.
 * TODO(team): fail-open or fail-closed (OQ-11). If no session or no decision can be obtained,
 * the widget stays hidden (fail-open) and logs the error; there is no request timeout.
 */
export async function startWidget(
  script: HTMLScriptElement,
  { siteKey, apiBaseUrl, now = Date.now }: StartOptions,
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
    },
    "afterend",
  );

  const opened = await session.open();
  if (!opened) return widget;

  const restored = viewForSession(opened.state, opened.expires_at, now());
  if (restored) {
    widget.setView(restored);
    return widget;
  }

  await widget.flushSignals();
  try {
    const { decision, expires_at } = await requestDecision(apiBaseUrl);
    widget.setView(viewForDecision(decision, expires_at, now()));
  } catch (error) {
    console.error("[cursora] could not get a decision", error);
  }
  return widget;
}
