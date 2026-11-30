import math
import random
import re
import time
from playwright.sync_api import BrowserContext, Page

# --- CONFIG: update after merging the PR from @geturasshere and @yelyzaaveta ---
PUBLIC_PATH = "/"
PROTECTED_PATH = "/protected/"
CHALLENGE_URL_PART = "challenge"  # part of the URL after a 401 redirect
BLOCKED_URL_PART = "block"        # part of the URL after 403

# Widget and page selectors (clarify with @yelyzaaveta and @geturasshere)
CHALLENGE_UI_SELECTOR = "[data-state='checkbox'], [data-state='captcha'], canvas"
BLOCK_STATE_SELECTOR = "[data-state='block']"
BLOCK_TEXT_PATTERN = re.compile(r"blocked|заблоковано|403", re.IGNORECASE)
PROTECTED_CONTENT_SELECTOR = "body"  # after merging the demo site, replace with "main, h1"



def simulate_human_behavior(page: Page) -> None:
    """Simulates non-linear mouse movement, including micro-pauses and scrolling."""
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
    """Simulates a bot: instantaneous movement along a perfectly straight line, without pauses."""
    page.mouse.move(100, 100)
    page.mouse.move(600, 600, steps=5)


def test_human_reaches_protected_page(
    human_context: BrowserContext, base_url: str
) -> None:
    """A user visits /, generates valid signals, and ends up at /protected/."""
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
    """A bot using WebDriver with linear movements encounters a challenge or a block."""
    page = bot_context.new_page()

    page.goto(f"{base_url}{PUBLIC_PATH}", wait_until="domcontentloaded")
    simulate_bot_behavior(page)
    page.wait_for_timeout(800)

    protected_resp = page.goto(f"{base_url}{PROTECTED_PATH}", wait_until="domcontentloaded")
    status = protected_resp.status if protected_resp else 0
    current_url = page.url.lower()

    is_challenged_or_blocked_by_http = status in (401, 403)
    is_redirected_to_gate = (
        CHALLENGE_URL_PART in current_url or BLOCKED_URL_PART in current_url
    )
    block_locator = page.locator(BLOCK_STATE_SELECTOR).or_(
        page.get_by_text(BLOCK_TEXT_PATTERN)
    )
    has_widget_gate_ui = (
        page.locator(CHALLENGE_UI_SELECTOR).count() > 0
        or block_locator.count() > 0
    )

    assert (
        is_challenged_or_blocked_by_http
        or is_redirected_to_gate
        or has_widget_gate_ui
    ), f"Очікувався challenge або block для бота, але отримано status={status}, url={page.url}"


def test_bot_direct_hit_without_signals_is_stopped(
    bot_context: BrowserContext, base_url: str
) -> None:
    """If a bot accesses /protected/ directly without first visiting /, it is denied access to the page."""
    page = bot_context.new_page()
    response = page.goto(f"{base_url}{PROTECTED_PATH}", wait_until="domcontentloaded")
    status = response.status if response else 0

    assert (
        status in (401, 403) or PROTECTED_PATH not in page.url
    ), f"Очікувався 401/403 або редірект для бота без сигналів, але отримано status={status}, url={page.url}"
