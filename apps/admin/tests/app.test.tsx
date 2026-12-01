import * as api from "@cursora/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter } from "react-router";
import { RouterProvider } from "react-router/dom";
import { toast } from "sonner";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { routes } from "@/routes";

vi.mock("@cursora/api-client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@cursora/api-client")>()),
  systemHealth: vi.fn(),
  tenantListSites: vi.fn(),
  tenantGetSite: vi.fn(),
  tenantUpdateSite: vi.fn(),
  insightsSummary: vi.fn(),
}));

vi.mock("sonner", () => ({
  toast: { success: vi.fn(), error: vi.fn() },
  Toaster: () => null,
}));

const SITE = { id: 1, name: "Demo shop", site_key: "ck_demo", sensitivity: 50 };
const OTHER_SITE = { id: 2, name: "Blog", site_key: "ck_blog", sensitivity: 10 };

// The generated client resolves to { data, ... }; only `data` is read.
const ok = <T,>(data: T) => ({ data }) as never;

function renderAt(path: string) {
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(api.systemHealth).mockResolvedValue(ok({ status: "ok" }));
});

describe("sites list", () => {
  it("renders the sites with a link to their settings", async () => {
    vi.mocked(api.tenantListSites).mockResolvedValue(ok([SITE, OTHER_SITE]));
    renderAt("/");

    expect(await screen.findByText("Demo shop")).toBeInTheDocument();
    expect(screen.getByText("ck_demo")).toBeInTheDocument();
    expect(screen.getByText("Blog")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Settings for Demo shop" })).toHaveAttribute(
      "href",
      "/sites/1",
    );
  });

  it("shows the empty state", async () => {
    vi.mocked(api.tenantListSites).mockResolvedValue(ok([]));
    renderAt("/");
    expect(await screen.findByText("No sites yet.")).toBeInTheDocument();
  });

  it("shows the error state", async () => {
    vi.mocked(api.tenantListSites).mockRejectedValue(new Error("down"));
    renderAt("/");
    expect(await screen.findByText("Could not load sites")).toBeInTheDocument();
  });
});

describe("site settings", () => {
  beforeEach(() => {
    vi.mocked(api.tenantGetSite).mockResolvedValue(ok(SITE));
  });

  async function moveSlider(key: string) {
    const slider = await screen.findByRole("slider");
    slider.focus();
    await userEvent.keyboard(key);
    return slider;
  }

  it("loads the site and explains the thresholds of the value", async () => {
    renderAt("/sites/1");
    const slider = await screen.findByRole("slider");
    expect(slider).toHaveAttribute("aria-valuenow", "50");
    expect(api.tenantGetSite).toHaveBeenCalledWith(
      expect.objectContaining({ path: { site_id: 1 } }),
    );
    // s=50: challenge_at = 0.30, block_at = 0.825
    expect(screen.getByTestId("sensitivity-hint")).toHaveTextContent("30%");
    expect(screen.getByTestId("sensitivity-hint")).toHaveTextContent("82.5%");
  });

  it("saves the value with PATCH once the slider is released", async () => {
    vi.mocked(api.tenantUpdateSite).mockResolvedValue(ok({ ...SITE, sensitivity: 51 }));
    renderAt("/sites/1");
    await moveSlider("{ArrowRight}");

    await waitFor(() =>
      expect(api.tenantUpdateSite).toHaveBeenCalledWith(
        expect.objectContaining({ path: { site_id: 1 }, body: { sensitivity: 51 } }),
      ),
    );
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith("Saved"));
    expect(screen.getByTestId("sensitivity-value")).toHaveTextContent("51");
  });

  it("rolls back and reports an error when saving fails", async () => {
    vi.mocked(api.tenantUpdateSite).mockRejectedValue(new Error("boom"));
    renderAt("/sites/1");
    await moveSlider("{ArrowRight}");

    await waitFor(() => expect(toast.error).toHaveBeenCalled());
    expect(screen.getByTestId("sensitivity-value")).toHaveTextContent("50");
    expect(screen.getByRole("slider")).toHaveAttribute("aria-valuenow", "50");
    expect(toast.success).not.toHaveBeenCalled();
  });

  it("shows an error when the site cannot be loaded", async () => {
    vi.mocked(api.tenantGetSite).mockRejectedValue(new Error("404"));
    renderAt("/sites/99");
    expect(await screen.findByText("Could not load the site")).toBeInTheDocument();
  });
});

describe("statistics", () => {
  const SUMMARY = {
    total: 200,
    allow: 150,
    challenge: 30,
    block: 20,
    daily: [{ date: "2026-11-30", allow: 150, challenge: 30, block: 20 }],
  };

  beforeEach(() => {
    vi.mocked(api.insightsSummary).mockResolvedValue(ok(SUMMARY));
  });

  it("renders the totals with their share of the total", async () => {
    vi.mocked(api.tenantListSites).mockResolvedValue(ok([SITE]));
    renderAt("/statistics");

    const allow = await screen.findByTestId("tile-allow");
    expect(within(allow).getByText("150")).toBeInTheDocument();
    expect(within(allow).getByText("75% of total")).toBeInTheDocument();
    expect(within(screen.getByTestId("tile-total")).getByText("200")).toBeInTheDocument();
    expect(
      within(screen.getByTestId("tile-challenge")).getByText("15% of total"),
    ).toBeInTheDocument();
    expect(within(screen.getByTestId("tile-block")).getByText("10% of total")).toBeInTheDocument();
    expect(api.insightsSummary).toHaveBeenCalledWith(
      expect.objectContaining({ query: { site_id: 1, days: 7 } }),
    );
    // One site: no picker.
    expect(screen.queryByText("Site")).not.toBeInTheDocument();
  });

  it("switches the period to 30 days", async () => {
    vi.mocked(api.tenantListSites).mockResolvedValue(ok([SITE, OTHER_SITE]));
    renderAt("/statistics");

    await screen.findByTestId("tile-total");
    expect(screen.getByText("Site")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("radio", { name: "30 days" }));
    await waitFor(() =>
      expect(api.insightsSummary).toHaveBeenCalledWith(
        expect.objectContaining({ query: { site_id: 1, days: 30 } }),
      ),
    );
  });
});
