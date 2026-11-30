"""The MVP endpoint stubs answer in the exact shapes of the contract (MVP decisions, section 3)."""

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
