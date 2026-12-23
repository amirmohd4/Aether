"""Explicit positive synthetic fixtures for tests that exercise success paths.

These fixtures are never enabled by default in the application. Every response
is still marked simulation=True and authoritative=False by SyntheticGovernmentSystem.
"""


def successful_synthetic_results(area=2.0):
    return {
        "identity": {"verified": True, "verification_status": "simulated_match"},
        "land_record": {"verified": True, "verification_status": "simulated_match", "parcel_id": "P-001", "area": area, "owner": "Demo Owner"},
        "registration_record": {"verified": True, "verification_status": "simulated_match", "registration_id": "REG-DEMO-001", "area": area},
        "court_search": {"verified": True, "verification_status": "simulated_clear", "active_cases": 0},
        "tax_dues": {"verified": True, "verification_status": "simulated_clear", "dues": 0},
        "zoning": {"verified": True, "verification_status": "simulated_compliant"},
        "business": {"verified": True, "verification_status": "simulated_match"},
        "food": {"received": True, "status": "completed", "verified": True},
        "fire": {"received": True, "status": "completed", "verified": True},
        "municipal": {"received": True, "status": "completed", "verified": True},
        "building": {"received": True, "status": "completed", "verified": True},
        "environment": {"received": True, "status": "completed", "verified": True},
        "rera": {"received": True, "status": "completed", "verified": True},
        "utility": {"received": True, "status": "completed", "verified": True},
        "document": {"validated": True, "validation_status": "simulated_valid"},
        "reconciliation": {"status": "completed", "conflicts": []},
        "decision_package": {"evidence_complete": True, "status": "prepared"},
        "service_processing": {"processed": True, "status": "completed"},
        "generic": {"processed": True, "status": "completed"},
        "record_update": {"updated": True, "status": "completed"},
        "certificate": {"issued": True, "status": "completed", "certificate_reference": "SYNTHETIC-CERT-001"},
        "outcome": {"completed": True, "status": "completed"},
    }
