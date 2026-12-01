import type { ChallengeResponse, TrajectoryPoint } from "@cursora/api-client";
import { useRef } from "react";

import { CARD_TITLE_ID } from "@/components/card";
import { RouteChallengeState } from "@/components/route-challenge";
import {
  BlockedState,
  CheckboxState,
  FailedState,
  LoadingState,
  VerifiedState,
  VerifyingState,
} from "@/components/states";
import { useModal } from "@/lib/modal";

/**
 * Why a session is blocked: the Risk Engine's `block` decision, or used-up CAPTCHA attempts.
 * Both apply to the session only, never to the IP (MVP decisions D6, D7).
 */
export type BlockReason = "risk" | "attempts";

/**
 * What the widget shows. "hidden" is the `allow` decision: the visitor sees nothing.
 *
 * Every view follows the API's answers: the decision, the restored session state or the result of
 * the checkbox (`lib/flow.ts`).
 */
export type WidgetView =
  | { state: "hidden" }
  | { state: "verifying" }
  | { state: "checkbox" }
  | { state: "loading" }
  | { state: "captcha"; challenge: ChallengeResponse }
  | { state: "verified" }
  | { state: "failed"; attempt: number; maxAttempts: number }
  | { state: "blocked"; retryInMinutes: number; reason?: BlockReason };

/** Visitor actions the widget reports. */
export interface WidgetActions {
  onCheck?: () => void;
  /** The visitor finished dragging along the route: their trajectory, for the server to check. */
  onAnswer?: (trajectory: TrajectoryPoint[]) => void;
  onTryAgain?: () => void;
  onTryAnotherWay?: () => void;
  onRetry?: () => void;
  onContactSupport?: () => void;
}

export interface WidgetProps extends WidgetActions {
  siteKey: string;
  view: WidgetView;
}

export function Widget({ siteKey, view, ...actions }: WidgetProps) {
  const dialogRef = useRef<HTMLDivElement>(null);
  // A failed answer or a block dims the page around the widget. The backdrop is a sibling of the
  // card, not inside it: the card's backdrop-filter would make it the containing block of `fixed`.
  const dimmed = view.state === "failed" || view.state === "blocked";
  // The backdrop blocks the mouse; the widget is then modal so keyboard and screen readers
  // cannot reach the page underneath either.
  useModal(dialogRef, dimmed);

  if (view.state === "hidden") return null;

  // Every state is centred on the page. Only the modal states (page dimmed) capture the pointer
  // over the whole viewport; for the others the layer is click-through, so the host page stays
  // usable around the card.
  const placement = dimmed
    ? "inset-0 grid place-items-center p-4"
    : "pointer-events-none inset-0 grid place-items-center p-4 [&>*]:pointer-events-auto";

  return (
    <div data-site-key={siteKey}>
      {dimmed && (
        <div
          data-cursora-backdrop=""
          aria-hidden
          className="animate-in fade-in fixed inset-0 z-[2147483646] bg-slate-950/55"
        />
      )}
      <div
        ref={dialogRef}
        data-cursora-layer={dimmed ? "modal" : "passive"}
        className={`fixed z-[2147483647] outline-none ${placement}`}
        {...(dimmed && {
          role: "dialog",
          "aria-modal": true,
          "aria-labelledby": CARD_TITLE_ID,
          tabIndex: -1,
        })}
      >
        {renderView(view, actions)}
      </div>
    </div>
  );
}

function renderView(view: WidgetView, actions: WidgetActions) {
  switch (view.state) {
    case "verifying":
      return <VerifyingState />;
    case "checkbox":
      return <CheckboxState onCheck={actions.onCheck} />;
    case "loading":
      return <LoadingState />;
    case "captcha":
      // Keyed by the challenge, so a new route starts from a fresh, unanswered canvas.
      return (
        <RouteChallengeState
          key={view.challenge.id}
          challenge={view.challenge}
          onAnswer={actions.onAnswer}
        />
      );
    case "verified":
      return <VerifiedState />;
    case "failed":
      return (
        <FailedState
          attempt={view.attempt}
          maxAttempts={view.maxAttempts}
          onTryAgain={actions.onTryAgain}
          onTryAnotherWay={actions.onTryAnotherWay}
          onContactSupport={actions.onContactSupport}
        />
      );
    case "blocked":
      return (
        <BlockedState
          retryInMinutes={view.retryInMinutes}
          reason={view.reason}
          onRetry={actions.onRetry}
          onContactSupport={actions.onContactSupport}
        />
      );
  }
}
