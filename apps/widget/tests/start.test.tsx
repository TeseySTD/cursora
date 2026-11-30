import { waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { act } from "preact/test-utils";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { MountedWidget } from "@/mount";
import { startWidget } from "@/start";

const API = "https://cursora.test/api";
const SESSIONS = `${API}/v1/sessions`;
const SIGNALS = `${API}/v1/sessions/signals`;
const ASSESS = `${API}/v1/risk/assess`;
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

describe("the checkbox", () => {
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

  it("sends the click, then asks at the checkbox stage, and confirms on allow", async () => {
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
