from __future__ import annotations

import pytest

from app.atlas_web.sessions import SessionStore, validate_production_storage
from app.config import Settings


def test_retention_is_configured_from_environment(monkeypatch):
    monkeypatch.setenv("HOTELBOT_ATLAS_SESSION_TTL_SECONDS", "7776000")
    monkeypatch.setenv("HOTELBOT_ATLAS_MAX_SESSIONS", "7")
    settings = Settings(_env_file=None)
    assert settings.atlas_session_ttl_seconds == 90 * 86400
    assert settings.atlas_max_sessions == 7


def test_legacy_development_lifetime_is_not_silently_changed():
    settings = Settings(_env_file=None)
    assert settings.atlas_session_ttl_seconds == 2700


def test_production_requires_publisher_retention_choice():
    with pytest.raises(ValueError, match="TTL_SECONDS"):
        validate_production_storage(Settings(_env_file=None, env="prod", database_url="sqlite:////data/atlas.db"))


def test_production_requires_explicit_database():
    with pytest.raises(ValueError, match="DATABASE_URL"):
        validate_production_storage(Settings(_env_file=None, env="prod", atlas_session_ttl_seconds=86400))


@pytest.mark.parametrize("url", ["sqlite://", "sqlite:///:memory:", "sqlite:///./relative.db", "sqlite:////tmp/atlas.db?mode=memory&uri=true"])
def test_production_rejects_ephemeral_or_relative_sqlite(url):
    with pytest.raises(ValueError, match="persistent volume"):
        validate_production_storage(Settings(_env_file=None, env="prod", database_url=url, atlas_session_ttl_seconds=86400))


@pytest.mark.parametrize("url", ["sqlite:////var/lib/atlas/atlas.db", "postgresql+psycopg://user:secret@db/atlas"])
def test_production_accepts_explicit_durable_configuration(url):
    validate_production_storage(Settings(_env_file=None, env="prod", database_url=url, atlas_session_ttl_seconds=86400))


@pytest.mark.parametrize("kwargs", [{"ttl_seconds": 0}, {"ttl_seconds": -1}, {"max_sessions": 0}, {"max_sessions": True}])
def test_invalid_store_limits_fail_before_opening_database(kwargs):
    with pytest.raises(ValueError):
        SessionStore(**kwargs)
