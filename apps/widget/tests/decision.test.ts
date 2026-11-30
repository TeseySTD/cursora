import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  BLOCK_MINUTES,
  minutesUntil,
  requestAssessment,
  viewForDecision,
  viewForSession,
} from "@/lib/decision";

const API = "https://cursora.test/api";
const NOW = Date.parse("2026-11-30T12:00:00Z");
const IN_10_MIN = "2026-11-30T12:10:00Z";

describe("viewForDecision", () => {
  it("shows nothing on allow", () => {
    expect(viewForDecision("allow")).toEqual({ state: "hidden" });
  });

  it("shows the checkbox on challenge", () => {
    expect(viewForDecision("challenge")).toEqual({ state: "checkbox" });
  });

  it("shows the 10-minute risk block on block", () => {
    expect(viewForDecision("block")).toEqual({
      state: "blocked",
      reason: "risk",
      retryInMinutes: BLOCK_MINUTES,
    });
    expect(BLOCK_MINUTES).toBe(10);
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
  it("shows nothing for a verified session", () => {
    expect(viewForSession("verified", IN_10_MIN, NOW)).toEqual({ state: "hidden" });
  });

  it("shows a blocked session with the minutes left", () => {
    expect(viewForSession("blocked", "2026-11-30T12:07:30Z", NOW)).toEqual({
      state: "blocked",
      reason: "risk",
      retryInMinutes: 8,
    });
  });

  it.each(["new", "challenge_required"] as const)(
    "leaves a %s session to the assessment",
    (state) => {
      expect(viewForSession(state, IN_10_MIN, NOW)).toBeUndefined();
    },
  );
});

describe("requestAssessment", () => {
  let fetchMock: ReturnType<typeof vi.fn<typeof fetch>>;

  beforeEach(() => {
    fetchMock = vi.fn<typeof fetch>();
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => vi.unstubAllGlobals());

  it("posts the stage with the session cookie and returns the decision", async () => {
    const body = { decision: "challenge", state: "challenge_required" };
    fetchMock.mockResolvedValue(Response.json(body));

    await expect(requestAssessment(API, "initial")).resolves.toEqual(body);

    const request = fetchMock.mock.calls[0]?.[0] as Request;
    expect(request.method).toBe("POST");
    expect(request.url).toBe(`${API}/v1/risk/assess`);
    expect(request.credentials).toBe("include");
    expect(await request.json()).toEqual({ stage: "initial" });
  });

  it("sends the buffered signals with the checkbox stage", async () => {
    fetchMock.mockResolvedValue(Response.json({ decision: "allow", state: "verified" }));
    const signals = [{ type: "click", t: 5, x: 1, y: 2, button: 0, pointer: "mouse" }] as const;

    await requestAssessment(API, "checkbox", [...signals]);

    const request = fetchMock.mock.calls[0]?.[0] as Request;
    expect(await request.json()).toEqual({ stage: "checkbox", signals });
  });

  it.each([401, 500, 503])("throws on %i", async (status) => {
    fetchMock.mockResolvedValue(Response.json({ detail: "x" }, { status }));

    await expect(requestAssessment(API, "initial")).rejects.toThrow(
      `could not get a decision (${status})`,
    );
  });

  it("throws on a network error", async () => {
    fetchMock.mockRejectedValue(new TypeError("Failed to fetch"));

    await expect(requestAssessment(API, "initial")).rejects.toThrow();
  });
});
