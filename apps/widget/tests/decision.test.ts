import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { minutesUntil, requestDecision, viewForDecision, viewForSession } from "@/lib/decision";

const API = "https://cursora.test/api";
const NOW = Date.parse("2026-11-30T12:00:00Z");
const IN_15_MIN = "2026-11-30T12:15:00Z";

describe("viewForDecision", () => {
  it("shows nothing on allow", () => {
    expect(viewForDecision("allow", IN_15_MIN, NOW)).toEqual({ state: "hidden" });
  });

  it("shows the checkbox on challenge", () => {
    expect(viewForDecision("challenge", IN_15_MIN, NOW)).toEqual({ state: "checkbox" });
  });

  it("shows a risk block with the minutes left on block", () => {
    expect(viewForDecision("block", IN_15_MIN, NOW)).toEqual({
      state: "blocked",
      reason: "risk",
      retryInMinutes: 15,
    });
  });

  it.each([
    ["2026-11-30T12:14:00.001Z", 15],
    ["2026-11-30T12:00:30Z", 1],
    ["2026-11-30T12:00:00Z", 1],
    ["2026-11-30T11:59:00Z", 1],
  ])("rounds the minutes until %s up, to at least 1", (expiresAt, minutes) => {
    expect(minutesUntil(expiresAt, NOW)).toBe(minutes);
  });
});

describe("viewForSession", () => {
  it.each([
    ["verified", { state: "hidden" }],
    ["challenge_required", { state: "checkbox" }],
    ["blocked", { state: "blocked", reason: "risk", retryInMinutes: 15 }],
  ] as const)("shows a restored %s session from its state", (state, view) => {
    expect(viewForSession(state, IN_15_MIN, NOW)).toEqual(view);
  });

  it("leaves a new session to the decision", () => {
    expect(viewForSession("new", IN_15_MIN, NOW)).toBeUndefined();
  });
});

describe("requestDecision", () => {
  let fetchMock: ReturnType<typeof vi.fn<typeof fetch>>;

  beforeEach(() => {
    fetchMock = vi.fn<typeof fetch>();
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => vi.unstubAllGlobals());

  it("posts with the session cookie and returns the decision", async () => {
    const body = { decision: "challenge", state: "challenge_required", expires_at: IN_15_MIN };
    fetchMock.mockResolvedValue(Response.json(body));

    await expect(requestDecision(API)).resolves.toEqual(body);

    const request = fetchMock.mock.calls[0]?.[0] as Request;
    expect(request.method).toBe("POST");
    expect(request.url).toBe(`${API}/v1/risk/decision`);
    expect(request.credentials).toBe("include");
  });

  it.each([401, 500, 503])("throws on %i", async (status) => {
    fetchMock.mockResolvedValue(Response.json({ detail: "x" }, { status }));

    await expect(requestDecision(API)).rejects.toThrow(`could not get a decision (${status})`);
  });

  it("throws on a network error", async () => {
    fetchMock.mockRejectedValue(new TypeError("Failed to fetch"));

    await expect(requestDecision(API)).rejects.toThrow();
  });
});
