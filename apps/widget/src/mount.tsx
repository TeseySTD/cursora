import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import { PortalContainerProvider } from "@/lib/portal";
import { noopTransport, startSignals, type SignalTransport } from "@/lib/signals";
import styles from "@/styles.css?inline";
import { Widget, type WidgetActions, type WidgetView } from "@/Widget";

export const HOST_TAG = "cursora-widget";

export interface MountOptions extends Omit<WidgetActions, "onCheck"> {
  /**
   * The checkbox was ticked. `signalsSent` settles once the batch with the click has reached the
   * API (it never rejects).
   */
  onCheck?: (signalsSent: Promise<void>) => void;
  siteKey: string;
  /** What to show first. TODO(team): initial view once the API drives it. */
  view?: WidgetView;
  /** Where signal batches go. Defaults to a no-op; `main.tsx` sends them to the API. */
  signalTransport?: SignalTransport;
}

export interface MountedWidget {
  host: HTMLElement;
  shadowRoot: ShadowRoot;
  setView: (view: WidgetView) => void;
  /** Sends the buffered signals now; settles once the API answered, never rejects. */
  flushSignals: () => Promise<void>;
  /** Stops signal collection for good, e.g. when the API does not know the site key. */
  stopSignals: () => void;
  unmount: () => void;
}

/**
 * Mounts the widget into its own Shadow DOM root next to `anchor`.
 *
 * Isolation: the compiled Tailwind CSS is injected into the shadow root only
 * (never into document.head), and portals (popovers, tooltips) render into a
 * container inside the same shadow root so they stay styled and isolated.
 *
 * Behavioural signals are collected from the whole page for as long as the widget is mounted.
 */
export function mountWidget(
  anchor: Element,
  {
    siteKey,
    view = { state: "checkbox" },
    signalTransport = noopTransport,
    onCheck,
    ...actions
  }: MountOptions,
  position: InsertPosition = "beforeend",
): MountedWidget {
  // Outside React: collection starts on page load and lasts as long as the mount, whatever the
  // widget renders.
  const signals = startSignals(anchor.ownerDocument, signalTransport);

  // A custom tag name so generic host selectors (div, span, ...) do not hit the host element.
  const host = document.createElement(HOST_TAG);
  anchor.insertAdjacentElement(position, host);

  // TODO(team): "open" eases debugging/testing; decide whether production uses "closed".
  const shadowRoot = host.attachShadow({ mode: "open" });

  const style = document.createElement("style");
  style.textContent = styles;
  const appContainer = document.createElement("div");
  const portalContainer = document.createElement("div");
  portalContainer.dataset.cursoraPortal = "";
  shadowRoot.append(style, appContainer, portalContainer);

  const root = createRoot(appContainer);
  const render = (current: WidgetView) =>
    root.render(
      <StrictMode>
        <PortalContainerProvider value={portalContainer}>
          <Widget
            siteKey={siteKey}
            view={current}
            {...actions}
            onCheck={() => {
              // The checkbox click sends the accumulated signals right away (BR-14). The click
              // itself is already buffered: the collector listens in the capture phase.
              const signalsSent = signals.flush();
              onCheck?.(signalsSent);
            }}
          />
        </PortalContainerProvider>
      </StrictMode>,
    );
  render(view);

  return {
    host,
    shadowRoot,
    setView: render,
    flushSignals: signals.flush,
    stopSignals: signals.stop,
    unmount: () => {
      signals.stop();
      root.unmount();
      host.remove();
    },
  };
}
