from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, File, UploadFile, Response
import hashlib
import os
import re
import secrets

from .api_models import DocumentSubmissionRequest, HumanDecisionRequest, StartCaseRequest
from .engine import engine
from .requirements_engine import RequirementEngine
from .rule_registry import RuleRegistry
from .verification import VerificationEngine
from .security import Principal, require_principal, require_role, require_scope
from .understanding import ObjectiveUnderstandingEngine
from .document_store import DocumentStore, document_summary
from .notifications import NotificationService
from .payments import PaymentService
from .analytics import summarize_cases
from .employee_automation import EmployeeAutomationService
from .process_work_recipes import work_recipe, work_atom_metadata
from .government_process_kernel import infer_process_profile
from .jurisdiction_process_profiles import JurisdictionProcessRegistry
from .work_batching import build_operator_batches
from .case_passport import build_case_passport
from .preflight_simulator import simulate_submission
from .document_reuse import build_document_reuse_candidates
from .workload_intelligence import build_workload_snapshot
from .rule_change_impact import diff_process_profiles
from .administrative_intelligence import AdministrativeIntelligence
from backend.database import SessionLocal
from sqlalchemy import text

def _validate_synthetic_document_upload(document_type: str, filename: str, mime_type: str | None, content: bytes) -> None:
    """In synthetic-only preview mode, accept only the exact in-app generated fixture."""
    enabled = os.getenv("AETHER_SYNTHETIC_ONLY_DOCUMENTS", "false").strip().lower() in {"1", "true", "yes"}
    if not enabled:
        return

    safe_type = re.sub(r"[^a-z0-9_-]", "_", document_type, flags=re.IGNORECASE)
    expected_filename = f"AETHER-SYNTHETIC-{safe_type}.txt"
    expected_text = "\n".join([
        "AETHER SYNTHETIC SAMPLE — NOT VALID FOR OFFICIAL USE",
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

    if mime_type != "text/plain" or filename != expected_filename or content != expected_text:
        raise HTTPException(
            status_code=400,
            detail="Synthetic preview accepts only the exact in-app generated sample file. Real or third-party documents are not accepted.",
        )


router = APIRouter(prefix="/api/aether/v2", tags=["Aether V2"], dependencies=[Depends(require_principal)])
requirements_engine = RequirementEngine()
understanding_engine = ObjectiveUnderstandingEngine()
rule_registry = RuleRegistry()
verification_engine = VerificationEngine()
document_store = DocumentStore()
notification_service = NotificationService(SessionLocal)
payment_service = PaymentService(SessionLocal)
employee_automation = EmployeeAutomationService()
jurisdiction_process_registry = JurisdictionProcessRegistry()


def serialize(case, include_tasks: bool = True):
    understanding = understanding_engine.understand(
        case.objective,
        case.customer_type,
        case.jurisdiction,
    )
    task_execution_modes = {
        task_id: (
            "configured_external_connector"
            if engine.workers.production_connector(state.definition.department)
            else "synthetic"
        )
        for task_id, state in case.tasks.items()
    }
    response = {
        "summary": case.summary(),
        "execution_provenance": {
            "case_mode": (
                "configured_external_connector"
                if task_execution_modes and all(
                    mode == "configured_external_connector"
                    for mode in task_execution_modes.values()
                )
                else "mixed"
                if any(mode == "configured_external_connector" for mode in task_execution_modes.values())
                else "synthetic"
            ),
            "task_modes": task_execution_modes,
            "official_outcome_verified": False,
            "note": (
                "Configured connector presence does not itself prove official acceptance. "
                "Official outcome verification requires a source-of-truth reconciliation contract."
            ),
        },
        "understanding": understanding.as_dict(),
        "requirements": case.requirements,
        "jurisdiction_process": engine.process_profile_status(case),
        "human_actions": case.human_actions,
        "exceptions": case.exceptions,
        "evidence": case.evidence,
        "outcome": case.outcome,
        "documents": engine.store.documents_for(case.case_id, case.tenant_id),
        "verification": verification_engine.reconcile({
            task_id: task.result
            for task_id, task in case.tasks.items()
            if task.result
        }).as_dict(),
        "queue": engine.queue.for_case(case.case_id),
        "execution_events": case.execution_events[-50:],
        "operator": employee_automation.brief(case),
    }
    if include_tasks:
        response["tasks"] = {
            task_id: {
                "name": state.definition.name,
                "department": state.definition.department,
                "worker": state.definition.worker,
                "dependencies": state.definition.dependencies,
                "status": state.status.value,
                "authority_required": state.definition.authority_required,
                "physical_action": state.definition.physical_action,
                "result": state.result,
                "error": state.error,
                "evidence": state.evidence,
                "attempts": state.attempts,
                "idempotency_key": state.idempotency_key,
            }
            for task_id, state in case.tasks.items()
        }
    return response


admin_intelligence = AdministrativeIntelligence()


@router.get("/admin-intelligence/overview")
def admin_intelligence_overview(principal: Principal = Depends(require_scope("cases:read"))):
    """India-wide discovery overview; seed counts are not legal coverage claims."""
    return admin_intelligence.overview()


@router.get("/admin-intelligence/departments")
def admin_intelligence_departments(principal: Principal = Depends(require_scope("cases:read"))):
    """Department taxonomy with services matched from the shared India registry."""
    return {"departments": admin_intelligence.departments()}


@router.get("/admin-intelligence/journeys")
def admin_intelligence_journeys(principal: Principal = Depends(require_scope("cases:read"))):
    """Illustrative cross-department journey templates, never statutory checklists."""
    return {"journeys": admin_intelligence.journeys()}


@router.get("/admin-intelligence/journeys/{journey_id}")
def admin_intelligence_journey(journey_id: str, principal: Principal = Depends(require_scope("cases:read"))):
    journey = next((item for item in admin_intelligence.journeys() if item["id"] == journey_id), None)
    if journey is None:
        raise HTTPException(status_code=404, detail="Journey template not found")
    return journey


@router.post("/process/rule-impact")
def process_rule_impact(payload: dict, principal: Principal = Depends(require_scope("cases:read"))):
    old_profile = payload.get("old_profile") or {}
    new_profile = payload.get("new_profile") or {}
    return diff_process_profiles(old_profile, new_profile)


@router.get("/process/profile-readiness/{service_id}")
def process_profile_readiness(
    service_id: str,
    country: str = "India",
    state: str | None = None,
    district: str | None = None,
    principal: Principal = Depends(require_scope("cases:read")),
):
    if engine.services.get(service_id) is None:
        raise HTTPException(status_code=404, detail="Service not found")
    return jurisdiction_process_registry.readiness(
        service_id,
        {"country": country, "state": state or "", "district": district or ""},
    )


@router.get("/process/catalog")
def process_catalog(principal: Principal = Depends(require_scope("cases:read"))):
    """Expose the process kernel for operator/developer surfaces.

    This endpoint describes reusable work patterns; it is not a legal rulebook.
    """
    items = []
    for service in engine.services.all():
        profile = infer_process_profile(service)
        items.append({
            "service_id": service.id,
            "service_name": service.name,
            "department": service.department,
            "process_profile": profile.key,
            "process_label": profile.label,
            "employee_work_recipe": work_recipe(profile.key),
            "physical_action_possible": service.physical_action_possible,
            "customer_types": service.customer_types,
        })
    return {
        "service_count": len(items),
        "services": items,
        "employee_work_atoms": work_atom_metadata(),
        "note": "Process profiles are reusable operating patterns. Production execution requires jurisdiction-specific authoritative rules, authority mappings and authorised connectors.",
    }


@router.get("/release/readiness")
def release_readiness():
    import os
    production = os.getenv("AETHER_ENV", "development").strip().lower() == "production"
    rule_records = rule_registry.all()
    authoritative_rules = [
        record for record in rule_records
        if record.get("authority_status") == "source_backed"
        and record.get("service_id")
        and record.get("source_url")
        and record.get("verified_at")
        and record.get("effective_date")
    ]
    try:
        from backend.database import engine as database_engine
        if database_engine.dialect.name == "sqlite":
            from sqlalchemy import inspect
            from .case_store import DatabaseCaseStore
            DatabaseCaseStore().ensure_schema()
            table_names = set(inspect(database_engine).get_table_names())
            admin_action_queue_schema = {
                "aether_v2_admin_actions",
                "aether_v2_admin_work_items",
            }.issubset(table_names)
        else:
            with SessionLocal() as db:
                admin_action_queue_schema = bool(db.execute(text(
                    "SELECT to_regclass('aether_internal.aether_v2_admin_actions') IS NOT NULL "
                    "AND to_regclass('aether_internal.aether_v2_admin_work_items') IS NOT NULL"
                )).scalar())
    except Exception:
        admin_action_queue_schema = False

    try:
        from datetime import datetime, timedelta
        from .persistence_models import AetherWorkerHeartbeatRecord
        from .case_store import DatabaseCaseStore
        DatabaseCaseStore().ensure_schema()
        heartbeat_cutoff = datetime.utcnow() - timedelta(
            seconds=max(10, int(os.getenv("AETHER_WORKER_HEARTBEAT_MAX_AGE_SECONDS", "30")))
        )
        with SessionLocal() as db:
            worker_heartbeat_recent = db.query(AetherWorkerHeartbeatRecord).filter(
                AetherWorkerHeartbeatRecord.last_seen_at >= heartbeat_cutoff,
                AetherWorkerHeartbeatRecord.last_error.is_(None),
            ).count() > 0
    except Exception:
        worker_heartbeat_recent = False

    checks = {
        "database_url": bool(os.getenv("DATABASE_URL")),
        "supabase_auth": os.getenv("AETHER_AUTH_MODE", "none").strip().lower() == "supabase",
        "encryption_key": bool(os.getenv("AETHER_ENCRYPTION_KEY")),
        "admin_action_queue_schema": admin_action_queue_schema,
        # Verify the actual private bucket, server-enforced size limit and MIME allowlist.
        "private_document_storage": document_store.storage_ready(),
        "production_connectors": engine.workers.production_connectors_configured(),
        "authoritative_rule_coverage": (
            {record["service_id"] for record in authoritative_rules}
            >= {service.id for service in engine.services.all()}
            and len({record["rule_id"] for record in authoritative_rules}) == len(authoritative_rules)
        ),
        "notification_provider": bool(
            os.getenv("AETHER_NOTIFICATION_WEBHOOK_URL")
            or os.getenv("AETHER_NOTIFICATION_EMAIL_URL")
            or os.getenv("AETHER_NOTIFICATION_SMS_URL")
        ),
        "payment_provider": bool(os.getenv("AETHER_PAYMENT_PROVIDER_URL")),
        # A default polling interval is not proof that a worker process is configured.
        "worker_command_configured": (
            os.getenv("AETHER_EMBED_WORKER", "false").strip().lower() == "true"
            or bool(os.getenv("AETHER_WORKER_COMMAND", "").strip())
        ),
        "worker_heartbeat_recent": worker_heartbeat_recent,
        "legacy_api_quarantined": os.getenv("AETHER_ENABLE_LEGACY_API", "true").strip().lower() == "false",
        "synthetic_mode": not engine.workers.production_connectors_configured(),
    }
    controlled_blockers = []
    for check, message in [
        ("database_url", "DATABASE_URL is not configured"),
        ("supabase_auth", "AETHER_AUTH_MODE must be supabase"),
        ("encryption_key", "AETHER_ENCRYPTION_KEY is not configured"),
        ("admin_action_queue_schema", "Administrative action queue migrations are not applied"),
        ("private_document_storage", "Private document storage is missing or upload limits are not enforced"),
        ("legacy_api_quarantined", "Legacy API routes are not quarantined"),
        ("worker_command_configured", "Durable worker command is not configured"),
        ("worker_heartbeat_recent", "No successful durable worker heartbeat within the allowed freshness window"),
        ("synthetic_mode", "Controlled beta must use synthetic government systems"),
    ]:
        if not checks[check]:
            controlled_blockers.append(message)
    if os.getenv("AETHER_WORKER_DISABLED", "").strip().lower() == "true":
        controlled_blockers.append("Durable worker runtime is disabled")
    if checks["encryption_key"]:
        from .document_crypto import encryption_key_ready
        if not encryption_key_ready():
            controlled_blockers.append("AETHER_ENCRYPTION_KEY is invalid")

    blockers = []
    if production and not checks["database_url"]:
        blockers.append("DATABASE_URL is not configured")
    if production and not checks["supabase_auth"]:
        blockers.append("AETHER_AUTH_MODE must be supabase")
    if production and not checks["encryption_key"]:
        blockers.append("AETHER_ENCRYPTION_KEY is not configured")
    elif production:
        from .document_crypto import encryption_key_ready
        if not encryption_key_ready():
            blockers.append("AETHER_ENCRYPTION_KEY is invalid")
    if production and not checks["admin_action_queue_schema"]:
        blockers.append("Administrative action queue migrations are not applied")
    if production and not checks["private_document_storage"]:
        blockers.append("Private Supabase document storage is missing or upload limits are not enforced")
    if production and not checks["production_connectors"]:
        blockers.append("No live government connectors are configured")
    if production and not checks["authoritative_rule_coverage"]:
        blockers.append("No authoritative rule records are configured")
    if production and not checks["notification_provider"]:
        blockers.append("No notification provider is configured")
    if production and not checks["payment_provider"]:
        blockers.append("No payment provider is configured")
    if production and os.getenv("AETHER_WORKER_DISABLED", "").strip().lower() == "true":
        blockers.append("Durable worker runtime is disabled")

    return {
        "mode": "production" if production else "development_or_staging",
        "ready_for_controlled_mvp": not controlled_blockers,
        "controlled_mvp_blockers": controlled_blockers,
        "ready_for_production": production and not blockers,
        "checks": checks,
        "blockers": blockers,
        "note": "Controlled MVP readiness requires authentication, encrypted private storage, a durable worker and quarantined legacy routes; it uses synthetic government systems. Production readiness additionally requires authorized live connectors and authoritative effective-dated rule coverage."
    }


@router.get("/connectors")
def connector_catalog():
    return {
        "connectors": engine.workers.connector_catalog(),
        "default_mode": "synthetic",
        "production_connectors_configured": engine.workers.production_connectors_configured(),
    }


@router.get("/analytics")
def case_analytics(principal: Principal = Depends(require_scope("analytics:read"))):
    cases = (
        _list_visible_cases(principal, limit=100)
        if principal.auth_mode == "none"
        or principal.role.lower() in {"admin", "officer", "department_admin"}
        else engine.store.list(owner_user_id=principal.subject, limit=100)
    )
    return summarize_cases(cases)


@router.get("/notifications")
def notifications(principal: Principal = Depends(require_scope("cases:read"))):
    if not principal.tenant_id:
        raise HTTPException(status_code=403, detail="Active tenant is required")
    return {"notifications": notification_service.list_for_tenant(principal.tenant_id)}


@router.get("/cases/{case_id}/payments")
def case_payments(case_id: str, principal: Principal = Depends(require_scope("payments:read"))):
    try:
        case = engine.get_case(case_id)
        _authorize_case(case, principal)
        return {"payments": payment_service.for_case(principal.tenant_id or case.tenant_id or principal.subject, case_id)}
    except KeyError:
        raise HTTPException(status_code=404, detail="Case not found")


@router.post("/cases/{case_id}/payments")
def create_case_payment(
    case_id: str,
    amount_minor: int,
    currency: str = "INR",
    idempotency_key: str | None = None,
    principal: Principal = Depends(require_scope("payments:write")),
):
    try:
        case = engine.get_case(case_id)
        _authorize_case(case, principal)
        tenant_id = principal.tenant_id or case.tenant_id or principal.subject
        payment = payment_service.create(
            tenant_id,
            case_id,
            amount_minor,
            currency,
            idempotency_key,
            {"service_id": case.service_id, "service_outcome": case.service_outcome},
        )
        notification_service.enqueue(
            tenant_id,
            principal.subject,
            case_id,
            "payment.created",
            "in_app",
            payload={"payment_id": payment["payment_id"], "status": payment["status"]},
        )
        return payment
    except KeyError:
        raise HTTPException(status_code=404, detail="Case not found")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/cases/{case_id}/intake")
def case_intake(case_id: str, principal: Principal = Depends(require_scope("cases:read"))):
    try:
        case = engine.get_case(case_id)
        _authorize_case(case, principal)
        requirements = requirements_engine.discover(
            case.objective,
            case.customer_type,
            case.jurisdiction,
            case.inputs,
        )
        required = requirements_engine.document_request(requirements)["documents"]
        submitted = {
            str(document.get("type")) if isinstance(document, dict) else str(document)
            for document in case.inputs.get("documents", [])
        }
        return {
            "case_id": case_id,
            "required_documents": required,
            "submitted_documents": sorted(submitted),
            "missing_documents": [doc for doc in required if doc not in submitted],
            "ready_to_execute": all(doc in submitted for doc in required),
        }
    except KeyError:
        raise HTTPException(status_code=404, detail="Case not found")


@router.get("/rules/pack")
def rule_pack_metadata():
    return {
        "pack": rule_registry.pack_metadata(),
        "rule_count": len(rule_registry.all()),
    }


@router.get("/rules/readiness")
def rules_readiness():
    services = engine.services.all()
    source_backed = len(rule_registry.all())
    effective_dated = sum(
        1 for record in rule_registry.all()
        if record.get("authority_status") == "source_backed"
        and record.get("source_url")
        and record.get("verified_at")
        and record.get("effective_date")
    )
    return {
        "status": "development",
        "services_in_catalog": len(services),
        "source_backed_rule_records": source_backed,
        "effective_dated_source_backed_records": effective_dated,
        "rule_pack": rule_registry.pack_metadata(),
        "production_legal_coverage_complete": False,
        "note": "Aether blocks no service because baseline metadata is explicitly non-authoritative; production execution must use verified, effective-dated rules for the target jurisdiction."
    }


@router.post("/api-keys")
def create_api_key(data: Dict[str, Any] | None = None, principal: Principal = Depends(require_scope("cases:write"))):
    """Create one tenant-scoped developer key; the raw secret is returned once."""
    if principal.auth_mode == "none":
        tenant_id = principal.tenant_id or "demo"
    else:
        tenant_id = principal.tenant_id
        if principal.role.lower() not in {"admin", "developer", "business", "bank", "enterprise", "insurer"}:
            raise HTTPException(status_code=403, detail="This role cannot create API keys")
    if not tenant_id:
        raise HTTPException(status_code=403, detail="Active tenant is required")

    data = data or {}
    requested_role = str(data.get("role", "service")).lower()
    # API keys are machine credentials, never delegated government officer/admin roles.
    # Human/administrative authority remains bound to Supabase Auth + membership.
    if requested_role not in {"service", "integration", "developer"}:
        raise HTTPException(status_code=400, detail="API key role must be service, integration, or developer")
    role = requested_role
    scopes = data.get("scopes") or ["cases:read", "cases:write"]
    if not isinstance(scopes, list) or not all(isinstance(scope, str) for scope in scopes):
        raise HTTPException(status_code=400, detail="scopes must be a list of strings")
    allowed_scopes = {"cases:read", "cases:write", "documents:read", "documents:write", "payments:read", "payments:write", "analytics:read"}
    if any(scope not in allowed_scopes for scope in scopes):
        raise HTTPException(status_code=400, detail="Unsupported API scope")

    expires_in_days = data.get("expires_in_days")
    if expires_in_days is not None:
        try:
            expires_in_days = int(expires_in_days)
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=400, detail="expires_in_days must be an integer") from exc
        if expires_in_days < 1 or expires_in_days > 3650:
            raise HTTPException(status_code=400, detail="expires_in_days must be between 1 and 3650")
    
    raw_key = "aether_" + secrets.token_urlsafe(32)
    key_prefix = raw_key[:20]
    key_hash = hashlib.sha256(raw_key.encode("utf-8")).hexdigest()

    try:
        from datetime import datetime, timedelta
        with SessionLocal() as db:
            from .persistence_models import AetherApiKeyRecord
            row = AetherApiKeyRecord(
                tenant_id=tenant_id,
                key_prefix=key_prefix,
                key_hash=key_hash,
                role=role,
                scopes=scopes,
                status="active",
                created_at=datetime.utcnow(),
                expires_at=(
                    datetime.utcnow() + timedelta(days=expires_in_days)
                    if expires_in_days is not None else None
                ),
            )
            db.add(row)
            db.commit()
        return {
            "key": raw_key,
            "key_prefix": key_prefix,
            "tenant_id": tenant_id,
            "role": role,
            "scopes": scopes,
            "warning": "Store the raw API key now; Aether never returns it again.",
        }
    except Exception as exc:
        raise HTTPException(status_code=503, detail="API key store unavailable") from exc


@router.post("/api-keys/{key_prefix}/revoke")
def revoke_api_key(key_prefix: str, principal: Principal = Depends(require_scope("cases:write"))):
    if not principal.tenant_id:
        raise HTTPException(status_code=403, detail="Active tenant is required")
    try:
        from .persistence_models import AetherApiKeyRecord
        with SessionLocal() as db:
            row = db.query(AetherApiKeyRecord).filter_by(
                tenant_id=principal.tenant_id,
                key_prefix=key_prefix,
            ).one_or_none()
            if not row:
                raise HTTPException(status_code=404, detail="API key not found")
            row.status = "revoked"
            db.commit()
            return {"status": "revoked", "key_prefix": row.key_prefix}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=503, detail="API key store unavailable") from exc


@router.get("/api-keys")
def list_api_keys(principal: Principal = Depends(require_scope("cases:read"))):
    if not principal.tenant_id:
        raise HTTPException(status_code=403, detail="Active tenant is required")
    try:
        from .persistence_models import AetherApiKeyRecord
        with SessionLocal() as db:
            rows = db.query(AetherApiKeyRecord).filter(
                AetherApiKeyRecord.tenant_id == principal.tenant_id
            ).order_by(AetherApiKeyRecord.created_at.desc()).all()
            return {"keys": [{
                "key_prefix": row.key_prefix,
                "tenant_id": row.tenant_id,
                "role": row.role,
                "scopes": row.scopes or [],
                "status": row.status,
                "created_at": row.created_at.isoformat() if row.created_at else None,
                "expires_at": row.expires_at.isoformat() if row.expires_at else None,
                "last_used_at": row.last_used_at.isoformat() if row.last_used_at else None,
            } for row in rows]}
    except Exception as exc:
        raise HTTPException(status_code=503, detail="API key store unavailable") from exc


def _require_tenant_admin(principal: Principal, target_tenant_id: str | None = None) -> str:
    """Require a real Supabase-authenticated admin bound to the target tenant."""
    if (
        principal.auth_mode != "supabase"
        or principal.role.lower() != "admin"
        or not principal.tenant_id
    ):
        raise HTTPException(status_code=403, detail="Tenant administrator membership required")
    if target_tenant_id is not None and target_tenant_id != principal.tenant_id:
        raise HTTPException(status_code=403, detail="Administrators may manage memberships in their own tenant only")
    return principal.tenant_id


@router.get("/admin/memberships")
def list_memberships(principal: Principal = Depends(require_role("admin"))):
    tenant_id = _require_tenant_admin(principal)
    if engine.store is None:
        raise HTTPException(status_code=503, detail="Membership store unavailable")
    try:
        with SessionLocal() as db:
            rows = db.execute(text(
                "SELECT user_id, tenant_id, role, status, department, jurisdiction, created_at, updated_at "
                "FROM public.aether_memberships WHERE tenant_id = :tenant_id "
                "ORDER BY created_at DESC LIMIT 500"
            ), {"tenant_id": tenant_id}).mappings().all()
            return {"memberships": [dict(row) for row in rows]}
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Membership store unavailable") from exc


@router.post("/admin/memberships")
def set_membership(data: Dict[str, Any], principal: Principal = Depends(require_role("admin"))):
    required = {"user_id", "tenant_id", "role"}
    if not required.issubset(data):
        raise HTTPException(status_code=400, detail="user_id, tenant_id and role are required")
    tenant_id = _require_tenant_admin(principal, str(data["tenant_id"]))
    allowed_roles = {"user", "citizen", "business", "bank", "developer", "insurer", "enterprise", "officer", "department_admin", "admin"}
    role = str(data["role"]).lower()
    if role not in allowed_roles:
        raise HTTPException(status_code=400, detail="Unsupported Aether role")
    status = str(data.get("status", "active")).lower()
    if status not in {"active", "inactive", "suspended"}:
        raise HTTPException(status_code=400, detail="Membership status must be active, inactive, or suspended")
    try:
        with SessionLocal() as db:
            db.execute(text(
                "INSERT INTO public.aether_memberships "
                "(user_id, tenant_id, role, status, department, jurisdiction, updated_at) "
                "VALUES (:user_id, :tenant_id, :role, :status, :department, CAST(:jurisdiction AS jsonb), now()) "
                "ON CONFLICT (user_id, tenant_id) DO UPDATE SET "
                "role = EXCLUDED.role, status = EXCLUDED.status, department = EXCLUDED.department, "
                "jurisdiction = EXCLUDED.jurisdiction, updated_at = now()"
            ), {
                "user_id": data["user_id"],
                "tenant_id": tenant_id,
                "role": role,
                "status": status,
                "department": data.get("department"),
                "jurisdiction": __import__("json").dumps(data.get("jurisdiction") or {}),
            })
            db.commit()
        return {"status": "updated", "user_id": data["user_id"], "tenant_id": tenant_id, "role": role}
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Membership store unavailable") from exc


@router.get("/cases/{case_id}/documents")
def case_documents(case_id: str, principal: Principal = Depends(require_scope("documents:read"))):
    try:
        case = engine.get_case(case_id)
        _authorize_case(case, principal)
        return {"documents": engine.store.documents_for(case_id, case.tenant_id)}
    except KeyError:
        raise HTTPException(status_code=404, detail="Case not found")


@router.post("/cases/{case_id}/documents/upload")
def upload_case_document(
    case_id: str,
    document_type: str,
    file: UploadFile = File(...),
    principal: Principal = Depends(require_scope("documents:write")),
):
    try:
        case = engine.get_case(case_id)
        _authorize_case(case, principal)
        requirements = requirements_engine.discover(
            case.objective,
            case.customer_type,
            case.jurisdiction,
            case.inputs,
        )
        required_documents = requirements_engine.document_request(requirements)["documents"]
        if document_type not in required_documents:
            raise HTTPException(
                status_code=400,
                detail=f"Document type is not required for this case: {document_type}",
            )

        max_bytes = document_store._max_bytes()
        if getattr(file, "size", None) and file.size > max_bytes:
            raise HTTPException(
                status_code=413,
                detail="Document exceeds the configured upload limit",
            )
        content = file.file.read(max_bytes + 1)
        if len(content) > max_bytes:
            raise HTTPException(
                status_code=413,
                detail="Document exceeds the configured upload limit",
            )
        _validate_synthetic_document_upload(
            document_type,
            file.filename or "",
            file.content_type,
            content,
        )
        stored = document_store.save(
            case_id=case_id,
            tenant_id=case.tenant_id or principal.tenant_id,
            document_type=document_type,
            filename=file.filename or "document",
            content=content,
            mime_type=file.content_type,
        )
        engine.store.put_document(stored, owner_user_id=principal.subject)
        case.inputs.setdefault("documents", []).append({
            "type": document_type,
            "document_id": stored.document_id,
            "filename": stored.filename,
            "mime_type": stored.mime_type,
            "size_bytes": stored.size_bytes,
            "sha256": stored.sha256,
            "extraction_mode": stored.extraction_mode,
        })
        engine.store.put(case)

        submitted_types = {
            str(document.get("type")) if isinstance(document, dict) else str(document)
            for document in case.inputs.get("documents", [])
        }
        missing = [doc for doc in required_documents if doc not in submitted_types]

        notification_service.enqueue(
            case.tenant_id or principal.tenant_id,
            principal.subject,
            case_id,
            "document.uploaded",
            "in_app",
            payload={"document_id": stored.document_id, "document_type": document_type},
            idempotency_key=f"{case_id}:document:{stored.sha256}",
        )
        if missing:
            return {
                "status": "uploaded",
                "case_status": "needs_documents",
                "missing_documents": missing,
                "document": document_summary(stored),
                "case": serialize(case, include_tasks=False),
            }

        resumed = engine.execute_until_pause(case_id)
        return {
            "status": "uploaded_and_resumed",
            "case_status": resumed.status,
            "missing_documents": [],
            "document": document_summary(stored),
            # The browser needs the resumed task graph to render the live case state.
            "case": serialize(resumed, include_tasks=True),
        }
    except KeyError:
        raise HTTPException(status_code=404, detail="Case not found")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except OSError as exc:
        raise HTTPException(status_code=400, detail=f"Unable to store document: {exc}")


@router.get("/cases/{case_id}/documents/{document_id}/download")
def download_case_document(case_id: str, document_id: str, principal: Principal = Depends(require_scope("documents:read"))):
    try:
        case = engine.get_case(case_id)
        _authorize_case(case, principal)
        docs = engine.store.documents_for(case_id, case.tenant_id)
        metadata = next((item for item in docs if item["document_id"] == document_id), None)
        if not metadata:
            raise HTTPException(status_code=404, detail="Document not found")

        from .persistence_models import AetherDocumentRecord
        with SessionLocal() as db:
            row = db.query(AetherDocumentRecord).filter_by(
                document_id=document_id,
                case_id=case_id,
                tenant_id=case.tenant_id,
            ).one_or_none()
            if not row:
                raise HTTPException(status_code=404, detail="Document not found")
            storage_key = row.storage_key
            mime_type = row.mime_type
            filename = row.filename

        payload = document_store.read(storage_key)
        import hashlib
        digest = hashlib.sha256(payload).hexdigest()
        if digest != metadata["sha256"]:
            raise HTTPException(status_code=409, detail="Document integrity check failed")
        return Response(
            content=payload,
            media_type=mime_type,
            headers={
                "Content-Disposition": f'attachment; filename="{filename}"',
                "X-Document-SHA256": digest,
            },
        )
    except KeyError:
        raise HTTPException(status_code=404, detail="Case not found")


@router.get("/usage")
def usage_summary(
    principal: Principal = Depends(require_principal),
):
    tenant_id = principal.tenant_id
    if not tenant_id:
        raise HTTPException(status_code=403, detail="Active tenant is required for usage reporting")
    return engine.store.usage_summary(tenant_id)


@router.get("/rules")
def rule_catalog():
    return {
        "count": len(rule_registry.all()),
        "rules": rule_registry.all(),
    }


@router.get("/marketplace")
def marketplace_catalog(principal: Principal = Depends(require_scope("cases:read"))):
    from .marketplace import marketplace_catalog as build_marketplace
    return build_marketplace(engine.services)


@router.get("/services")
def service_catalog():
    return {
        "count": len(engine.services.all()),
        "services": engine.services.catalog(),
    }


@router.post("/understand")
def understand(request: StartCaseRequest):
    return understanding_engine.understand(
        request.objective,
        request.customer_type,
        request.jurisdiction,
    ).as_dict()


@router.post("/requirements")
def discover_requirements(request: StartCaseRequest):
    requirements = requirements_engine.discover(
        request.objective,
        request.customer_type,
        request.jurisdiction,
        request.inputs,
    )
    required_documents = requirements_engine.document_request(requirements)
    submitted = set(request.inputs.get("documents", []))
    missing = [doc for doc in required_documents["documents"] if doc not in submitted]
    return {
        "requirements": [r.__dict__ for r in requirements],
        "documents": required_documents["documents"],
        "submitted_documents": sorted(submitted),
        "missing_documents": missing,
        "ready_to_execute": not missing,
    }


@router.get("/me")
def current_principal(principal: Principal = Depends(require_principal)):
    """Return the server-resolved Aether identity and authorization scope."""
    return {
        "subject": principal.subject,
        "role": principal.role,
        "tenant_id": principal.tenant_id,
        "department": principal.department,
        "jurisdiction": principal.jurisdiction,
        "auth_mode": principal.auth_mode,
    }


@router.get("/cases/{case_id}/passport")
def case_passport(case_id: str, principal: Principal = Depends(require_scope("cases:read"))):
    try:
        case = engine.get_case(case_id)
        _authorize_case(case, principal)
    except KeyError:
        raise HTTPException(status_code=404, detail="Case not found")
    results = {
        task_id: task.result
        for task_id, task in case.tasks.items()
        if task.result is not None
    }
    normalized = results.get("internal_data_normalization") or {}
    return build_case_passport(
        case_id=case.case_id,
        service_id=case.service_id,
        jurisdiction=case.jurisdiction,
        task_results=results,
        verified_fields=normalized.get("normalized_fields") if isinstance(normalized, dict) else {},
    )


@router.get("/cases/{case_id}/process-profile")
def case_process_profile_status(
    case_id: str,
    principal: Principal = Depends(require_scope("cases:read")),
):
    try:
        case = engine.get_case(case_id)
        _authorize_case(case, principal)
    except KeyError:
        raise HTTPException(status_code=404, detail="Case not found")
    return engine.process_profile_status(case)


@router.get("/cases/{case_id}/operator-brief")
def case_operator_brief(case_id: str, principal: Principal = Depends(require_scope("cases:read"))):
    """Return employee-work automation intelligence for one case."""
    try:
        case = engine.get_case(case_id)
        _authorize_case(case, principal)
        return employee_automation.brief(case)
    except KeyError:
        raise HTTPException(status_code=404, detail="Case not found")


@router.get("/operator/queue")
def operator_queue(
    limit: int = 25,
    principal: Principal = Depends(require_scope("cases:read")),
):
    """Return highest-attention cases for an authorised operator."""
    if principal.auth_mode != "none" and principal.role.lower() not in {"officer", "department_admin", "admin"}:
        raise HTTPException(status_code=403, detail="Operator queue requires an operator role")
    cases = _list_visible_cases(principal, limit=max(1, min(limit, 100)))
    briefs = []
    for item in cases:
        try:
            case = engine.get_case(item["case_id"])
            briefs.append(employee_automation.brief(case))
        except KeyError:
            continue
    briefs.sort(key=lambda brief: (
        -len(brief.get("attention_items", [])),
        -brief.get("summary", {}).get("exceptions", 0),
        brief.get("case_id", ""),
    ))
    return {"cases": briefs[:max(1, min(limit, 100))]}


@router.get("/operator/workload")
def operator_workload(
    limit: int = 100,
    principal: Principal = Depends(require_scope("cases:read")),
):
    if principal.auth_mode != "none" and principal.role.lower() not in {"officer", "department_admin", "admin"}:
        raise HTTPException(status_code=403, detail="Operator workload requires an operator role")
    visible = _list_visible_cases(principal, limit=max(1, min(limit, 100)))
    cases = []
    for item in visible:
        try:
            cases.append(engine.get_case(item["case_id"]))
        except KeyError:
            continue
    snapshot = build_workload_snapshot(cases)
    return {
        "case_count": len(cases),
        "workload": snapshot,
        "message": "Use this snapshot to clear bottlenecks and batch repeatable work; staffing reassignment remains policy-controlled.",
    }


@router.get("/operator/batches")
def operator_batches(
    limit: int = 25,
    principal: Principal = Depends(require_scope("cases:read")),
):
    if principal.role.lower() not in {"officer", "department_admin", "admin"}:
        raise HTTPException(status_code=403, detail="Operator queue requires an operator role")
    cases = _list_visible_cases(principal, limit=max(1, min(limit * 4, 100)))
    briefs = []
    for item in cases:
        try:
            briefs.append(employee_automation.brief(engine.get_case(item["case_id"])))
        except KeyError:
            continue
    batches = build_operator_batches(briefs)[:max(1, min(limit, 100))]
    return {"batches": batches}


@router.get("/cases/{case_id}/documents/reuse-candidates")
def document_reuse_candidates(
    case_id: str,
    sha256: str,
    principal: Principal = Depends(require_scope("documents:read")),
):
    try:
        case = engine.get_case(case_id)
        _authorize_case(case, principal)
    except KeyError:
        raise HTTPException(status_code=404, detail="Case not found")
    return build_document_reuse_candidates(
        engine.store,
        sha256=sha256,
        tenant_id=case.tenant_id,
        owner_user_id=case.owner_user_id,
        current_case_id=case.case_id,
    )


@router.post("/process/simulate")
def simulate_process(request: StartCaseRequest, principal: Principal = Depends(require_scope("cases:read"))):
    understanding = understanding_engine.understand(
        request.objective,
        request.customer_type,
        request.jurisdiction,
    )
    if understanding.service_id is None or understanding.ambiguous:
        return {
            "status": "needs_clarification",
            "understanding": understanding.as_dict(),
            "candidates": understanding.candidates,
        }
    service = engine.services.get(understanding.service_id)
    requirements = requirements_engine.discover(
        request.objective,
        request.customer_type,
        request.jurisdiction,
        request.inputs,
    )
    profile = jurisdiction_process_registry.readiness(
        service.id,
        request.jurisdiction,
    )
    from .india_process_playbook import playbook_for
    return simulate_submission(
        service=service,
        requirements=[item.__dict__ for item in requirements],
        inputs=request.inputs,
        process_profile=profile,
        journey_playbook=playbook_for(infer_process_profile(service).key),
    )


@router.post("/cases")
def start_case(request: StartCaseRequest, principal: Principal = Depends(require_scope("cases:write"))):
    understanding = understanding_engine.understand(
        request.objective,
        request.customer_type,
        request.jurisdiction,
    )

    if understanding.service_id is None or understanding.ambiguous:
        return {
            "status": "needs_clarification",
            "objective": request.objective,
            "understanding": understanding.as_dict(),
            "candidates": understanding.candidates,
            "requirements": [],
        }

    requirements = requirements_engine.discover(
        request.objective,
        request.customer_type,
        request.jurisdiction,
        request.inputs,
    )
    required_documents = requirements_engine.document_request(requirements)
    submitted = set(request.inputs.get("documents", []))
    missing = [doc for doc in required_documents["documents"] if doc not in submitted]

    if missing:
        case = engine.create_case(
            request.objective,
            request.customer_type,
            request.jurisdiction,
            {**request.inputs, "enforce_intake_gate": True},
            owner_user_id=principal.subject,
            tenant_id=principal.tenant_id or principal.subject,
        )
        case.requirements = [r.__dict__ for r in requirements]
        case.status = "needs_documents"
        engine.store.put(case)
        response = serialize(case, include_tasks=False)
        response.update({
            "status": "needs_documents",
            "documents": required_documents["documents"],
            "missing_documents": missing,
        })
        return response

    case = engine.create_case(
        request.objective,
        request.customer_type,
        request.jurisdiction,
        {**request.inputs, "enforce_intake_gate": True},
        owner_user_id=principal.subject,
        tenant_id=principal.tenant_id or principal.subject,
    )
    case.requirements = [r.__dict__ for r in requirements]
    case = engine.execute_until_pause(case.case_id)
    notification_service.enqueue(
        case.tenant_id or principal.tenant_id,
        principal.subject,
        case.case_id,
        "case.started",
        "in_app",
        payload={"status": case.status, "service_id": case.service_id},
    )
    return serialize(case)


def _authorize_case(case, principal: Principal) -> None:
    if principal.auth_mode == "none":
        return
    same_owner = case.owner_user_id and case.owner_user_id == principal.subject
    same_tenant = case.tenant_id and principal.tenant_id and case.tenant_id == principal.tenant_id
    # Admin is a tenant-scoped role, not a platform-wide superuser.
    if principal.role.lower() == "admin":
        if same_tenant:
            return
        raise HTTPException(status_code=404, detail="Case not found")
    if principal.auth_mode == "api_key" and same_tenant:
        return
    if principal.role.lower() in {"officer", "department_admin"} and same_tenant:
        if principal.department and (
            not case.service_department
            or principal.department.lower() != case.service_department.lower()
        ):
            raise HTTPException(status_code=404, detail="Case not found")
        for key, value in (principal.jurisdiction or {}).items():
            if value and case.jurisdiction.get(key) != value:
                raise HTTPException(status_code=404, detail="Case not found")
        return
    if same_owner and (not case.tenant_id or not principal.tenant_id or same_tenant):
        return
    raise HTTPException(status_code=404, detail="Case not found")


def _list_visible_cases(
    principal: Principal,
    status: str | None = None,
    limit: int = 50,
):
    safe_limit = max(1, min(limit, 100))
    if principal.auth_mode == "none":
        return engine.store.list(status=status, limit=safe_limit)

    # Tenant administrators may see all departments in their own tenant only.
    if principal.role.lower() == "admin":
        if not principal.tenant_id:
            return []
        return engine.store.list(
            tenant_id=principal.tenant_id,
            status=status,
            limit=safe_limit,
        )

    if principal.role.lower() in {"officer", "department_admin"} and principal.tenant_id:
        candidates = engine.store.list(
            tenant_id=principal.tenant_id,
            status=status,
            limit=100,
        )
        visible = []
        for summary in candidates:
            try:
                _authorize_case(engine.get_case(summary["case_id"]), principal)
            except HTTPException:
                continue
            visible.append(summary)
        return visible[:safe_limit]

    return engine.store.list(
        owner_user_id=principal.subject,
        status=status,
        limit=safe_limit,
    )


@router.get("/cases")
def list_cases(
    status: str | None = None,
    limit: int = 50,
    principal: Principal = Depends(require_scope("cases:read")),
):
    return {"cases": _list_visible_cases(principal, status=status, limit=limit)}


@router.post("/cases/{case_id}/documents")
def submit_case_documents(
    case_id: str,
    request: DocumentSubmissionRequest,
    principal: Principal = Depends(require_scope("documents:write")),
):
    try:
        case = engine.get_case(case_id)
        _authorize_case(case, principal)

        existing = list(case.inputs.get("documents", []))
        combined = existing + list(request.documents)
        deduped = []
        seen = set()
        for document in combined:
            key = str(document.get("type")) if isinstance(document, dict) else str(document)
            fingerprint = (key, repr(document))
            if fingerprint not in seen:
                seen.add(fingerprint)
                deduped.append(document)

        case.inputs["documents"] = deduped
        case.inputs["enforce_intake_gate"] = True
        requirements = requirements_engine.discover(
            case.objective,
            case.customer_type,
            case.jurisdiction,
            case.inputs,
        )
        case.requirements = [r.__dict__ for r in requirements]
        required_documents = requirements_engine.document_request(requirements)
        submitted_types = {
            str(document.get("type")) if isinstance(document, dict) else str(document)
            for document in deduped
        }
        missing = [doc for doc in required_documents["documents"] if doc not in submitted_types]
        if missing:
            case.status = "needs_documents"
            engine.store.put(case)
            response = serialize(case, include_tasks=False)
            response.update({
                "status": "needs_documents",
                "documents": required_documents["documents"],
                "missing_documents": missing,
            })
            return response

        if "document_intake" in case.tasks:
            return serialize(engine.replan_case(
                case_id,
                ["document_intake"],
                reason="New or corrected applicant evidence was supplied.",
            ))
        return serialize(engine.execute_until_pause(case_id))
    except KeyError:
        raise HTTPException(status_code=404, detail="Case not found")


@router.post("/cases/{case_id}/resume")
def resume_case(case_id: str, principal: Principal = Depends(require_scope("cases:write"))):
    try:
        case = engine.get_case(case_id)
        _authorize_case(case, principal)
        return serialize(engine.execute_until_pause(case_id))
    except KeyError:
        raise HTTPException(status_code=404, detail="Case not found")


@router.get("/cases/{case_id}/audit")
def case_audit_integrity(case_id: str, principal: Principal = Depends(require_scope("cases:read"))):
    try:
        case = engine.get_case(case_id)
        _authorize_case(case, principal)
        from .audit import AuditTrail
        events = engine.store.events_for(case_id)
        return {
            "case_id": case_id,
            "integrity": AuditTrail.verify_chain(events),
        }
    except KeyError:
        raise HTTPException(status_code=404, detail="Case not found")


@router.get("/cases/{case_id}/events")
def case_events(case_id: str, principal: Principal = Depends(require_scope("cases:read"))):
    try:
        case = engine.get_case(case_id)
        _authorize_case(case, principal)
        return {"case_id": case_id, "events": engine.store.events_for(case_id)}
    except KeyError:
        raise HTTPException(status_code=404, detail="Case not found")


@router.get("/cases/{case_id}")
def get_case(case_id: str, principal: Principal = Depends(require_scope("cases:read"))):
    try:
        case = engine.get_case(case_id)
        _authorize_case(case, principal)
        return serialize(case)
    except KeyError:
        raise HTTPException(status_code=404, detail="Case not found")


@router.post("/cases/{case_id}/human/{task_id}")
def human_decision(case_id: str, task_id: str, request: HumanDecisionRequest, principal: Principal = Depends(require_role("officer", "department_admin", "admin"))):
    try:
        case = engine.get_case(case_id)
        _authorize_case(case, principal)
        decision = "approved" if request.approved else "rejected"
        case = engine.complete_human_task(
            case_id,
            task_id,
            decision,
            request.note or "",
            actor_id=principal.subject,
            actor_role=principal.role,
        )
        notification_service.enqueue(
            case.tenant_id or principal.tenant_id,
            case.owner_user_id or principal.subject,
            case_id,
            "human_action." + decision,
            "in_app",
            payload={
                "task_id": task_id,
                "actor": principal.subject,
                "role": principal.role,
                "case_status": case.status,
            },
        )
        return serialize(case)
    except KeyError:
        raise HTTPException(status_code=404, detail="Case or task not found")
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))