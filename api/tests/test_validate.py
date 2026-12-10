import json
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

os.environ["VALIDATE_TOKENS"] = "test-token-a, test-token-b"

from boost_validate.app import create_app  # noqa: E402
from boost_validate.schemas import SchemaRegistry, schema_dir  # noqa: E402

SCHEMA_DIR = schema_dir()
FIXTURES = Path(__file__).parent / "fixtures"
WFP_ENTITIES = ["geographic_data", "organization", "traceable_unit", "material"]
AUTH = {"Authorization": "Bearer test-token-a"}

# Upstream examples that do not validate against their own schema at the v3.4.2
# tag (fixed on BOOST main after the tag; all pass there). The service validates
# against schemas, so these are documented here, not papered over.
KNOWN_BAD_EXAMPLES_AT_3_4_2 = {
    "certification_body", "claim", "energy_carbon_data", "lcfs_reporting", "location_history",
    "mass_balance_account", "material_processing", "measurement_record", "processing_history",
    "sales_delivery_document", "species_component", "supply_base_report", "traceable_unit",
    "tracking_point", "transaction_batch", "verification_statement",
}


def example(entity: str) -> dict:
    return json.loads((SCHEMA_DIR / entity / f"{entity}_example.json").read_text())


def wfp_document() -> dict:
    """The WFP completed-project payload from the integration guide."""
    return json.loads((FIXTURES / "wfp_completion_example.json").read_text())


@pytest.fixture(scope="module")
def client() -> TestClient:
    return TestClient(create_app(SchemaRegistry(SCHEMA_DIR)))


def test_schema_dir_is_the_vendored_copy():
    assert (SCHEMA_DIR / "traceable_unit" / "validation_schema.json").exists()


def test_health_is_open(client):
    r = client.get("/health")
    assert r.status_code == 200 and r.json() == {"status": "ok"}


def test_version_reports_pin(client):
    r = client.get("/version")
    assert r.status_code == 200
    body = r.json()
    assert body["boost_schema"] == "3.4.2"
    assert body["entities"] >= 30


def test_entities_lists_the_wfp_four(client):
    names = client.get("/entities").json()["entities"]
    for e in WFP_ENTITIES:
        assert e in names


def test_missing_token_is_401(client):
    r = client.post("/validate", json={"material": example("material")})
    assert r.status_code == 401
    assert r.json()["status"] == "unauthorized"
    assert r.headers["www-authenticate"] == "Bearer"


def test_wrong_token_is_401(client):
    r = client.post("/validate", json={"material": example("material")}, headers={"Authorization": "Bearer nope"})
    assert r.status_code == 401


def test_second_token_accepted(client):
    r = client.post("/validate", json={"material": example("material")}, headers={"Authorization": "Bearer test-token-b"})
    assert r.status_code == 200


def test_wfp_completion_document_is_valid(client):
    doc = wfp_document()
    assert sorted(doc) == sorted(WFP_ENTITIES)
    r = client.post("/validate", json=doc, headers=AUTH)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "valid" and body["errors"] == []


def test_arrays_of_entities_are_accepted(client):
    doc = {"organization": [example("organization"), example("organization")]}
    r = client.post("/validate", json=doc, headers=AUTH)
    assert r.status_code == 200, r.text


def test_wrong_type_is_422_with_path(client):
    tu = wfp_document()["traceable_unit"]
    tu["totalVolumeM3"] = "twelve"
    r = client.post("/validate", json={"traceable_unit": tu}, headers=AUTH)
    assert r.status_code == 422
    body = r.json()
    assert body["status"] == "invalid"
    err = body["errors"][0]
    assert err["entity"] == "traceable_unit"
    assert err["index"] is None
    assert err["path"] == "totalVolumeM3"
    assert err["validator"] == "type"


def test_missing_required_is_422(client):
    tu = wfp_document()["traceable_unit"]
    del tu["harvesterId"]
    r = client.post("/validate", json={"traceable_unit": tu}, headers=AUTH)
    assert r.status_code == 422
    msgs = [e["message"] for e in r.json()["errors"]]
    assert any("harvesterId" in m for m in msgs)


def test_array_index_is_reported(client):
    good, bad = example("organization"), example("organization")
    del bad["organizationName"]
    r = client.post("/validate", json={"organization": [good, bad]}, headers=AUTH)
    assert r.status_code == 422
    assert r.json()["errors"][0]["index"] == 1


def test_unknown_entity_is_422(client):
    r = client.post("/validate", json={"wfp_project": {"x": 1}}, headers=AUTH)
    assert r.status_code == 422
    err = r.json()["errors"][0]
    assert err["entity"] == "wfp_project" and err["validator"] == "entity"


def test_non_object_body_is_422(client):
    r = client.post("/validate", json=[1, 2, 3], headers=AUTH)
    assert r.status_code == 422
    assert r.json()["errors"][0]["validator"] == "document"


def test_empty_document_is_422(client):
    r = client.post("/validate", json={}, headers=AUTH)
    assert r.status_code == 422


def test_malformed_json_is_422_not_500(client):
    r = client.post("/validate", content=b'{"material": ', headers={**AUTH, "Content-Type": "application/json"})
    assert r.status_code == 422
    assert r.json()["errors"][0]["validator"] == "json"


def test_vendored_examples_match_the_known_state(client):
    """BOOST's own CI check, run through the endpoint, against the pinned tag.

    When the schema pin moves (scripts/fetch-schema.js), re-run this: the
    known-bad set should shrink to empty on a tag that includes the upstream
    example fixes.
    """
    failing = set()
    for path in sorted(SCHEMA_DIR.glob("*/*example*.json")):
        entity = path.parent.name
        r = client.post("/validate", json={entity: json.loads(path.read_text())}, headers=AUTH)
        if r.status_code != 200:
            failing.add(entity)
    assert failing == KNOWN_BAD_EXAMPLES_AT_3_4_2


def test_validate_response_names_the_pin(client):
    pin = client.get("/version").json()["boost_schema"]
    r = client.post("/validate", json=wfp_document(), headers=AUTH)
    assert r.status_code == 200
    body = r.json()
    assert body["boost_schema"] == pin
    assert "notice" not in body


def test_matching_declared_version_has_no_notice(client):
    pin = client.get("/version").json()["boost_schema"]
    r = client.post("/validate", json=wfp_document(), headers={**AUTH, "X-BOOST-Schema": pin})
    assert r.status_code == 200
    assert "notice" not in r.json()


def test_different_declared_version_gets_a_notice_not_a_failure(client):
    pin = client.get("/version").json()["boost_schema"]
    r = client.post("/validate", json=wfp_document(), headers={**AUTH, "X-BOOST-Schema": "0.0.1"})
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "valid"
    assert "0.0.1" in body["notice"] and pin in body["notice"]


def test_invalid_response_also_names_the_pin(client):
    r = client.post("/validate", content=b"{not json", headers={**AUTH, "X-BOOST-Schema": "0.0.1"})
    assert r.status_code == 422
    body = r.json()
    assert body["status"] == "invalid"
    assert "boost_schema" in body and "notice" in body

