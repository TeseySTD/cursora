import math
import random
import re
import time
from playwright.sync_api import BrowserContext, Page

# --- CONFIG: update after merging PRs from @geturasshere and @yelyzaaveta ---
# TODO(team): aligns with current sprint Nginx /gate/check (204/401/403) + /protected/ MVP flow;
# re-target to token-verified action (e.g. form POST) once ADR 0002 lands.
PUBLIC_PATH = "/"
PROTECTED_PATH = "/protected/"
CHALLENGE_URL_PART = "challenge"  # URL fragment after 401 redirect
BLOCKED_URL_PART = "block"        # URL fragment after 403 redirect

# Scope selectors to the widget host or block page to prevent false positives
WIDGET_HOST_SELECTOR = "#cursora-widget, [data-cursora-widget]"
CHALLENGE_UI_SELECTOR = (
    f"{WIDGET_HOST_SELECTOR} [data-state='checkbox'], "
    f"{WIDGET_HOST_SELECTOR} [data-state='captcha'], "
    f"{WIDGET_HOST_SELECTOR} canvas"
)
BLOCK_STATE_SELECTOR = (
    f"{WIDGET_HOST_SELECTOR} [data-state='block'], [data-cursora-block]"
)
BLOCK_HEADING_PATTERN = re.compile(
    r"^(access\s+denied|blocked|заблоковано|403(\s+forbidden)?)$", re.IGNORECASE
)
PROTECTED_CONTENT_SELECTOR = "body"  # update to "main, h1" once demo site lands
# ---------------------------------------------------------------------------


def simulate_human_behavior(page: Page) -> None:
    """Emulate a non-linear human mouse trajectory with micro-pauses and scrolling."""
    start_x, start_y = 180.0, 220.0
    end_x, end_y = 740.0, 490.0
    steps = 35

    page.mouse.move(start_x, start_y)
    for i in range(1, steps + 1):
        t = i / steps
        curve_offset = math.sin(t * math.pi) * 45.0
        jitter_x = random.uniform(-3.0, 3.0)
        jitter_y = random.uniform(-3.0, 3.0)

        x = start_x + (end_x - start_x) * t + jitter_x
        y = start_y + (end_y - start_y) * t + curve_offset + jitter_y

        page.mouse.move(x, y)
        time.sleep(random.uniform(0.015, 0.045))

    time.sleep(random.uniform(0.3, 0.6))
    page.mouse.wheel(0, 160)
    time.sleep(random.uniform(0.4, 0.8))


def simulate_bot_behavior(page: Page) -> None:
    """Emulate an automated bot moving in an instant straight line without pauses."""
    page.mouse.move(100, 100)
    page.mouse.move(600, 600, steps=5)


def _is_challenged_or_blocked(page: Page, status: int) -> bool:
    """Verify the request was intercepted with a 401 challenge or 403 block."""
    current_url = page.url.lower()
    is_denial_status = status in (401, 403)
    is_gate_redirect = (
        CHALLENGE_URL_PART in current_url or BLOCKED_URL_PART in current_url
    )
    block_locator = page.locator(BLOCK_STATE_SELECTOR).or_(
        page.get_by_role("heading", name=BLOCK_HEADING_PATTERN)
    )
    has_gate_ui = (
        page.locator(CHALLENGE_UI_SELECTOR).count() > 0
        or block_locator.count() > 0
    )
    return is_denial_status or is_gate_redirect or has_gate_ui


def test_human_reaches_protected_page(
    human_context: BrowserContext, base_url: str
) -> None:
    """A human visits /, generates natural signals, and reaches /protected/."""
    page = human_context.new_page()

    response = page.goto(f"{base_url}{PUBLIC_PATH}", wait_until="networkidle")
    assert response is not None and response.status < 400

    simulate_human_behavior(page)
    page.wait_for_timeout(1500)

    protected_resp = page.goto(f"{base_url}{PROTECTED_PATH}", wait_until="networkidle")
    assert protected_resp is not None

    assert protected_resp.status == 200
    assert PROTECTED_PATH in page.url
    assert CHALLENGE_URL_PART not in page.url
    assert page.locator(PROTECTED_CONTENT_SELECTOR).first.is_visible()


def test_bot_gets_challenge_or_block(
    bot_context: BrowserContext, base_url: str
) -> None:
    """A bot with webdriver and linear mouse movements receives a challenge or block."""
    page = bot_context.new_page()

    page.goto(f"{base_url}{PUBLIC_PATH}", wait_until="domcontentloaded")
    simulate_bot_behavior(page)
    page.wait_for_timeout(800)

    protected_resp = page.goto(f"{base_url}{PROTECTED_PATH}", wait_until="domcontentloaded")
    status = protected_resp.status if protected_resp else 0

    assert _is_challenged_or_blocked(
        page, status
    ), f"Expected challenge or block for bot, got status={status}, url={page.url}"


def test_bot_direct_hit_without_signals_is_stopped(
    bot_context: BrowserContext, base_url: str
) -> None:
    """Direct navigation to /protected/ without visiting / does not grant access."""
    page = bot_context.new_page()
    response = page.goto(f"{base_url}{PROTECTED_PATH}", wait_until="domcontentloaded")
    status = response.status if response else 0

    assert _is_challenged_or_blocked(
        page, status
    ), f"Expected 401/403 or gate redirect for bot without signals, got status={status}, url={page.url}"
