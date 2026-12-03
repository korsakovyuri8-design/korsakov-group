from __future__ import annotations

import hashlib

from sqlalchemy import select

from app.atlas_web.sessions import SessionStore
from app.db.models import AtlasWebSession, Trip


class Clock:
    def __init__(self) -> None:
        self.t = 1_000_000.0

    def __call__(self) -> float:
        return self.t


def test_session_rehydrates_after_store_restart(tmp_path):
    clock = Clock()
    path = tmp_path / "atlas.db"
    url = f"sqlite:///{path}"

    first = SessionStore(
        database_url=url,
        clock=clock,
    )

    created = first.create(
        clock_mode="live",
        client_timezone="Europe/Podgorica",
    )

    token = created.token
    trip_id = created.trip_id

    first.close()

    second = SessionStore(
        database_url=url,
        clock=clock,
    )

    restored = second.get(token)

    assert restored is not None
    assert restored.trip_id == trip_id
    assert restored.client_timezone == "Europe/Podgorica"
    assert restored.db.get(Trip, trip_id) is not None

    row = restored.db.scalar(
        select(AtlasWebSession).where(
            AtlasWebSession.trip_id == trip_id
        )
    )

    assert row is not None
    assert row.token_hash == hashlib.sha256(
        token.encode("utf-8")
    ).hexdigest()

    assert row.token_hash != token

    second.close()


def test_ttl_survives_store_restart(tmp_path):
    clock = Clock()
    path = tmp_path / "atlas.db"
    url = f"sqlite:///{path}"

    first = SessionStore(
        database_url=url,
        ttl_seconds=45 * 60,
        clock=clock,
    )

    token = first.create().token
    first.close()

    clock.t += 45 * 60 + 1

    second = SessionStore(
        database_url=url,
        ttl_seconds=45 * 60,
        clock=clock,
    )

    assert second.get(token) is None

    second.close()


def test_default_app_store_uses_configured_database_url(
    monkeypatch,
):
    from types import SimpleNamespace
    from unittest.mock import Mock

    from app.atlas_web import app as atlas_app

    seen = {}

    class FakeStore:
        factory = Mock()  # Revenue ingestion uses the store's independent DB factory.

        def __init__(self, **kwargs):
            seen.update(kwargs)

    monkeypatch.setattr(
        atlas_app,
        "SessionStore",
        FakeStore,
    )
    monkeypatch.setattr(
        atlas_app,
        "get_settings",
        lambda: SimpleNamespace(
            database_url="sqlite:///configured-atlas.db",
            env="dev",
            atlas_session_ttl_seconds=90 * 24 * 60 * 60,
            atlas_max_sessions=50,
        ),
    )
    monkeypatch.setattr(
        atlas_app,
        "_page_template",
        lambda: "",
    )

    atlas_app.create_app()

    assert seen == {
        "database_url": "sqlite:///configured-atlas.db",
        "ttl_seconds": 90 * 24 * 60 * 60,
        "max_sessions": 50,
    }


def test_trip_survives_next_day_and_process_restart_with_configured_retention(tmp_path):
    from fastapi.testclient import TestClient
    from app.atlas_web.app import create_app

    clock = Clock()
    url = f"sqlite:///{tmp_path / 'atlas.db'}"
    first = SessionStore(database_url=url, clock=clock, ttl_seconds=90 * 86400)
    try:
        with TestClient(create_app(store=first)) as client:
            result = client.post("/demo/import", json={"sample": "flight"}).json()
            token = result["session"]
            original_items = result["trip"]["items"]
    finally:
        first.close()
    clock.t += 86400
    second = SessionStore(database_url=url, clock=clock, ttl_seconds=90 * 86400)
    try:
        with TestClient(create_app(store=second)) as client:
            response = client.get("/demo/trip", headers={"Authorization": f"Bearer {token}"})
            assert response.status_code == 200
            assert response.json()["trip"]["items"] == original_items
            assert client.post("/demo/reset", json={"session": token}).json()["ok"] is True
    finally:
        second.close()
    third = SessionStore(database_url=url, clock=clock, ttl_seconds=90 * 86400)
    try:
        assert third.get(token) is None
        with third.factory() as db:
            assert list(db.scalars(select(Trip))) == []
    finally:
        third.close()


def test_cache_capacity_never_deletes_durable_trips(tmp_path):
    store = SessionStore(database_url=f"sqlite:///{tmp_path / 'atlas.db'}", max_sessions=1)
    try:
        first = store.create()
        first_token, first_id = first.token, first.trip_id
        second = store.create()
        second_token, second_id = second.token, second.trip_id
        assert len(store) == 1
        assert store.get(first_token).trip_id == first_id
        assert store.get(second_token).trip_id == second_id
        with store.factory() as db:
            assert len(list(db.scalars(select(Trip)))) == 2
    finally:
        store.close()


def test_another_worker_delete_revokes_cached_access(tmp_path):
    url = f"sqlite:///{tmp_path / 'atlas.db'}"
    first, second = SessionStore(database_url=url), SessionStore(database_url=url)
    try:
        created = first.create()
        token = created.token
        assert first.get(token) is not None
        assert second.drop(token) is True
        assert first.get(token) is None
    finally:
        first.close()
        second.close()


def test_other_worker_activity_prevents_stale_cache_expiry(tmp_path):
    clock = Clock()
    url = f"sqlite:///{tmp_path / 'atlas.db'}"
    first = SessionStore(database_url=url, ttl_seconds=60, clock=clock)
    second = SessionStore(database_url=url, ttl_seconds=60, clock=clock)
    try:
        token = first.create().token
        clock.t += 50
        assert second.get(token) is not None
        clock.t += 20
        assert first.get(token) is not None
    finally:
        first.close()
        second.close()
