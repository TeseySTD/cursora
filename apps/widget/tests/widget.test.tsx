import { waitFor, within } from "@testing-library/react";
import { act } from "preact/test-utils";
import userEvent from "@testing-library/user-event";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, describe, expect, it, vi } from "vitest";

import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { PortalContainerProvider } from "@/lib/portal";
import type { SignalTransport } from "@/lib/signals";
import { HOST_TAG, mountWidget, type MountedWidget, type MountOptions } from "@/mount";

let mounted: MountedWidget | undefined;

async function mount(options: Partial<MountOptions> = {}): Promise<MountedWidget> {
  await act(async () => {
    mounted = mountWidget(document.body, { siteKey: "test-key", ...options });
  });
  return mounted!;
}

function query(shadowRoot: ShadowRoot) {
  return within(shadowRoot as unknown as HTMLElement);
}

afterEach(() => {
  act(() => mounted?.unmount());
  mounted = undefined;
  vi.useRealTimers();
});

describe("widget (smoke)", () => {
  it("renders the challenge checkbox inside a shadow root", async () => {
    const onCheck = vi.fn();
    const { host, shadowRoot } = await mount({ onCheck });
    expect(host.tagName.toLowerCase()).toBe(HOST_TAG);

    const checkbox = query(shadowRoot).getByRole("checkbox", { name: /not a robot/i });
    expect(checkbox).not.toBeChecked();

    await userEvent.click(checkbox);
    expect(checkbox).toBeChecked();
    expect(onCheck).toHaveBeenCalledOnce();
    // Nothing leaks into the light DOM.
    expect(document.body.querySelector("[role=checkbox]")).toBeNull();
  });

  it("sends the collected signals, the click included, as soon as the checkbox is ticked", async () => {
    // Fake the batcher's interval so it cannot fire between mount and click. Only setInterval:
    // React and user-event schedule work with setTimeout.
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] });
    const send = vi.fn<SignalTransport["send"]>(() => Promise.resolve());
    const { shadowRoot } = await mount({ signalTransport: { send } });
    expect(send).not.toHaveBeenCalled();

    await userEvent.click(query(shadowRoot).getByRole("checkbox", { name: /not a robot/i }));

    expect(send).toHaveBeenCalledOnce();
    const [batch, options] = send.mock.calls[0]!;
    expect(batch.signals.map((s) => s.type)).toContain("env");
    expect(batch.signals.at(-1)?.type).toBe("click");
    expect(options).toEqual({ keepalive: false });
  });

  it("injects the compiled CSS into the shadow root, not document.head", async () => {
    const { shadowRoot } = await mount();
    const css = shadowRoot.querySelector("style")?.textContent ?? "";
    expect(css).toContain(":host");
    expect(css).not.toMatch(/:root\b/);
    expect(document.head.querySelectorAll("style")).toHaveLength(0);
  });

  it("renders popover portals inside the shadow root", async () => {
    // The widget has no popover right now; check the portal plumbing directly.
    const host = document.body.appendChild(document.createElement("div"));
    const shadowRoot = host.attachShadow({ mode: "open" });
    const app = shadowRoot.appendChild(document.createElement("div"));
    const portal = shadowRoot.appendChild(document.createElement("div"));
    portal.dataset.cursoraPortal = "";
    const root = createRoot(app);
    act(() =>
      root.render(
        <StrictMode>
          <PortalContainerProvider value={portal}>
            <Popover>
              <PopoverTrigger>About</PopoverTrigger>
              <PopoverContent>Popover body</PopoverContent>
            </Popover>
          </PortalContainerProvider>
        </StrictMode>,
      ),
    );

    await userEvent.click(query(shadowRoot).getByRole("button", { name: "About" }));

    const content = await query(shadowRoot).findByText("Popover body");
    expect(content.closest("[data-cursora-portal]")).not.toBeNull();
    expect(within(document.body).queryByText("Popover body")).toBeNull();
    act(() => root.unmount());
    host.remove();
  });
});

describe("widget states", () => {
  it.each([
    [{ state: "verifying" } as const, "Security check"],
    [{ state: "checkbox" } as const, "Quick security check"],
    [{ state: "loading" } as const, "Checking your browser"],
    [{ state: "verified" } as const, "Access restored"],
    [{ state: "failed", attempt: 2, maxAttempts: 3 } as const, "Verification failed"],
    [{ state: "blocked", retryInMinutes: 14 } as const, "Temporarily blocked"],
  ])("renders %o with its title", async (view, title) => {
    const { shadowRoot } = await mount({ view });
    expect(query(shadowRoot).getByRole("heading", { name: title })).toBeInTheDocument();
  });

  it("shows nothing when hidden (allow)", async () => {
    const { shadowRoot } = await mount({ view: { state: "hidden" } });
    expect(shadowRoot.querySelector("[data-state]")).toBeNull();
  });

  it("dims the page only when the answer failed or the visitor is blocked", async () => {
    const widget = await mount();
    const backdrop = () => widget.shadowRoot.querySelector("[data-cursora-backdrop]");
    expect(backdrop()).toBeNull();

    act(() => widget.setView({ state: "failed", attempt: 2, maxAttempts: 3 }));
    expect(backdrop()).not.toBeNull();

    act(() => widget.setView({ state: "blocked", retryInMinutes: 14 }));
    expect(backdrop()).not.toBeNull();

    act(() => widget.setView({ state: "checkbox" }));
    expect(backdrop()).toBeNull();
  });

  it("is modal while the page is dimmed: the page is inert and focus moves into the widget", async () => {
    const page = document.body.appendChild(document.createElement("button"));
    page.textContent = "Page button";
    page.focus();
    const widget = await mount();
    const dialog = () => query(widget.shadowRoot).queryByRole("dialog");
    expect(dialog()).toBeNull();
    expect(page).not.toHaveAttribute("inert");

    act(() => widget.setView({ state: "blocked", retryInMinutes: 14 }));
    expect(dialog()).toHaveAttribute("aria-modal", "true");
    expect(dialog()).toHaveAccessibleName("Temporarily blocked");
    expect(page).toHaveAttribute("inert");
    expect(widget.host).not.toHaveAttribute("inert");
    expect(widget.shadowRoot.activeElement).toBe(dialog());

    act(() => widget.setView({ state: "checkbox" }));
    expect(dialog()).toBeNull();
    expect(page).not.toHaveAttribute("inert");
    expect(document.activeElement).toBe(page);
    page.remove();
  });

  it("keeps keyboard focus in the widget when a modal state's action changes the view", async () => {
    const backToCheckbox = () => mounted?.setView({ state: "checkbox" });
    const widget = await mount({ onTryAgain: backToCheckbox, onRetry: backToCheckbox });
    const ui = query(widget.shadowRoot);
    const checkbox = () => ui.getByRole("checkbox", { name: /not a robot/i });

    act(() => widget.setView({ state: "failed", attempt: 2, maxAttempts: 3 }));
    await userEvent.click(ui.getByRole("button", { name: "Try again" }));
    // The clicked button was unmounted by the view change: focus lands on the new view's control,
    // not on the non-focusable shadow host or <body>.
    await waitFor(() => expect(widget.shadowRoot.activeElement).toBe(checkbox()));

    act(() => widget.setView({ state: "blocked", retryInMinutes: 14 }));
    await userEvent.click(ui.getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(widget.shadowRoot.activeElement).toBe(checkbox()));
  });

  it("centres every state, and only modal states capture the pointer over the page", async () => {
    const widget = await mount();
    const layer = () => widget.shadowRoot.querySelector<HTMLElement>("[data-cursora-layer]");
    expect(layer()?.className).toContain("place-items-center");
    expect(layer()?.dataset.cursoraLayer).toBe("passive");
    expect(layer()?.className).toContain("pointer-events-none");

    act(() => widget.setView({ state: "failed", attempt: 2, maxAttempts: 3 }));
    expect(layer()?.className).toContain("place-items-center");
    expect(layer()?.dataset.cursoraLayer).toBe("modal");
    expect(layer()?.className).not.toContain("pointer-events-none");

    act(() => widget.setView({ state: "blocked", retryInMinutes: 14 }));
    expect(layer()?.dataset.cursoraLayer).toBe("modal");
  });

  it("switches views with setView", async () => {
    const widget = await mount();
    act(() => widget.setView({ state: "verified" }));
    expect(query(widget.shadowRoot).getByText("You're verified")).toBeInTheDocument();
  });

  it("reports the failed state's actions", async () => {
    const onTryAgain = vi.fn();
    const onTryAnotherWay = vi.fn();
    const { shadowRoot } = await mount({
      view: { state: "failed", attempt: 2, maxAttempts: 3 },
      onTryAgain,
      onTryAnotherWay,
    });
    const ui = query(shadowRoot);
    expect(ui.getByText("Attempt 2 of 3")).toBeInTheDocument();
    expect(ui.getByText(/One retry remains/)).toBeInTheDocument();

    await userEvent.click(ui.getByRole("button", { name: "Try again" }));
    await userEvent.click(ui.getByRole("button", { name: "Try another way" }));
    expect(onTryAgain).toHaveBeenCalledOnce();
    expect(onTryAnotherWay).toHaveBeenCalledOnce();
  });

  it("tells a risk block apart from used-up attempts", async () => {
    const { shadowRoot } = await mount({
      view: { state: "blocked", reason: "risk", retryInMinutes: 15 },
    });
    const ui = query(shadowRoot);

    expect(ui.getByRole("alert")).toBeInTheDocument();
    expect(ui.getByRole("heading", { name: "Temporarily blocked" })).toBeInTheDocument();
    expect(ui.getByText("Access is paused")).toBeInTheDocument();
    expect(ui.getByText("Try again in 15 minutes")).toBeInTheDocument();
    expect(ui.getByText(/Try again later or contact the site owner/)).toBeInTheDocument();
    expect(ui.queryByText(/failed attempts/i)).toBeNull();
    // Retrying cannot help before the block ends, and no support link was given.
    expect(ui.queryByRole("button")).toBeNull();
  });

  it("offers the site owner contact on a risk block only when the page provides one", async () => {
    const onContactSupport = vi.fn();
    const { shadowRoot } = await mount({
      view: { state: "blocked", reason: "risk", retryInMinutes: 1 },
      onContactSupport,
    });
    const ui = query(shadowRoot);
    expect(ui.getByText("Try again in 1 minute")).toBeInTheDocument();

    await userEvent.click(ui.getByRole("button", { name: "Contact the site owner" }));
    expect(onContactSupport).toHaveBeenCalledOnce();
  });

  it("keeps the attempts block as it was", async () => {
    const { shadowRoot } = await mount({ view: { state: "blocked", retryInMinutes: 14 } });
    const ui = query(shadowRoot);

    expect(ui.getByRole("alert")).toBeInTheDocument();
    expect(ui.getByText("Too many failed attempts")).toBeInTheDocument();
  });

  it("shows the block duration and reports retry", async () => {
    const onRetry = vi.fn();
    const { shadowRoot } = await mount({ view: { state: "blocked", retryInMinutes: 14 }, onRetry });
    const ui = query(shadowRoot);
    expect(ui.getByText("Try again in 14 minutes")).toBeInTheDocument();

    await userEvent.click(ui.getByRole("button", { name: "Retry" }));
    expect(onRetry).toHaveBeenCalledOnce();
  });
});
