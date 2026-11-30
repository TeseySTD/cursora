"""The MVP endpoint stubs answer in the exact shapes of the contract (MVP decisions, section 3)."""

from datetime import date, timedelta

from httpx import AsyncClient

DECISIONS = {"allow", "challenge", "block"}
STATES = {"new", "challenge_required", "verified", "blocked"}


async def test_risk_assess(client: AsyncClient) -> None:
    response = await client.post("/v1/risk/assess", json={"stage": "initial"})
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"decision", "state"}
    assert body["decision"] in DECISIONS
    assert body["state"] in STATES


async def test_risk_assess_accepts_widget_signals(client: AsyncClient) -> None:
    signals = [
        {"type": "move", "t": 10, "x": 1, "y": 2, "pointer": "mouse"},
        {"type": "click", "t": 20, "x": 1, "y": 2, "button": 0, "pointer": "mouse"},
    ]
    response = await client.post("/v1/risk/assess", json={"stage": "checkbox", "signals": signals})
    assert response.status_code == 200


async def test_risk_assess_rejects_the_challenge_stage(client: AsyncClient) -> None:
    response = await client.post("/v1/risk/assess", json={"stage": "challenge"})
    assert response.status_code == 422


async def test_issue_challenge(client: AsyncClient) -> None:
    response = await client.post("/v1/challenges")
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"id", "width", "height", "tolerance", "route"}
    assert (body["width"], body["height"], body["tolerance"]) == (320, 160, 22)
    assert len(body["route"]) == 4
    assert all(len(point) == 2 for point in body["route"])


async def test_answer_challenge(client: AsyncClient) -> None:
    trajectory = [{"t": 0, "x": 20, "y": 20}, {"t": 900, "x": 300, "y": 140}]
    response = await client.post("/v1/challenges/1/answer", json={"trajectory": trajectory})
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"decision", "state", "attempts_left"}
    assert body["decision"] in DECISIONS
    assert body["state"] in STATES
    assert isinstance(body["attempts_left"], int)


async def test_answer_challenge_needs_a_trajectory(client: AsyncClient) -> None:
    assert (await client.post("/v1/challenges/1/answer", json={})).status_code == 422


def assert_site(body: dict[str, object]) -> None:
    assert set(body) == {"id", "name", "site_key", "sensitivity"}
    assert isinstance(body["id"], int)
    assert isinstance(body["sensitivity"], int)


async def test_list_sites(client: AsyncClient) -> None:
    response = await client.get("/v1/sites")
    assert response.status_code == 200
    sites = response.json()
    assert sites
    for site in sites:
        assert_site(site)


async def test_get_site(client: AsyncClient) -> None:
    response = await client.get("/v1/sites/7")
    assert response.status_code == 200
    assert_site(response.json())
    assert response.json()["id"] == 7


async def test_patch_site(client: AsyncClient) -> None:
    response = await client.patch("/v1/sites/1", json={"sensitivity": 80})
    assert response.status_code == 200
    assert_site(response.json())
    assert response.json()["sensitivity"] == 80


async def test_patch_site_validates_sensitivity(client: AsyncClient) -> None:
    for sensitivity in (-1, 101):
        response = await client.patch("/v1/sites/1", json={"sensitivity": sensitivity})
        assert response.status_code == 422


async def test_insights_summary(client: AsyncClient) -> None:
    response = await client.get("/v1/insights/summary", params={"site_id": 1, "days": 3})
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"total", "allow", "challenge", "block", "daily"}
    assert len(body["daily"]) == 3
    days = [date.fromisoformat(day["date"]) for day in body["daily"]]
    assert days == sorted(days)
    assert days[-1] - days[0] == timedelta(days=2)
    for day in body["daily"]:
        assert set(day) == {"date", "allow", "challenge", "block"}
    assert body["total"] == body["allow"] + body["challenge"] + body["block"]
    assert body["allow"] == sum(day["allow"] for day in body["daily"])


async def test_insights_summary_defaults_to_seven_days(client: AsyncClient) -> None:
    response = await client.get("/v1/insights/summary", params={"site_id": 1})
    assert len(response.json()["daily"]) == 7


async def test_insights_summary_needs_a_site(client: AsyncClient) -> None:
    assert (await client.get("/v1/insights/summary")).status_code == 422
