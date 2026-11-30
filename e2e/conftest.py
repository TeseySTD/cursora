import os

import pytest
from playwright.sync_api import Browser, BrowserContext


@pytest.fixture(scope="session")
def base_url() -> str:
    return os.getenv("E2E_BASE_URL", "http://localhost:8080").rstrip("/")


@pytest.fixture
def human_context(browser: Browser) -> BrowserContext:
    """A browser context that closely mimics a real user."""
    context = browser.new_context(
        viewport={"width": 1366, "height": 768},
        user_agent=(
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/131.0.0.0 Safari/537.36"
        ),
        locale="uk-UA",
    )
    # Removing the `webdriver` flag that Playwright sets by default
    context.add_init_script(
        "Object.defineProperty(navigator, 'webdriver', {get: () => undefined});"
    )
    yield context
    context.close()


@pytest.fixture
def bot_context(browser: Browser) -> BrowserContext:
    """Standard automated context (navigator.webdriver === true)."""
    context = browser.new_context(
        viewport={"width": 1280, "height": 720},
    )
    yield context
    context.close()
