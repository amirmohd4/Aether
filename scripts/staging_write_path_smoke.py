#!/usr/bin/env python3
"""Authenticated synthetic staging write-path acceptance for Aether.

Uses two dedicated Supabase-authenticated staging users (business/citizen and
officer), synthetic-only fixture documents, and one isolated staging tenant.
Never submits to a government system or creates an official decision.
"""

from __future__ import annotations

import hashlib
import os
import re
import sys
import time
from typing import Any

import httpx


OBJECTIVE = "I want to open a restaurant"
JURISDICTION = {
    "country": "India",
    "state": "Jammu and Kashmir",
    "district": "Jammu",
}
SAMPLE_HEADER = "AETHER SYNTHETIC SAMPLE — NOT VALID FOR OFFICIAL USE"


def require_env(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise RuntimeError(f"Required environment variable is missing: {name}")
    return value


def fixture(document_type: str) -> tuple[str, bytes]:
    safe_type = re.sub(r"[^a-z0-9_-]", "_", document_type, flags=re.IGNORECASE)
    filename = f"AETHER-SYNTHETIC-{safe_type}.txt"
    content = "\n".join([
        SAMPLE_HEADER,
        "THIS FILE CONTAINS FICTIONAL TEST DATA ONLY.",
        "",
        f"Document type: {document_type}",
        "Applicant: Demo Person 001 (fictional)",
        "Organisation: Example Test Enterprise (fictional)",
        "Address: 1 Example Lane, Sample Nagar, Demo State, India (fictional)",
        "Reference: AETHER-DEMO-0001",
        "Issue date: 2026-01-15 (illustrative only)",
        "Status: TEST DATA — NO LEGAL OR GOVERNMENT EFFECT",
        "",
        "No real person, business, identity number, bank account, property, or government record is represented.",
        "Do not alter this file to impersonate an official document.",
    ]).encode("utf-8")
    return filename, content


class StagingAcceptance:
    def __init__(self, base_url: str, tenant_id: str, citizen_token: str, officer_token: str):
        self.base_url = base_url.rstrip("/")
        self.tenant_id = tenant_id
        self.client = httpx.Client(base_url=self.base_url, timeout=30.0, follow_redirects=True)
        self.citizen_headers = {
            "Authorization": f"Bearer {citizen_token}",
            "X-Aether-Tenant-ID": tenant_id,
        }
        self.officer_headers = {
            "Authorization": f"Bearer {officer_token}",
            "X-Aether-Tenant-ID": tenant_id,
        }

    def request(self, method: str, path: str, *, headers: dict[str, str], **kwargs) -> httpx.Response:
        # Render's free staging service can briefly return 429 while waking or
        # recovering capacity. Retry idempotent reads only; never replay writes.
        max_get_retries = 3 if method.upper() == "GET" else 0
        for attempt in range(max_get_retries + 1):
            try:
                response = self.client.request(method, path, headers=headers, **kwargs)
            except httpx.TimeoutException:
                # Authentication and storage checks can be slow on a free staging
                # instance. A GET is safe to retry; writes are deliberately never
                # replayed because the server may have committed them already.
                if attempt >= max_get_retries:
                    raise
                time.sleep(min(20, 5 * (2 ** attempt)))
                continue
            if response.status_code == 429 and attempt < max_get_retries:
                retry_after = response.headers.get("Retry-After", "").strip()
                try:
                    delay = max(1, min(60, int(retry_after)))
                except ValueError:
                    delay = min(20, 5 * (2 ** attempt))
                time.sleep(delay)
                continue
            if response.is_error:
                # Response bodies are safe to print; never print authorization headers.
                raise RuntimeError(
                    f"{method} {path} returned HTTP {response.status_code}: "
                    f"{response.text[:1200]}"
                )
            return response
        raise RuntimeError(f"{method} {path} exhausted bounded retry attempts after transient failures")

    def json(self, method: str, path: str, *, headers: dict[str, str], **kwargs) -> dict[str, Any]:
        return self.request(method, path, headers=headers, **kwargs).json()

    def run(self) -> dict[str, Any]:
        citizen = self.json("GET", "/api/aether/v2/me", headers=self.citizen_headers)
        officer = self.json("GET", "/api/aether/v2/me", headers=self.officer_headers)

        if citizen.get("auth_mode") != "supabase" or officer.get("auth_mode") != "supabase":
            raise RuntimeError("Both test identities must authenticate through Supabase bearer tokens")
        if citizen.get("role", "").lower() != "citizen":
            raise RuntimeError("Citizen test identity must have the citizen role")
        if citizen.get("tenant_id") != self.tenant_id or officer.get("tenant_id") != self.tenant_id:
            raise RuntimeError("Citizen and officer must have active memberships in the configured staging tenant")
        if officer.get("role", "").lower() not in {"officer", "department_admin", "admin"}:
            raise RuntimeError("Officer test identity must have officer, department_admin, or admin role")

        readiness = self.json(
            "GET", "/api/aether/v2/release/readiness", headers=self.citizen_headers
        )
        checks = readiness.get("checks") or {}
        for key in ("private_document_storage", "synthetic_mode"):
            if checks.get(key) is not True:
                raise RuntimeError(f"Staging release readiness check failed: {key}")
        if readiness.get("ready_for_controlled_mvp") is not True:
            raise RuntimeError(
                "Staging release readiness is blocked: "
                + "; ".join(readiness.get("controlled_mvp_blockers") or [])
            )

        requirements = self.json(
            "POST",
            "/api/aether/v2/requirements",
            headers=self.citizen_headers,
            json={
                "objective": OBJECTIVE,
                "customer_type": "business",
                "jurisdiction": JURISDICTION,
                "inputs": {},
            },
        )
        required_documents = requirements.get("documents") or []
        if not required_documents:
            raise RuntimeError("The selected synthetic workflow returned no required evidence; upload path was not exercised")

        started = self.json(
            "POST",
            "/api/aether/v2/cases",
            headers=self.citizen_headers,
            json={
                "objective": OBJECTIVE,
                "customer_type": "business",
                "jurisdiction": JURISDICTION,
                "inputs": {
                    "owner_name": "Demo Person 001 (fictional)",
                    "documents": [],
                },
            },
        )
        case_id = (started.get("summary") or {}).get("case_id")
        if not case_id:
            raise RuntimeError(f"Case creation did not return a case ID: {started}")
        if started.get("execution_provenance", {}).get("official_outcome_verified") is True:
            raise RuntimeError("Synthetic case incorrectly claims an official outcome")

        uploaded_ids: list[str] = []
        for document_type in required_documents:
            filename, content = fixture(str(document_type))
            uploaded = self.request(
                "POST",
                f"/api/aether/v2/cases/{case_id}/documents/upload",
                headers=self.citizen_headers,
                params={"document_type": document_type},
                files={"file": (filename, content, "text/plain")},
            ).json()
            document = uploaded.get("document") or {}
            document_id = document.get("document_id")
            expected_sha = hashlib.sha256(content).hexdigest()
            if not document_id or document.get("sha256") != expected_sha:
                raise RuntimeError(f"Uploaded document checksum mismatch for {document_type}")
            uploaded_ids.append(document_id)

            downloaded = self.request(
                "GET",
                f"/api/aether/v2/cases/{case_id}/documents/{document_id}/download",
                headers=self.citizen_headers,
            )
            if downloaded.content != content:
                raise RuntimeError(f"Downloaded document content mismatch for {document_type}")
            if downloaded.headers.get("x-document-sha256") != expected_sha:
                raise RuntimeError(f"Download checksum header mismatch for {document_type}")

        listed = self.json(
            "GET", f"/api/aether/v2/cases/{case_id}/documents",
            headers=self.citizen_headers,
        )
        listed_ids = {item.get("document_id") for item in listed.get("documents", [])}
        if not set(uploaded_ids).issubset(listed_ids):
            raise RuntimeError("Document list did not return every uploaded evidence file")

        # The server enforces tenant, role, department and jurisdiction scope
        # for each simulated human decision. No client-side role override exists.
        current = self.json(
            "GET", f"/api/aether/v2/cases/{case_id}", headers=self.officer_headers
        )
        decisions = 0
        for _ in range(8):
            tasks = current.get("tasks") or {}
            pending = [
                task_id for task_id, task in tasks.items()
                if task.get("status") == "human_review"
            ]
            if not pending:
                break
            for task_id in pending:
                current = self.json(
                    "POST",
                    f"/api/aether/v2/cases/{case_id}/human/{task_id}",
                    headers=self.officer_headers,
                    json={
                        "approved": True,
                        "note": "Simulated staging acceptance only; not a statutory decision.",
                    },
                )
                decisions += 1
        else:
            raise RuntimeError("Human review workflow exceeded the bounded acceptance step count")

        summary = current.get("summary") or {}
        provenance = current.get("execution_provenance") or {}
        if summary.get("status") != "completed":
            raise RuntimeError(f"Synthetic case did not complete after simulated officer review: {summary.get('status')}")
        if provenance.get("case_mode") != "synthetic" or provenance.get("official_outcome_verified") is not False:
            raise RuntimeError("Completed case crossed the synthetic/statutory authority boundary")

        audit = self.json(
            "GET", f"/api/aether/v2/cases/{case_id}/audit", headers=self.citizen_headers
        )
        integrity = audit.get("integrity") or {}
        if integrity.get("valid") is not True or integrity.get("checked_events", 0) < 1:
            raise RuntimeError(f"Audit integrity check failed: {integrity}")

        # In-app notifications are delivered by the staging worker. Wait for
        # this case's queued events to be acknowledged; never claim delivery
        # merely because an outbox row exists.
        expected_events = {"document.uploaded", "human_action.approved"}
        delivered_events: set[str] = set()
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            notification_data = self.json(
                "GET", "/api/aether/v2/notifications", headers=self.citizen_headers
            )
            for item in notification_data.get("notifications", []):
                if item.get("case_id") == case_id and item.get("status") == "sent":
                    delivered_events.add(item.get("event_type"))
            if expected_events.issubset(delivered_events):
                break
            time.sleep(5)
        if not expected_events.issubset(delivered_events):
            raise RuntimeError(
                "Worker did not deliver all case notifications within 90 seconds; "
                f"delivered={sorted(delivered_events)}"
            )

        return {
            "result": "passed",
            "case_id": case_id,
            "case_mode": provenance.get("case_mode"),
            "official_outcome_verified": provenance.get("official_outcome_verified"),
            "documents_uploaded_and_checksum_verified": len(uploaded_ids),
            "simulated_human_decisions": decisions,
            "audit_events_verified": integrity.get("checked_events"),
            "notification_events_delivered": sorted(expected_events),
            "tenant_id": self.tenant_id,
        }


def main() -> int:
    try:
        base_url = os.getenv("AETHER_API_URL", "https://aether-staging.onrender.com").strip()
        tenant_id = require_env("AETHER_STAGING_TENANT_ID")
        citizen_token = require_env("AETHER_STAGING_CITIZEN_TOKEN")
        officer_token = require_env("AETHER_STAGING_OFFICER_TOKEN")
        acceptance = StagingAcceptance(base_url, tenant_id, citizen_token, officer_token)
        try:
            result = acceptance.run()
        finally:
            acceptance.client.close()
        print("PASS deployed synthetic write-path acceptance")
        for key, value in result.items():
            print(f"{key}={value}")
        return 0
    except Exception as exc:
        print(f"FAIL deployed synthetic write-path acceptance: {type(exc).__name__}: {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
