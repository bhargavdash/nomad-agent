"""Tests for Cloud Run / Cloud Tasks contract: auth headers, sync mode, Redis ping."""

from __future__ import annotations

from unittest.mock import AsyncMock

import fakeredis.aioredis
import pytest
from fastapi.testclient import TestClient

import app.auth as auth_mod
import app.cache as cache_mod
import app.routes.refine as refine_route
import app.routes.research as research_route
import app.routes.trending as trending_route
from app.main import app

_TEST_SECRET = "test-internal-secret-123456"

_TRIP_PAYLOAD = {
    "trip_id": "11111111-1111-1111-1111-111111111111",
    "user_id": "22222222-2222-2222-2222-222222222222",
    "destination": "Goa, India",
    "duration_days": 3,
    "travelers": "2",
    "vibes": ["Beach"],
    "accommodation": "Budget Hotel",
    "pace": "Balanced",
    "budget": "Medium",
}

_REFINE_PAYLOAD = {
    **_TRIP_PAYLOAD,
    "instruction": "Add a sunset cafe on Day 1",
    "current_itinerary": {"days": []},
    "locked_stop_ids": [],
}


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setattr(auth_mod.settings, "INTERNAL_AGENT_SECRET", _TEST_SECRET)
    monkeypatch.setattr(auth_mod.settings, "AGENT_EXECUTION_MODE", "auto")
    return TestClient(app)


# --- Internal secret auth ----------------------------------------------------


def test_x_internal_secret_allows_coexisting_oidc_bearer(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    mock_run = AsyncMock()
    monkeypatch.setattr(research_route, "_run_and_persist", mock_run)

    res = client.post(
        "/agent/research",
        json=_TRIP_PAYLOAD,
        headers={
            "Authorization": "Bearer fake-cloud-run-oidc-token",
            "X-Internal-Secret": _TEST_SECRET,
        },
    )
    assert res.status_code == 202
    assert res.json() == {"accepted": True, "trip_id": _TRIP_PAYLOAD["trip_id"]}
    mock_run.assert_awaited_once()


def test_bearer_fallback_still_works(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    mock_run = AsyncMock()
    monkeypatch.setattr(research_route, "_run_and_persist", mock_run)

    res = client.post(
        "/agent/research",
        json=_TRIP_PAYLOAD,
        headers={"Authorization": f"Bearer {_TEST_SECRET}"},
    )
    assert res.status_code == 202
    mock_run.assert_awaited_once()


def test_missing_or_wrong_secret_returns_401(client: TestClient) -> None:
    assert client.post("/agent/research", json=_TRIP_PAYLOAD).status_code == 401
    assert (
        client.post(
            "/agent/research",
            json=_TRIP_PAYLOAD,
            headers={"X-Internal-Secret": "wrong-secret"},
        ).status_code
        == 401
    )
    assert (
        client.post(
            "/agent/research",
            json=_TRIP_PAYLOAD,
            headers={
                "X-Internal-Secret": "wrong-secret",
                "Authorization": f"Bearer {_TEST_SECRET}",
            },
        ).status_code
        == 401
    )


# --- Health & Redis keep-alive ping -----------------------------------------


def test_health_does_not_ping_redis_by_default(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    mock_ping = AsyncMock(return_value="ok")
    monkeypatch.setattr(cache_mod, "ping", mock_ping)

    res = client.get("/agent/health")
    assert res.status_code == 200
    assert res.json() == {"status": "ok", "service": "nomad-agent"}
    mock_ping.assert_not_awaited()


def test_health_redis_ping_ok(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = fakeredis.aioredis.FakeRedis(decode_responses=True)
    monkeypatch.setattr(cache_mod, "_get_client", lambda: fake)

    res = client.get("/agent/health?redis=1")
    assert res.status_code == 200
    assert res.json() == {"status": "ok", "service": "nomad-agent", "redis": "ok"}


def test_health_redis_ping_disabled(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cache_mod, "_get_client", lambda: None)

    res = client.get("/agent/health?redis=1")
    assert res.status_code == 200
    assert res.json() == {"status": "ok", "service": "nomad-agent", "redis": "disabled"}


# --- Sync vs background mode (Cloud Tasks vs local dev) ---------------------


def test_research_sync_with_cloudtasks_header(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    mock_run = AsyncMock()
    monkeypatch.setattr(research_route, "_run_and_persist", mock_run)

    res = client.post(
        "/agent/research",
        json=_TRIP_PAYLOAD,
        headers={
            "X-Internal-Secret": _TEST_SECRET,
            "X-CloudTasks-TaskName": "task-123",
        },
    )
    assert res.status_code == 200
    assert res.json() == {"completed": True, "trip_id": _TRIP_PAYLOAD["trip_id"]}
    mock_run.assert_awaited_once()


def test_research_sync_with_env_override(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(auth_mod.settings, "AGENT_EXECUTION_MODE", "sync")
    mock_run = AsyncMock()
    monkeypatch.setattr(research_route, "_run_and_persist", mock_run)

    res = client.post(
        "/agent/research",
        json=_TRIP_PAYLOAD,
        headers={"X-Internal-Secret": _TEST_SECRET},
    )
    assert res.status_code == 200
    assert res.json() == {"completed": True, "trip_id": _TRIP_PAYLOAD["trip_id"]}
    mock_run.assert_awaited_once()


def test_refine_background_vs_sync(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    mock_refine = AsyncMock()
    monkeypatch.setattr(refine_route, "_refine_and_persist", mock_refine)

    bg_res = client.post(
        "/agent/refine",
        json=_REFINE_PAYLOAD,
        headers={"X-Internal-Secret": _TEST_SECRET},
    )
    assert bg_res.status_code == 202
    assert bg_res.json() == {
        "accepted": True,
        "trip_id": _REFINE_PAYLOAD["trip_id"],
        "mode": "refine",
    }

    sync_res = client.post(
        "/agent/refine",
        json=_REFINE_PAYLOAD,
        headers={
            "X-Internal-Secret": _TEST_SECRET,
            "X-CloudTasks-TaskName": "task-456",
        },
    )
    assert sync_res.status_code == 200
    assert sync_res.json() == {
        "completed": True,
        "trip_id": _REFINE_PAYLOAD["trip_id"],
        "mode": "refine",
    }
    assert mock_refine.await_count == 2


def test_trending_background_vs_sync(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    mock_refresh = AsyncMock()
    monkeypatch.setattr(trending_route, "_run_refresh", mock_refresh)

    bg_res = client.post(
        "/agent/trending-refresh",
        json={"season_key": "winter-2026"},
        headers={"X-Internal-Secret": _TEST_SECRET},
    )
    assert bg_res.status_code == 202
    assert bg_res.json() == {"accepted": True, "season_key": "winter-2026"}

    sync_res = client.post(
        "/agent/trending-refresh",
        json={"season_key": "winter-2026"},
        headers={
            "X-Internal-Secret": _TEST_SECRET,
            "X-CloudTasks-TaskName": "task-789",
        },
    )
    assert sync_res.status_code == 200
    assert sync_res.json() == {"completed": True, "season_key": "winter-2026"}
    assert mock_refresh.await_count == 2
