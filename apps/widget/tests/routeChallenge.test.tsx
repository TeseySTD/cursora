import type { ChallengeResponse, TrajectoryPoint } from "@cursora/api-client";
import { fireEvent, within } from "@testing-library/react";
import { act } from "preact/test-utils";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { mountWidget, type MountedWidget } from "@/mount";

const CHALLENGE: ChallengeResponse = {
  id: 7,
  width: 320,
  height: 160,
  tolerance: 22,
  route: [
    [20, 20],
    [100, 100],
    [300, 140],
  ],
};

let mounted: MountedWidget | undefined;
let onAnswer: ReturnType<typeof vi.fn<(trajectory: TrajectoryPoint[]) => void>>;

beforeEach(async () => {
  // jsdom has no canvas: drawing is skipped, the pointer handling is what is tested.
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(null);
  // The canvas is shown at half its size, so client coordinates are doubled into canvas ones.
  vi.spyOn(HTMLCanvasElement.prototype, "getBoundingClientRect").mockReturnValue(
    DOMRect.fromRect({ x: 0, y: 0, width: 160, height: 80 }),
  );
  onAnswer = vi.fn<(trajectory: TrajectoryPoint[]) => void>();
  await act(async () => {
    mounted = mountWidget(document.body, {
      siteKey: "test-key",
      view: { state: "captcha", challenge: CHALLENGE },
      onAnswer,
    });
  });
});

afterEach(() => {
  act(() => mounted?.unmount());
  mounted = undefined;
  vi.restoreAllMocks();
});

function canvas(): HTMLElement {
  return within(mounted!.shadowRoot as unknown as HTMLElement).getByRole("img", {
    name: /path to follow/i,
  });
}

/** Drags through `points`, given in client pixels, `stepMs` apart. */
function drag(points: [number, number][], stepMs = 100) {
  const target = canvas();
  const fire = (type: "pointerdown" | "pointermove" | "pointerup", i: number) => {
    const [clientX, clientY] = points[i]!;
    const event = new PointerEvent(type, { bubbles: true, clientX, clientY, pointerId: 1 });
    // An init dict cannot set timeStamp; pin it so the sample times are predictable.
    Object.defineProperty(event, "timeStamp", { value: 1000 + i * stepMs });
    act(() => void fireEvent(target, event));
  };
  fire("pointerdown", 0);
  for (let i = 1; i < points.length; i++) fire("pointermove", i);
  fire("pointerup", points.length - 1);
}

describe("the route challenge", () => {
  it("explains the task next to the canvas", () => {
    expect(canvas()).toHaveAccessibleDescription(/drag the dot along the path/i);
  });

  it("sends the drag in canvas pixels, timed from the pointer going down", () => {
    drag([
      [10, 10],
      [50, 50],
      [150, 70],
    ]);

    expect(onAnswer).toHaveBeenCalledOnce();
    expect(onAnswer.mock.calls[0]![0]).toEqual([
      { t: 0, x: 20, y: 20 },
      { t: 100, x: 100, y: 100 },
      { t: 200, x: 300, y: 140 },
      // The release point, as the last sample.
      { t: 200, x: 300, y: 140 },
    ]);
  });

  it("ignores a drag that does not pick the dot up at the start", () => {
    drag([
      [80, 40],
      [150, 70],
    ]);

    expect(onAnswer).not.toHaveBeenCalled();
  });

  it("takes one answer per route", () => {
    drag([
      [10, 10],
      [150, 70],
    ]);
    drag([
      [10, 10],
      [150, 70],
    ]);

    expect(onAnswer).toHaveBeenCalledOnce();
  });

  it("drops a drag the browser cancelled", () => {
    const target = canvas();
    act(() => void fireEvent.pointerDown(target, { clientX: 10, clientY: 10, pointerId: 1 }));
    act(() => void fireEvent.pointerCancel(target, { pointerId: 1 }));
    act(() => void fireEvent.pointerUp(target, { clientX: 150, clientY: 70, pointerId: 1 }));

    expect(onAnswer).not.toHaveBeenCalled();
  });
});
