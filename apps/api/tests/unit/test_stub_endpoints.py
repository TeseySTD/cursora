"""The MVP endpoint stubs answer in the exact shapes of the contract (MVP decisions, section 3).

POST /v1/risk/assess is no longer a stub: see test_assess_api.py.
"""

from httpx import AsyncClient

DECISIONS = {"allow", "challenge", "block"}
STATES = {"new", "challenge_required", "verified", "blocked"}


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
