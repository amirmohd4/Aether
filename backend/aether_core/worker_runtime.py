from __future__ import annotations

import os
import socket
import time
from datetime import datetime
from typing import Any, Dict

from .admin_action_queue import AdminActionQueue
from .engine import AetherExecutionEngine
from .notifications import NotificationService
from backend.database import SessionLocal
from .persistence_models import AetherWorkerHeartbeatRecord


class AetherWorkerRuntime:
    """Operational worker for cases, internal actions, and notifications."""

    def __init__(self, engine: AetherExecutionEngine | None = None) -> None:
        self.engine = engine or AetherExecutionEngine()
        self.notifications = NotificationService(SessionLocal)
        self.admin_actions = AdminActionQueue()
        self.worker_id = os.getenv(
            "AETHER_WORKER_ID",
            f"{socket.gethostname()}:{os.getpid()}",
        )

    def _record_heartbeat(self, processed_count: int = 0, error: str | None = None) -> None:
        now = datetime.utcnow()
        with SessionLocal() as db:
            row = db.get(AetherWorkerHeartbeatRecord, self.worker_id)
            if row is None:
                row = AetherWorkerHeartbeatRecord(worker_id=self.worker_id)
                db.add(row)
            row.last_seen_at = now
            row.last_error = error
            if error is None:
                row.last_success_at = now
                row.processed_count = max(0, int(processed_count))
            db.commit()

    def run_once(self, limit: int = 25) -> Dict[str, Any]:
        safe_limit = max(1, min(limit, 100))
        candidates = self.engine.store.list(limit=safe_limit)
        processed = []
        for summary in candidates:
            if summary.get("status") not in {"executing", "waiting", "exception"}:
                continue

            case_id = summary["case_id"]
            if not self.engine.store.try_claim_case(
                case_id,
                self.worker_id,
                lease_seconds=300,
            ):
                continue

            try:
                case = self.engine.execute_until_pause(
                    case_id,
                    lease_owner=self.worker_id,
                    lease_seconds=300,
                )
                processed.append({
                    "case_id": case.case_id,
                    "status": case.status,
                })
            except Exception as exc:
                processed.append({
                    "case_id": case_id,
                    "status": "error",
                    "error": str(exc),
                })
            finally:
                self.engine.store.release_case(case_id, self.worker_id)

        # Approved administrative actions create durable internal work items.
        # This is deliberately part of the existing worker: no separate
        # GitHub Actions URL/token is required, and no external government
        # connector or statutory action is invoked here.
        admin_action_error = None
        try:
            admin_action_dispatch = self.admin_actions.dispatch(limit=safe_limit)
        except Exception as exc:
            admin_action_error = f"{type(exc).__name__}: {exc}"[:1000]
            admin_action_dispatch = {
                "inspected": 0,
                "dispatched": 0,
                "failed_or_exhausted": 1,
                "error": admin_action_error,
            }

        notification_dispatch = self.notifications.dispatch_queued()
        failures = [
            item for item in processed
            if item.get("status") == "error"
        ]
        heartbeat_errors = []
        if failures:
            failed_cases = ", ".join(item["case_id"] for item in failures[:5])
            heartbeat_errors.append(
                f"{len(failures)} case execution failure(s): {failed_cases}"
            )
        if admin_action_error:
            heartbeat_errors.append(f"administrative action dispatch failed: {admin_action_error}")
        heartbeat_error = "; ".join(heartbeat_errors)[:1000] or None
        self._record_heartbeat(
            processed_count=len(processed) - len(failures),
            error=heartbeat_error,
        )
        return {
            "processed": processed,
            "count": len(processed),
            "failed": len(failures),
            "admin_actions": admin_action_dispatch,
            "notifications": notification_dispatch,
        }

    def run_forever(self, interval_seconds: int = 5) -> None:
        while True:
            try:
                self.run_once()
            except Exception as exc:
                try:
                    self._record_heartbeat(error=f"{type(exc).__name__}: {exc}"[:1000])
                except Exception as heartbeat_exc:
                    print(f"[Aether Worker] heartbeat failure: {heartbeat_exc}")
                print(f"[Aether Worker] tick failed: {exc}")
            time.sleep(max(1, interval_seconds))
