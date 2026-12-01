import { fireEvent, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { act } from "preact/test-utils";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { VERIFIED_VISIBLE_MS } from "@/lib/flow";
import type { MountedWidget } from "@/mount";
import { startWidget } from "@/start";

const API = "https://cursora.test/api";
const SESSIONS = `${API}/v1/sessions`;
const SIGNALS = `${API}/v1/sessions/signals`;
const ASSESS = `${API}/v1/risk/assess`;
const CHALLENGES = `${API}/v1/challenges`;
const ANSWER = `${API}/v1/challenges/7/answer`;
const CHALLENGE = {
  id: 7,
  width: 320,
  height: 160,
  tolerance: 22,
  route: [
    [20, 20],
    [300, 140],
  ],
};
const NOW = Date.parse("2026-11-30T12:00:00Z");
const LATER = "2026-11-30T12:30:00Z";

let fetchMock: ReturnType<typeof vi.fn<typeof fetch>>;
let answers: Record<string, (request: Request) => Promise<Response>>;
let script: HTMLScriptElement;
let widget: MountedWidget | undefined;

const json = (status: number, body: unknown) => Promise.resolve(Response.json(body, { status }));

beforeEach(() => {
  answers = {
    [SESSIONS]: () => json(201, { state: "new", expires_at: LATER }),
    [SIGNALS]: () => Promise.resolve(new Response(null, { status: 204 })),
    [ASSESS]: () => json(200, { decision: "allow", state: "verified" }),
  };
  fetchMock = vi.fn<typeof fetch>((input) => {
    const request = input as Request;
    return (
      answers[request.url]?.(request) ?? Promise.reject(new Error(`unexpected ${request.url}`))
    );
  });
  vi.stubGlobal("fetch", fetchMock);
  script = document.body.appendChild(document.createElement("script"));
});

afterEach(() => {
  act(() => widget?.unmount());
  widget = undefined;
  script.remove();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

async function start(): Promise<MountedWidget> {
  await act(async () => {
    widget = await startWidget(script, {
      siteKey: "site-key",
      apiBaseUrl: API,
      now: () => NOW,
      assessmentDelayMs: 0,
    });
  });
  return widget!;
}

function urls(): string[] {
  return fetchMock.mock.calls.map(([input]) => (input as Request).url);
}

function ui(mounted: MountedWidget) {
  return within(mounted.shadowRoot as unknown as HTMLElement);
}

describe("a new session", () => {
  it("sends its signals, then asks for the decision, and shows nothing on allow", async () => {
    const mounted = await start();

    expect(urls()).toEqual([SESSIONS, SIGNALS, ASSESS]);
    const batch = (await (fetchMock.mock.calls[1]?.[0] as Request).json()) as {
      signals: { type: string }[];
    };
    expect(batch.signals.map((signal) => signal.type)).toContain("env");
    expect(mounted.shadowRoot.querySelector("[data-state]")).toBeNull();
  });

  it("shows the checkbox on challenge", async () => {
    answers[ASSESS] = () => json(200, { decision: "challenge", state: "challenge_required" });

    const mounted = await start();

    expect(ui(mounted).getByRole("checkbox", { name: /not a robot/i })).toBeInTheDocument();
  });

  it("shows the temporary block with the minutes left on block", async () => {
    answers[ASSESS] = () => json(200, { decision: "block", state: "blocked" });

    const mounted = await start();

    expect(ui(mounted).getByRole("heading", { name: "Temporarily blocked" })).toBeInTheDocument();
    expect(ui(mounted).getByText("Try again in 10 minutes")).toBeInTheDocument();
    expect(ui(mounted).getByText(/contact the site owner/)).toBeInTheDocument();
  });

  it.each([
    ["a server error", () => json(500, { detail: "boom" })],
    ["no live session", () => json(401, { detail: "No live session" })],
    ["a network error", () => Promise.reject(new TypeError("Failed to fetch"))],
  ])("stays hidden and logs when the decision fails with %s", async (_, answer) => {
    answers[ASSESS] = answer;
    const error = vi.spyOn(console, "error").mockImplementation(() => {});

    const mounted = await start();

    expect(mounted.shadowRoot.querySelector("[data-state]")).toBeNull();
    expect(error).toHaveBeenCalledWith("[cursora] could not get a decision", expect.any(Error));
  });
});

describe("the verified event", () => {
  const listener = vi.fn();
  beforeEach(() => window.addEventListener("cursora:verified", listener));
  afterEach(() => {
    window.removeEventListener("cursora:verified", listener);
    listener.mockClear();
  });

  it("fires when the initial assessment allows", async () => {
    await start();

    expect(listener).toHaveBeenCalledTimes(1);
  });

  it("fires for a verified session restored from the cookie", async () => {
    answers[SESSIONS] = () => json(200, { state: "verified", expires_at: LATER });

    await start();

    expect(listener).toHaveBeenCalledTimes(1);
  });

  it("does not fire on challenge or block", async () => {
    answers[ASSESS] = () => json(200, { decision: "challenge", state: "challenge_required" });
    await start();
    act(() => widget?.unmount());
    answers[ASSESS] = () => json(200, { decision: "block", state: "blocked" });
    await start();

    expect(listener).not.toHaveBeenCalled();
  });
});

describe("a restored session", () => {
  it("shows a blocked session with the minutes left, without an assessment", async () => {
    answers[SESSIONS] = () => json(200, { state: "blocked", expires_at: "2026-11-30T12:07:30Z" });

    const mounted = await start();

    expect(urls()).toEqual([SESSIONS]);
    expect(ui(mounted).getByText("Try again in 8 minutes")).toBeInTheDocument();
  });

  it("shows nothing for a verified session, without an assessment", async () => {
    answers[SESSIONS] = () => json(200, { state: "verified", expires_at: LATER });

    const mounted = await start();

    expect(urls()).toEqual([SESSIONS]);
    expect(mounted.shadowRoot.querySelector("[data-state]")).toBeNull();
  });

  it("assesses a session still waiting for its check again", async () => {
    answers[SESSIONS] = () => json(200, { state: "challenge_required", expires_at: LATER });
    answers[ASSESS] = () => json(200, { decision: "challenge", state: "challenge_required" });

    const mounted = await start();

    expect(urls()).toEqual([SESSIONS, SIGNALS, ASSESS]);
    expect(ui(mounted).getByRole("checkbox", { name: /not a robot/i })).toBeInTheDocument();
  });
});

it("waits before the initial assessment and asks at the initial stage", async () => {
  vi.useFakeTimers({ toFake: ["setTimeout"] });
  let started: Promise<MountedWidget> | undefined;
  await act(async () => {
    started = startWidget(script, { siteKey: "site-key", apiBaseUrl: API, now: () => NOW });
  });
  await vi.waitFor(() => expect(urls()).toEqual([SESSIONS]));

  await vi.advanceTimersByTimeAsync(2999);
  expect(urls()).toEqual([SESSIONS]);
  await vi.advanceTimersByTimeAsync(1);
  await act(async () => {
    widget = await started;
  });

  expect(urls()).toEqual([SESSIONS, SIGNALS, ASSESS]);
  expect(await (fetchMock.mock.calls[2]?.[0] as Request).json()).toEqual({ stage: "initial" });
  vi.useRealTimers();
});

it("stays hidden and asks for no decision when no session can be opened", async () => {
  answers[SESSIONS] = () => json(500, { detail: "boom" });
  vi.spyOn(console, "error").mockImplementation(() => {});

  const mounted = await start();

  expect(urls()).toEqual([SESSIONS]);
  expect(mounted.shadowRoot.querySelector("[data-state]")).toBeNull();
});

// The initial assessment asks for the checkbox; `afterCheck` answers the checkbox stage.
async function tick(afterCheck: () => Promise<Response>): Promise<MountedWidget> {
  answers[ASSESS] = async (request) => {
    const { stage } = (await request.clone().json()) as { stage: string };
    return stage === "initial"
      ? json(200, { decision: "challenge", state: "challenge_required" })
      : afterCheck();
  };
  const mounted = await start();
  await act(async () => {
    await userEvent.click(ui(mounted).getByRole("checkbox", { name: /not a robot/i }));
  });
  return mounted;
}

describe("the checkbox", () => {
  it("sends the click, then asks at the checkbox stage, and confirms on allow", async () => {
    const verified = vi.fn();
    window.addEventListener("cursora:verified", verified);
    const mounted = await tick(() => json(200, { decision: "allow", state: "verified" }));

    await waitFor(() =>
      expect(ui(mounted).getByRole("heading", { name: "Access restored" })).toBeInTheDocument(),
    );
    // Session, initial batch and assessment, then the batch with the click before the assessment.
    expect(urls().slice(3)).toEqual([SIGNALS, ASSESS]);
    const clickBatch = (await (fetchMock.mock.calls[3]?.[0] as Request).json()) as {
      signals: { type: string }[];
    };
    expect(clickBatch.signals.map((signal) => signal.type)).toContain("click");
    expect(await (fetchMock.mock.calls[4]?.[0] as Request).json()).toEqual({ stage: "checkbox" });
    // The host page (e.g. the gate's challenge page) moves on once the checkbox verifies.
    expect(verified).toHaveBeenCalledOnce();
    window.removeEventListener("cursora:verified", verified);
  });

  it("shows the temporary block on block", async () => {
    const mounted = await tick(() => json(200, { decision: "block", state: "blocked" }));

    await waitFor(() =>
      expect(ui(mounted).getByRole("heading", { name: "Temporarily blocked" })).toBeInTheDocument(),
    );
    expect(ui(mounted).getByText("Access is paused")).toBeInTheDocument();
  });

  it("hides the widget and logs when the decision fails", async () => {
    const error = vi.spyOn(console, "error").mockImplementation(() => {});

    const mounted = await tick(() => json(500, { detail: "boom" }));

    await waitFor(() => expect(mounted.shadowRoot.querySelector("[data-state]")).toBeNull());
    expect(error).toHaveBeenCalledWith("[cursora] could not get a decision", expect.any(Error));
  });
});

describe("the route challenge", () => {
  beforeEach(() => {
    answers[CHALLENGES] = () => json(200, CHALLENGE);
    // No canvas in jsdom; the canvas is shown at its own size, so client = canvas pixels.
    vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(null);
    vi.spyOn(HTMLCanvasElement.prototype, "getBoundingClientRect").mockReturnValue(
      DOMRect.fromRect({ x: 0, y: 0, width: 320, height: 160 }),
    );
  });

  const challenged = () =>
    tick(() => json(200, { decision: "challenge", state: "challenge_required" }));

  async function showsRoute(mounted: MountedWidget) {
    await waitFor(() =>
      expect(ui(mounted).getByRole("img", { name: /path to follow/i })).toBeInTheDocument(),
    );
  }

  async function dragRoute(mounted: MountedWidget) {
    const canvas = ui(mounted).getByRole("img", { name: /path to follow/i });
    await act(async () => {
      fireEvent.pointerDown(canvas, { clientX: 20, clientY: 20, pointerId: 1 });
      fireEvent.pointerMove(canvas, { clientX: 160, clientY: 80, pointerId: 1 });
      fireEvent.pointerUp(canvas, { clientX: 300, clientY: 140, pointerId: 1 });
    });
  }

  it("shows a route when the checkbox still asks for a challenge", async () => {
    const mounted = await challenged();

    await showsRoute(mounted);
    expect(urls().at(-1)).toBe(CHALLENGES);
  });

  it("sends the drag to the challenge and confirms on allow", async () => {
    answers[ANSWER] = () => json(200, { decision: "allow", state: "verified", attempts_left: 3 });
    const verified = vi.fn();
    const mounted = await challenged();
    await showsRoute(mounted);
    window.addEventListener("cursora:verified", verified);

    await dragRoute(mounted);

    await waitFor(() =>
      expect(ui(mounted).getByRole("heading", { name: "Access restored" })).toBeInTheDocument(),
    );
    expect(verified).toHaveBeenCalledOnce();
    window.removeEventListener("cursora:verified", verified);
    const answer = fetchMock.mock.calls.find(([input]) => (input as Request).url === ANSWER);
    const { trajectory } = (await (answer?.[0] as Request).json()) as {
      trajectory: { x: number; y: number }[];
    };
    expect(trajectory.map(({ x, y }) => [x, y])).toEqual([
      [20, 20],
      [160, 80],
      [300, 140],
    ]);
  });

  it("counts a failed answer and gives a new route on try again", async () => {
    answers[ANSWER] = () =>
      json(200, { decision: "challenge", state: "challenge_required", attempts_left: 2 });
    const mounted = await challenged();
    await showsRoute(mounted);

    await dragRoute(mounted);
    await waitFor(() => expect(ui(mounted).getByText("Attempt 1 of 3")).toBeInTheDocument());
    // "Try another way" is in the backlog and the page offers no support link.
    expect(ui(mounted).queryByRole("button", { name: "Try another way" })).toBeNull();
    await act(async () => {
      await userEvent.click(ui(mounted).getByRole("button", { name: "Try again" }));
    });

    await showsRoute(mounted);
    expect(urls().filter((url) => url === CHALLENGES)).toHaveLength(2);
  });

  it("uses up no attempt when the route was followed but still looked suspicious", async () => {
    answers[ANSWER] = () =>
      json(200, { decision: "challenge", state: "challenge_required", attempts_left: 3 });
    const mounted = await challenged();
    await showsRoute(mounted);

    await dragRoute(mounted);

    await waitFor(() => expect(ui(mounted).getByText(/3 retries remain/)).toBeInTheDocument());
    expect(ui(mounted).queryByText(/Attempt \d of 3/)).toBeNull();
  });

  it("shows the block for used-up attempts", async () => {
    answers[ANSWER] = () => json(200, { decision: "block", state: "blocked", attempts_left: 0 });
    const mounted = await challenged();
    await showsRoute(mounted);

    await dragRoute(mounted);

    await waitFor(() =>
      expect(ui(mounted).getByText("Too many failed attempts")).toBeInTheDocument(),
    );
  });

  it("gives a new route when the answered one has expired", async () => {
    answers[ANSWER] = () => json(409, { detail: "The challenge is not pending" });
    const mounted = await challenged();
    await showsRoute(mounted);

    await dragRoute(mounted);

    await waitFor(() => expect(urls().filter((url) => url === CHALLENGES)).toHaveLength(2));
    await showsRoute(mounted);
  });

  it("hides the widget and logs when no route can be issued", async () => {
    answers[CHALLENGES] = () => json(500, { detail: "boom" });
    const error = vi.spyOn(console, "error").mockImplementation(() => {});

    const mounted = await challenged();

    await waitFor(() =>
      expect(error).toHaveBeenCalledWith("[cursora] could not get a challenge", expect.any(Error)),
    );
    expect(mounted.shadowRoot.querySelector("[data-state]")).toBeNull();
  });
});

describe("challenge mode", () => {
  async function startChallenge(): Promise<MountedWidget> {
    await act(async () => {
      widget = await startWidget(script, {
        siteKey: "site-key",
        apiBaseUrl: API,
        now: () => NOW,
        mode: "challenge",
      });
    });
    return widget!;
  }

  it("shows the checkbox at once, without an initial assessment", async () => {
    const mounted = await startChallenge();

    expect(urls()).toEqual([SESSIONS]);
    expect(ui(mounted).getByRole("checkbox", { name: /not a robot/i })).toBeInTheDocument();
  });

  it("verifies on a checkbox allow and fires the verified event", async () => {
    const verified = vi.fn();
    window.addEventListener("cursora:verified", verified);
    const mounted = await startChallenge();

    await act(async () => {
      await userEvent.click(ui(mounted).getByRole("checkbox", { name: /not a robot/i }));
    });

    await waitFor(() =>
      expect(ui(mounted).getByRole("heading", { name: "Access restored" })).toBeInTheDocument(),
    );
    const stages = await Promise.all(
      fetchMock.mock.calls
        .map(([input]) => input as Request)
        .filter((request) => request.url === ASSESS)
        .map(async (request) => ((await request.json()) as { stage: string }).stage),
    );
    expect(stages).toEqual(["checkbox"]);
    expect(verified).toHaveBeenCalledOnce();
    window.removeEventListener("cursora:verified", verified);
  });

  it("hides the confirmation again after a moment", async () => {
    const mounted = await startChallenge();

    await act(async () => {
      await userEvent.click(ui(mounted).getByRole("checkbox", { name: /not a robot/i }));
    });
    await waitFor(() =>
      expect(ui(mounted).getByRole("heading", { name: "Access restored" })).toBeInTheDocument(),
    );

    // Real timers: the confirmation lasts VERIFIED_VISIBLE_MS, then the widget renders nothing.
    await waitFor(
      () =>
        expect(
          ui(mounted).queryByRole("heading", { name: "Access restored" }),
        ).not.toBeInTheDocument(),
      { timeout: VERIFIED_VISIBLE_MS + 1500 },
    );
  });

  it("fires the verified event at once for a verified session", async () => {
    answers[SESSIONS] = () => json(200, { state: "verified", expires_at: LATER });
    const verified = vi.fn();
    window.addEventListener("cursora:verified", verified);

    await startChallenge();

    expect(urls()).toEqual([SESSIONS]);
    expect(verified).toHaveBeenCalledOnce();
    window.removeEventListener("cursora:verified", verified);
  });

  it("shows the blocked view for a blocked session", async () => {
    answers[SESSIONS] = () => json(200, { state: "blocked", expires_at: "2026-11-30T12:07:30Z" });

    const mounted = await startChallenge();

    expect(ui(mounted).getByText("Try again in 8 minutes")).toBeInTheDocument();
  });
});
