from aether_core.synthetic_government import SyntheticGovernmentSystem


def test_synthetic_environment_is_deterministic_and_idempotent():
    government = SyntheticGovernmentSystem()
    payload = {"parcel_id": "P-001", "land_area": 4.2}
    first = government.execute("Revenue", "land_record", payload, "case-1:land")
    second = government.execute("Revenue", "land_record", payload, "case-1:land")
    assert first["request_id"] == second["request_id"]
    assert first["result"]["area"] == 4.2


def test_synthetic_environment_can_model_query_without_touching_real_systems():
    government = SyntheticGovernmentSystem()
    result = government.execute(
        "Municipal",
        "building",
        {"simulate_query": True},
        "case-2:building",
    )
    assert result["status"] == "query"
    assert "query" in result["result"]


def test_synthetic_defaults_never_claim_authoritative_verification_or_completion():
    government = SyntheticGovernmentSystem()

    identity = government.execute("Revenue", "identity", {}, "case-3:identity")
    land = government.execute("Revenue", "land_record", {}, "case-3:land")
    noc = government.execute("Fire", "fire", {}, "case-3:fire")
    certificate = government.execute("Revenue", "certificate", {}, "case-3:certificate")
    update = government.execute("Revenue", "record_update", {}, "case-3:update")

    assert identity["result"]["verified"] is False
    assert land["result"]["verified"] is False
    assert land["result"]["owner"] is None
    assert noc["result"]["received"] is False
    assert certificate["result"]["issued"] is False
    assert update["result"]["updated"] is False
    assert all(item["result"]["authoritative"] is False for item in (identity, land, noc, certificate, update))


def test_synthetic_fixture_requires_explicit_result_and_remains_non_authoritative():
    government = SyntheticGovernmentSystem()
    result = government.execute(
        "Revenue",
        "land_record",
        {
            "parcel_id": "JK-12-44",
            "synthetic_results": {
                "land_record": {
                    "verified": True,
                    "parcel_id": "JK-12-44",
                    "owner": "Sample Applicant",
                    "area": 2.0,
                }
            },
        },
        "case-4:land",
    )

    assert result["result"]["fixture_supplied"] is True
    assert result["result"]["verified"] is True
    assert result["result"]["authoritative"] is False
