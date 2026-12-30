from datetime import datetime, timedelta

from aether_core.task_queue import DurableTaskQueue


def test_queue_claim_and_complete_round_trip():
    queue = DurableTaskQueue(lease_seconds=60)
    row = queue.enqueue("queue-test-case", "task-a", {"value": 1})
    claim = queue.claim("queue-test-case")

    assert claim is not None
    assert claim.queue_id == row.id
    assert claim.case_id == "queue-test-case"
    assert claim.task_id == "task-a"
    assert claim.attempts == 1

    queue.complete(claim.queue_id, claim.worker_id)
    item = [x for x in queue.for_case("queue-test-case") if x["task_id"] == "task-a"][0]
    assert item["status"] == queue.COMPLETED
    assert item["locked_by"] is None


def test_queue_reclaims_expired_lease():
    queue = DurableTaskQueue(lease_seconds=60)
    queue.enqueue("queue-recovery-case", "task-a", {})
    claim = queue.claim("queue-recovery-case")
    assert claim is not None

    # Force the lease into the past through the repository model so the
    # recovery path can be tested deterministically without sleeping.
    from backend.database import SessionLocal
    from aether_core.persistence_models import AetherTaskQueueRecord

    with SessionLocal() as db:
        row = db.get(AetherTaskQueueRecord, claim.queue_id)
        row.lease_until = datetime.utcnow() - timedelta(seconds=1)
        db.commit()

    assert queue.reclaim_expired("queue-recovery-case") == 1
    reclaimed = queue.claim("queue-recovery-case")
    assert reclaimed is not None
    assert reclaimed.task_id == "task-a"
    assert reclaimed.attempts == 2


def test_usage_metering_is_idempotent_for_case_event():
    from aether_core.case_store import DatabaseCaseStore

    store = DatabaseCaseStore()
    first = store.record_usage(
        tenant_id="meter-tenant",
        case_id="meter-case-001",
        customer_type="bank",
        event_type="case_completed",
        unit_type="outcome",
        units=1,
    )
    second = store.record_usage(
        tenant_id="meter-tenant",
        case_id="meter-case-001",
        customer_type="bank",
        event_type="case_completed",
        unit_type="outcome",
        units=1,
    )

    assert first["id"] == second["id"]
    usage = store.usage_summary("meter-tenant", event_type="case_completed")
    assert usage["usage"][0]["units"] == 1


def test_stale_worker_cannot_complete_or_fail_reclaimed_lease():
    queue = DurableTaskQueue(lease_seconds=60, worker_id="worker-old")
    queue.enqueue("queue-fencing-case", "task-a", {})
    old_claim = queue.claim("queue-fencing-case")
    assert old_claim is not None

    from backend.database import SessionLocal
    from aether_core.persistence_models import AetherTaskQueueRecord

    with SessionLocal() as db:
        row = db.get(AetherTaskQueueRecord, old_claim.queue_id)
        row.lease_until = datetime.utcnow() - timedelta(seconds=1)
        db.commit()

    assert queue.reclaim_expired("queue-fencing-case") == 1
    assert queue.reclaim_expired("queue-fencing-case") == 0

    new_queue = DurableTaskQueue(lease_seconds=60, worker_id="worker-new")
    new_claim = new_queue.claim("queue-fencing-case")
    assert new_claim is not None
    assert new_claim.attempts == 2

    from aether_core.task_queue import LeaseLostError
    import pytest

    with pytest.raises(LeaseLostError):
        queue.complete(old_claim.queue_id, old_claim.worker_id)
    with pytest.raises(LeaseLostError):
        queue.fail(old_claim.queue_id, "stale failure", worker_id=old_claim.worker_id)

    item = queue.for_case("queue-fencing-case")[0]
    assert item["status"] == queue.RUNNING
    assert item["locked_by"] == "worker-new"


def test_live_lease_cannot_be_reclaimed():
    queue = DurableTaskQueue(lease_seconds=60, worker_id="worker-live")
    queue.enqueue("queue-live-case", "task-a", {})
    claim = queue.claim("queue-live-case")
    assert claim is not None
    assert queue.reclaim_expired("queue-live-case") == 0
    queue.assert_lease(claim.queue_id, claim.worker_id)


def test_task_lease_renewal_extends_live_owner():
    queue = DurableTaskQueue(lease_seconds=60, worker_id="renew-owner")
    queue.enqueue("renew-case", "task-a", {})
    claim = queue.claim("renew-case")
    assert claim is not None
    assert queue.renew(claim.queue_id, claim.worker_id, 180)
    queue.assert_lease(claim.queue_id, claim.worker_id)




def test_expired_or_reclaimed_owner_cannot_renew_lease():
    import pytest
    from aether_core.task_queue import LeaseLostError

    queue = DurableTaskQueue(lease_seconds=60, worker_id="renew-stale")
    queue.enqueue("renew-stale-case", "task-a", {})
    claim = queue.claim("renew-stale-case")
    assert claim is not None

    from backend.database import SessionLocal
    from aether_core.persistence_models import AetherTaskQueueRecord

    with SessionLocal() as db:
        row = db.get(AetherTaskQueueRecord, claim.queue_id)
        row.lease_until = datetime.utcnow() - timedelta(seconds=1)
        db.commit()

    assert not queue.renew(claim.queue_id, claim.worker_id, 180)
    with pytest.raises(LeaseLostError):
        queue.assert_lease(claim.queue_id, claim.worker_id)


def test_stale_worker_cannot_commit_terminal_checkpoint():
    from types import SimpleNamespace
    import pytest
    from aether_core.domain import TaskStatus
    from aether_core.task_queue import LeaseLostError
    from backend.database import SessionLocal
    from aether_core.persistence_models import AetherTaskQueueRecord, AetherTaskCheckpointRecord

    queue = DurableTaskQueue(lease_seconds=60, worker_id="checkpoint-stale")
    queue.enqueue("checkpoint-stale-case", "task-a", {})
    claim = queue.claim("checkpoint-stale-case")
    assert claim is not None

    with SessionLocal() as db:
        row = db.get(AetherTaskQueueRecord, claim.queue_id)
        row.lease_until = datetime.utcnow() - timedelta(seconds=1)
        db.commit()

    assert queue.reclaim_expired("checkpoint-stale-case") == 1
    task = SimpleNamespace(
        definition=SimpleNamespace(id="task-a"),
        status=TaskStatus.COMPLETED,
        result={"stale": True},
        evidence=[],
        error=None,
        started_at=None,
        completed_at=None,
        attempts=1,
        idempotency_key="checkpoint-stale-case:task-a",
    )
    with pytest.raises(LeaseLostError):
        queue.complete_with_checkpoint(
            claim.queue_id, claim.worker_id, "checkpoint-stale-case", task
        )

    with SessionLocal() as db:
        checkpoint = db.query(AetherTaskCheckpointRecord).filter_by(
            case_id="checkpoint-stale-case", task_id="task-a"
        ).one_or_none()
        queue_row = db.get(AetherTaskQueueRecord, claim.queue_id)
        assert checkpoint is None
        assert queue_row.status == queue.READY



def test_case_lease_uses_utc_aware_timestamps():
    from aether_core.case_store import DatabaseCaseStore

    store = DatabaseCaseStore()
    assert store.try_claim_case("case-lease-timezone-test", "worker-a", lease_seconds=60)
    # Reclaim/renew by the same owner must compare the persisted lease safely.
    assert store.try_claim_case("case-lease-timezone-test", "worker-a", lease_seconds=60)
    assert store.heartbeat_case("case-lease-timezone-test", "worker-a", lease_seconds=60)
    store.release_case("case-lease-timezone-test", "worker-a")
