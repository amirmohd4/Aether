from cryptography.fernet import Fernet
from datetime import datetime

from backend.database import SessionLocal
from backend.aether_core.persistence_models import AetherWorkerHeartbeatRecord
from backend.aether_core.case_store import DatabaseCaseStore

from backend.aether_core import routes


def _configure_controlled_release(monkeypatch):
    monkeypatch.setenv("AETHER_ENV", "staging")
    monkeypatch.setenv("DATABASE_URL", "postgresql://runtime:example@localhost:5432/aether")
    monkeypatch.setenv("AETHER_AUTH_MODE", "supabase")
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "test-only-service-key")
    monkeypatch.setenv("AETHER_ENCRYPTION_KEY", Fernet.generate_key().decode("ascii"))
    monkeypatch.setenv("AETHER_ENABLE_LEGACY_API", "false")
    monkeypatch.setenv("AETHER_ENABLE_PRODUCTION_CONNECTORS", "false")
    monkeypatch.delenv("AETHER_WORKER_DISABLED", raising=False)
    monkeypatch.delenv("AETHER_EMBED_WORKER", raising=False)
    monkeypatch.delenv("AETHER_WORKER_COMMAND", raising=False)

    # Tests share the local SQLite database. Clear prior worker state so each
    # readiness assertion proves only the heartbeat created by that test.
    DatabaseCaseStore().ensure_schema()
    with SessionLocal() as db:
        db.query(AetherWorkerHeartbeatRecord).delete()
        db.commit()

    monkeypatch.setattr(routes.document_store, "storage_ready", lambda: True)


def test_release_readiness_requires_an_explicit_worker_configuration(monkeypatch):
    _configure_controlled_release(monkeypatch)

    result = routes.release_readiness()

    assert result["checks"]["private_document_storage"] is True
    assert result["checks"]["worker_command_configured"] is False
    assert result["ready_for_controlled_mvp"] is False
    assert "Durable worker command is not configured" in result["controlled_mvp_blockers"]
    assert result["checks"]["worker_heartbeat_recent"] is False
    assert any("worker heartbeat" in item.lower() for item in result["controlled_mvp_blockers"])


def test_release_readiness_does_not_treat_worker_configuration_as_liveness(monkeypatch):
    _configure_controlled_release(monkeypatch)
    monkeypatch.setenv("AETHER_EMBED_WORKER", "true")

    result = routes.release_readiness()

    assert result["checks"]["worker_command_configured"] is True
    assert result["checks"]["worker_heartbeat_recent"] is False
    assert result["ready_for_controlled_mvp"] is False


def test_release_readiness_accepts_recent_successful_worker_heartbeat(monkeypatch):
    _configure_controlled_release(monkeypatch)
    monkeypatch.setenv("AETHER_EMBED_WORKER", "true")
    with SessionLocal() as db:
        db.add(AetherWorkerHeartbeatRecord(
            worker_id="test-worker",
            last_seen_at=datetime.utcnow(),
            last_success_at=datetime.utcnow(),
            last_error=None,
            processed_count=1,
        ))
        db.commit()

    result = routes.release_readiness()

    assert result["checks"]["worker_command_configured"] is True
    assert result["checks"]["worker_heartbeat_recent"] is True
    assert result["checks"]["synthetic_mode"] is True
    assert result["ready_for_controlled_mvp"] is True
