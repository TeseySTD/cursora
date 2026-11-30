import { within } from "@testing-library/react";
import { act } from "preact/test-utils";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { MountedWidget } from "@/mount";
import { startWidget } from "@/start";

const API = "https://cursora.test/api";
const SESSIONS = `${API}/v1/sessions`;
const SIGNALS = `${API}/v1/sessions/signals`;
const DECISION = `${API}/v1/risk/decision`;
const NOW = Date.parse("2026-11-30T12:00:00Z");
const LATER = "2026-11-30T12:30:00Z";
const BLOCK_END = "2026-11-30T12:15:00Z";

let fetchMock: ReturnType<typeof vi.fn<typeof fetch>>;
let answers: Record<string, () => Promise<Response>>;
let script: HTMLScriptElement;
let widget: MountedWidget | undefined;

const json = (status: number, body: unknown) => Promise.resolve(Response.json(body, { status }));

beforeEach(() => {
  answers = {
    [SESSIONS]: () => json(201, { state: "new", expires_at: LATER }),
    [SIGNALS]: () => Promise.resolve(new Response(null, { status: 204 })),
    [DECISION]: () => json(200, { decision: "allow", state: "verified", expires_at: LATER }),
  };
  fetchMock = vi.fn<typeof fetch>((input) => {
    const url = (input as Request).url;
    return answers[url]?.() ?? Promise.reject(new Error(`unexpected ${url}`));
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
    widget = await startWidget(script, { siteKey: "site-key", apiBaseUrl: API, now: () => NOW });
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

    expect(urls()).toEqual([SESSIONS, SIGNALS, DECISION]);
    const batch = (await (fetchMock.mock.calls[1]?.[0] as Request).json()) as {
      signals: { type: string }[];
    };
    expect(batch.signals.map((signal) => signal.type)).toContain("env");
    expect(mounted.shadowRoot.querySelector("[data-state]")).toBeNull();
  });

  it("shows the checkbox on challenge", async () => {
    answers[DECISION] = () =>
      json(200, { decision: "challenge", state: "challenge_required", expires_at: LATER });

    const mounted = await start();

    expect(ui(mounted).getByRole("checkbox", { name: /not a robot/i })).toBeInTheDocument();
  });

  it("shows the temporary block with the minutes left on block", async () => {
    answers[DECISION] = () =>
      json(200, { decision: "block", state: "blocked", expires_at: BLOCK_END });

    const mounted = await start();

    expect(ui(mounted).getByRole("heading", { name: "Temporarily blocked" })).toBeInTheDocument();
    expect(ui(mounted).getByText("Try again in 15 minutes")).toBeInTheDocument();
    expect(ui(mounted).getByText(/contact the site owner/)).toBeInTheDocument();
  });

  it.each([
    ["a server error", () => json(500, { detail: "boom" })],
    ["no live session", () => json(401, { detail: "No live session" })],
    ["a network error", () => Promise.reject(new TypeError("Failed to fetch"))],
  ])("stays hidden and logs when the decision fails with %s", async (_, answer) => {
    answers[DECISION] = answer;
    const error = vi.spyOn(console, "error").mockImplementation(() => {});

    const mounted = await start();

    expect(mounted.shadowRoot.querySelector("[data-state]")).toBeNull();
    expect(error).toHaveBeenCalledWith("[cursora] could not get a decision", expect.any(Error));
  });
});

describe("a restored session", () => {
  it.each([
    ["challenge_required", LATER, "checkbox"],
    ["blocked", BLOCK_END, "blocked"],
  ])(
    "shows a %s session from its state without a decision request",
    async (state, expires, view) => {
      answers[SESSIONS] = () => json(200, { state, expires_at: expires });

      const mounted = await start();

      expect(urls()).toEqual([SESSIONS]);
      expect(mounted.shadowRoot.querySelector("[data-state]")?.getAttribute("data-state")).toBe(
        view === "checkbox" ? "challenge" : "blocked",
      );
    },
  );

  it("shows nothing for a verified session", async () => {
    answers[SESSIONS] = () => json(200, { state: "verified", expires_at: LATER });

    const mounted = await start();

    expect(urls()).toEqual([SESSIONS]);
    expect(mounted.shadowRoot.querySelector("[data-state]")).toBeNull();
  });
});

it("stays hidden and asks for no decision when no session can be opened", async () => {
  answers[SESSIONS] = () => json(500, { detail: "boom" });
  vi.spyOn(console, "error").mockImplementation(() => {});

  const mounted = await start();

  expect(urls()).toEqual([SESSIONS]);
  expect(mounted.shadowRoot.querySelector("[data-state]")).toBeNull();
});
