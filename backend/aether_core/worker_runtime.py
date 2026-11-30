from __future__ import annotations

import os
import socket
import time
from datetime import datetime
from typing import Any, Dict

from .engine import AetherExecutionEngine
from .notifications import NotificationService
from backend.database import SessionLocal
from .persistence_models import AetherWorkerHeartbeatRecord


class AetherWorkerRuntime:
    """Operational worker with durable case leases and notification dispatch."""

    def __init__(self, engine: AetherExecutionEngine | None = None) -> None:
        self.engine = engine or AetherExecutionEngine()
        self.notifications = NotificationService(SessionLocal)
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
        candidates = self.engine.store.list(limit=max(1, min(limit, 100)))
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

        dispatch = self.notifications.dispatch_queued()
        failures = [
            item for item in processed
            if item.get("status") == "error"
        ]
        heartbeat_error = None
        if failures:
            failed_cases = ", ".join(item["case_id"] for item in failures[:5])
            heartbeat_error = (
                f"{len(failures)} case execution failure(s): {failed_cases}"
            )[:1000]
        self._record_heartbeat(
            processed_count=len(processed) - len(failures),
            error=heartbeat_error,
        )
        return {
            "processed": processed,
            "count": len(processed),
            "failed": len(failures),
            "notifications": dispatch,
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
