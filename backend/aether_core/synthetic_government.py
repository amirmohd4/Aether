from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from typing import Any, Dict


@dataclass
class SyntheticRequest:
    request_id: str
    department: str
    operation: str
    payload: Dict[str, Any]
    status: str = "completed"
    result: Dict[str, Any] | None = None
    attempts: int = 0


class SyntheticGovernmentSystem:
    """Deterministic simulator. Synthetic responses are never authoritative."""

    def __init__(self) -> None:
        self._requests: Dict[str, SyntheticRequest] = {}
        self._idempotency: Dict[str, str] = {}
        self._failure_once_seen: set[str] = set()

    def submit(self, department: str, operation: str, payload: Dict[str, Any],
               idempotency_key: str | None = None) -> str:
        if idempotency_key and idempotency_key in self._idempotency:
            return self._idempotency[idempotency_key]
        seed = f"{department}|{operation}|{idempotency_key or len(self._requests) + 1}"
        request_id = f"SIM-{sha256(seed.encode()).hexdigest()[:12].upper()}"
        result = self._build_result(department, operation, payload)
        self._requests[request_id] = SyntheticRequest(
            request_id=request_id, department=department, operation=operation,
            payload=dict(payload), result=result,
        )
        if idempotency_key:
            self._idempotency[idempotency_key] = request_id
        return request_id

    def status(self, request_id: str) -> str:
        request = self._requests.get(request_id)
        if not request:
            raise KeyError(request_id)
        return request.status

    def result(self, request_id: str) -> Dict[str, Any]:
        request = self._requests.get(request_id)
        if not request:
            raise KeyError(request_id)
        return dict(request.result or {})

    def execute(self, department: str, operation: str, payload: Dict[str, Any],
                idempotency_key: str | None = None) -> Dict[str, Any]:
        key = idempotency_key or f"auto:{department}:{operation}:{len(self._requests)}"
        if payload.get("simulate_failure_once") and key not in self._failure_once_seen:
            self._failure_once_seen.add(key)
            raise RuntimeError(f"Simulated transient failure for {department}/{operation}")
        request_id = self.submit(department, operation, payload, key)
        if payload.get("simulate_query") and operation not in {"document", "identity"}:
            result = self.result(request_id)
            result.update({"query": "Simulated government query: additional evidence requested.", "status": "query"})
            return {"request_id": request_id, "status": "query", "result": result}
        if payload.get("simulate_rejection"):
            result = self.result(request_id)
            result.update({"decision": "rejected", "reason": "Simulated rejection for demo/testing.", "status": "rejected"})
            return {"request_id": request_id, "status": "rejected", "result": result}
        return {"request_id": request_id, "status": self.status(request_id), "result": self.result(request_id)}

    def _build_result(self, department: str, operation: str,
                      payload: Dict[str, Any]) -> Dict[str, Any]:
        result: Dict[str, Any] = {
            "source": f"Synthetic {department} System",
            "department": department,
            "operation": operation,
            "jurisdiction": payload.get("jurisdiction", {}),
            "simulation": True,
            "authoritative": False,
        }
        # Only explicitly supplied fixture responses may assert a simulated finding.
        # No default identity, ownership, dues, NOC, approval, or issuance is invented.
        fixtures = payload.get("synthetic_results") or {}
        fixture = fixtures.get(operation) if isinstance(fixtures, dict) else None
        if isinstance(fixture, dict):
            result.update(fixture)
            result["simulation"] = True
            result["authoritative"] = False
            result["fixture_supplied"] = True
            return result

        if operation == "identity":
            result.update({"verified": False, "verification_status": "not_checked"})
        elif operation == "land_record":
            result.update({
                "verified": False,
                "verification_status": "not_checked",
                "parcel_id": payload.get("parcel_id"),
                "area": payload.get("land_area"),
                "owner": payload.get("owner_name"),
            })
        elif operation == "registration_record":
            result.update({
                "verified": False,
                "verification_status": "not_checked",
                "registration_id": payload.get("registration_id"),
                "area": payload.get("registration_area", payload.get("land_area")),
            })
        elif operation in {"court_search", "tax_dues", "zoning", "business"}:
            result.update({"verified": False, "verification_status": "not_checked"})
        elif operation in {"food", "fire", "municipal", "building", "environment", "rera", "utility"}:
            result.update({"received": False, "status": "not_submitted"})
        elif operation == "inspection":
            result.update({
                "status": "human_required",
                "physical_action": True,
                "message": "Physical inspection and findings require an authorised inspector.",
            })
        elif operation == "document":
            result.update({
                "documents_received": bool(payload.get("documents")),
                "document_count": len(payload.get("documents", [])),
                "validated": False,
                "validation_status": "not_checked",
            })
        elif operation == "reconciliation":
            result.update({"status": "not_checked", "conflicts": None})
        elif operation == "decision_package":
            result.update({"evidence_complete": False, "status": "requires_evidence_review"})
        elif operation == "record_update":
            result.update({"updated": False, "status": "not_submitted"})
        elif operation == "certificate":
            result.update({"issued": False, "status": "not_issued"})
        elif operation == "outcome":
            result.update({"completed": False, "status": "not_completed"})
        else:
            result.update({"processed": False, "status": "not_verified"})
        return result
