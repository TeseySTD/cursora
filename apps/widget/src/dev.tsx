// Dev harness entry (index.html). Module scripts have no document.currentScript, so mount explicitly.
import { consoleTransport } from "./lib/signals";
import { mountWidget } from "./mount";
import { startWidget } from "./start";
import type { WidgetView } from "./Widget";

// With ?siteKey=<key> (from `pnpm api:seed` or `pnpm api:create-site`), the harness runs the real
// flow against the API through the dev proxy (`pnpm dev:api` must run): session, signals,
// decision, checkbox and route challenge. Without it, it previews every state with a fake flow
// and only summarises signal batches in the console.
const siteKey = new URLSearchParams(location.search).get("siteKey");
const apiBaseUrl = new URL("/api", location.href).href;

// Sample data for previewing every state; the real values will come from the API.
const VIEWS: Record<string, WidgetView> = {
  "Security check": { state: "verifying" },
  "Quick security check": { state: "checkbox" },
  "Checking your browser": { state: "loading" },
  "One more step": {
    state: "captcha",
    challenge: {
      id: 0,
      width: 320,
      height: 160,
      tolerance: 22,
      route: [
        [30, 120],
        [110, 40],
        [200, 110],
        [290, 45],
      ],
    },
  },
  "Access restored": { state: "verified" },
  "Verification failed": { state: "failed", attempt: 2, maxAttempts: 3 },
  "Temporarily blocked": { state: "blocked", retryInMinutes: 14 },
  "Blocked by the Risk Engine": { state: "blocked", reason: "risk", retryInMinutes: 10 },
  Hidden: { state: "hidden" },
};

const slot = document.getElementById("cursora-slot");
const switcher = document.getElementById("dev-states");

if (slot && siteKey) {
  switcher?.append("Real flow against the API: remove ?siteKey to preview the states.");
  void startWidget(slot, { siteKey, apiBaseUrl });
} else if (slot) {
  let pendingTransition: ReturnType<typeof setTimeout> | undefined;

  const show = (view: WidgetView) => {
    clearTimeout(pendingTransition);
    widget.setView(view);
    for (const button of switcher?.querySelectorAll("button") ?? []) {
      button.setAttribute("aria-pressed", String(VIEWS[button.textContent] === view));
    }
  };

  const showAfter = (view: WidgetView, delayMs: number) => {
    clearTimeout(pendingTransition);
    pendingTransition = setTimeout(() => show(view), delayMs);
  };

  // Fake flow standing in for the API: on page load "Security check" while signals are collected,
  // then the checkbox; checkbox or route -> loading -> verified; try again -> route;
  // retry -> checkbox.
  const widget = mountWidget(slot, {
    siteKey: "dev-site-key",
    view: VIEWS["Security check"],
    signalTransport: consoleTransport,
    onCheck: () => {
      show(VIEWS["Checking your browser"]!);
      showAfter(VIEWS["Access restored"]!, 1500);
    },
    onAnswer: () => {
      show(VIEWS["Checking your browser"]!);
      showAfter(VIEWS["Access restored"]!, 1500);
    },
    onTryAgain: () => show(VIEWS["One more step"]!),
    onRetry: () => show(VIEWS["Quick security check"]!),
    onTryAnotherWay: () => console.debug("[cursora dev] try another way"),
    onContactSupport: () => console.debug("[cursora dev] contact support"),
  });

  // The widget makes the rest of the page inert while it is modal (failed, blocked); keep the
  // dev switcher usable so the states can still be switched.
  if (switcher) {
    new MutationObserver(() => switcher.removeAttribute("inert")).observe(switcher, {
      attributes: true,
      attributeFilter: ["inert"],
    });
  }

  for (const [label, view] of Object.entries(VIEWS)) {
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = label;
    button.addEventListener("click", () => show(view));
    switcher?.append(button);
  }
  show(VIEWS["Security check"]!);
  showAfter(VIEWS["Quick security check"]!, 3000);
}
