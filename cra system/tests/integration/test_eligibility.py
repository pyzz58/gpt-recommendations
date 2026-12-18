"""Real PostgreSQL/API acceptance for eligibility screening against records."""
from __future__ import annotations

import os
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from cra_app.documents.service import DocumentService
from cra_app.documents.storage import build_private_storage
from cra_app.eligibility.service import EligibilityService
from cra_app.governance.identity import SyntheticIdentityProvider
from cra_app.governance.service import (
    CreateSite,
    CreateStudy,
    GrantMembership,
    GovernanceService,
    ScopeContext,
)
from cra_app.main import create_app
from cra_app.platform.jobs import ProcrastinateQueue
from cra_app.shared.config import Settings
from cra_app.shared.db import build_engine, build_session_factory

pytestmark = pytest.mark.postgres

ROOT = Path(__file__).resolve().parents[1]
ARTIFACTS = ROOT / "fixtures" / "eligibility" / "artifacts"


def _database_url() -> str:
    value = os.environ.get("CRA_TEST_DATABASE_URL", "").strip()
    if not value:
        raise RuntimeError(
            "CRA_TEST_DATABASE_URL is required; eligibility tests never use SQLite"
        )
    return value


@pytest.fixture(scope="session")
def engine():
    database_engine = build_engine(_database_url())
    with database_engine.connect() as connection:
        assert str(connection.scalar(text("SHOW server_version"))).startswith(
            "18."
        )
    yield database_engine
    database_engine.dispose()


@pytest.fixture(scope="session")
def queue():
    adapter = ProcrastinateQueue(_database_url())
    adapter.ensure_schema()
    return adapter


@pytest.fixture
def session_factory(engine, queue):
    with engine.begin() as connection:
        connection.execute(
            text(
                "TRUNCATE TABLE eligibility_result_history, eligibility_results, "
                "eligibility_assessments, eligibility_matrices, "
                "outbox_events, business_jobs, parse_coverage, source_anchors, "
                "document_versions, source_documents, idempotency_records, "
                "audit_events, memberships, sites, studies CASCADE"
            )
        )
        connection.execute(
            text(
                "TRUNCATE TABLE procrastinate_events, procrastinate_jobs, "
                "procrastinate_workers, procrastinate_periodic_defers CASCADE"
            )
        )
    return build_session_factory(engine)


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        CRA_ENV="test",
        CRA_DATABASE_URL=_database_url(),
        CRA_SESSION_SECRET="synthetic-eligibility-session-secret",
        CRA_SESSION_COOKIE_SECURE=False,
        CRA_SYNTHETIC_ACTOR_ID="synthetic-cra-a",
        CRA_SYNTHETIC_TENANT_ID="synthetic-eligibility",
        CRA_SYNTHETIC_PLATFORM_ADMIN=False,
        CRA_STORAGE_BACKEND="local",
        CRA_PRIVATE_STORAGE_LOCAL_PATH=str(tmp_path / "private"),
        CRA_MODEL_PROVIDER="disabled",
        CRA_OCR_PROVIDER="disabled",
        CRA_ANALYSIS_PROVIDER="disabled",
    )


@pytest.fixture
def services(session_factory, settings, queue):
    governance = GovernanceService(session_factory)
    admin = ScopeContext(
        actor_id="synthetic-admin",
        tenant_id="synthetic-eligibility",
        authentication_source="trusted-test",
        platform_roles=frozenset({"platform_admin"}),
    )
    study = governance.create_study(
        admin,
        CreateStudy(
            expected_revision=0,
            idempotency_key="elig-study",
            code="ELIG-SYN",
            title="Synthetic eligibility study",
        ),
    )
    site_a = governance.create_site(
        admin,
        study.resource_id,
        CreateSite(
            expected_revision=0,
            idempotency_key="elig-site-a",
            code="EA",
            name="Synthetic eligibility site A",
        ),
    )
    site_b = governance.create_site(
        admin,
        study.resource_id,
        CreateSite(
            expected_revision=0,
            idempotency_key="elig-site-b",
            code="EB",
            name="Synthetic eligibility site B",
        ),
    )
    for actor, site in (
        ("synthetic-cra-a", site_a.resource_id),
        ("synthetic-cra-b", site_b.resource_id),
    ):
        governance.grant_membership(
            admin,
            study.resource_id,
            GrantMembership(
                expected_revision=0,
                idempotency_key=f"elig-grant-{actor}",
                actor_id=actor,
                role="cra",
                site_id=site,
                can_write=True,
            ),
        )
    documents = DocumentService(
        session_factory,
        storage=build_private_storage(settings),
        queue=queue,
        governance=governance,
    )
    eligibility = EligibilityService(
        session_factory,
        governance=governance,
        documents=documents,
    )
    return {
        "governance": governance,
        "admin": admin,
        "study": study.resource_id,
        "site_a": site_a.resource_id,
        "site_b": site_b.resource_id,
        "documents": documents,
        "eligibility": eligibility,
    }


@pytest.fixture
def api(settings, session_factory, services):
    application = create_app(
        settings=settings,
        session_factory=session_factory,
        identity_provider=SyntheticIdentityProvider(settings),
        document_service=services["documents"],
        eligibility_service=services["eligibility"],
    )
    with TestClient(application) as client:
        assert client.post("/api/v1/auth/synthetic/session").status_code == 200
        yield client


def _headers(client: TestClient) -> dict[str, str]:
    return {
        "X-CSRF-Token": client.cookies.get("cra_csrf"),
    }


def _upload(
    client: TestClient,
    services: dict,
    *,
    filename: str,
    content: bytes,
    key: str,
    document_type: str,
    purpose: str,
) -> dict:
    response = client.post(
        f"/api/v1/studies/{services['study']}/documents",
        headers={
            **_headers(client),
            "Idempotency-Key": key,
        },
        data={
            "title": f"Synthetic {key}",
            "document_type": document_type,
            "purpose": purpose,
            "version_label": "v1",
            "expected_revision": "0",
            "site_id": str(services["site_a"]),
        },
        files={"file": (filename, content, "application/octet-stream")},
    )
    assert response.status_code == 202, response.text
    return response.json()


def test_protocol_record_assessment_review_and_scope_are_persisted(
    api, services, settings
):
    protocol_upload = _upload(
        api,
        services,
        filename="synthetic_eligibility_protocol.docx",
        content=(ARTIFACTS / "synthetic_eligibility_protocol.docx").read_bytes(),
        key="eligibility-protocol",
        document_type="protocol",
        purpose="rule",
    )
    parsed_protocol = services["documents"].process_job(
        uuid.UUID(protocol_upload["job_id"])
    )
    assert parsed_protocol.status in {"completed", "partial"}
    preview = api.post(
        f"/api/v1/document-versions/"
        f"{protocol_upload['document_version_id']}/eligibility-preview",
        headers=_headers(api),
    )
    assert preview.status_code == 200, preview.text
    preview_body = preview.json()
    assert preview_body["inclusion_count"] == 4
    assert preview_body["exclusion_count"] == 4
    assert preview_body["automatic_completion_allowed"] is False
    assert preview_body["criteria"][0]["expected_value"] == 18

    matrix = api.post(
        "/api/v1/eligibility-matrices",
        headers={**_headers(api), "Idempotency-Key": "elig-matrix"},
        json={
            "expected_revision": 0,
            "idempotency_key": "elig-matrix",
            "source_document_version_id": protocol_upload["document_version_id"],
            "title": "Synthetic protocol inclusion/exclusion matrix",
        },
    )
    assert matrix.status_code == 200, matrix.text
    matrix_body = matrix.json()
    assert len(matrix_body["criteria"]) == 8
    assert matrix_body["provider_name"] == "anchored-eligibility-subset"

    record_upload = _upload(
        api,
        services,
        filename="synthetic_patient_record.txt",
        content=(ARTIFACTS / "synthetic_patient_record.txt").read_bytes(),
        key="eligibility-record",
        document_type="other",
        purpose="fact",
    )
    parsed_record = services["documents"].process_job(
        uuid.UUID(record_upload["job_id"])
    )
    assert parsed_record.status == "completed"

    command = {
        "expected_revision": 0,
        "idempotency_key": "elig-assessment",
        "matrix_id": matrix_body["id"],
        "record_document_version_id": record_upload["document_version_id"],
    }
    assessed = api.post(
        "/api/v1/eligibility-assessments",
        headers=_headers(api),
        json=command,
    )
    assert assessed.status_code == 200, assessed.text
    body = assessed.json()
    assert body["summary_status"] == "not_met_candidate"
    assert body["summary"]["counts"] == {
        "met": 4,
        "not_met": 3,
        "manual_review": 1,
    }
    by_key = {item["criterion_key"]: item for item in body["results"]}
    assert by_key["I01"]["outcome"] == "met"
    assert by_key["I01"]["evidence"][0]["quote"] == "年龄：64岁"
    assert by_key["I03"]["evidence"][1]["extracted_value"] == "2026-01-03"
    assert by_key["E04"]["outcome"] == "manual_review"
    assert body["automatic_completion_allowed"] is False

    replay = api.post(
        "/api/v1/eligibility-assessments",
        headers=_headers(api),
        json=command,
    )
    assert replay.status_code == 200
    assert replay.json()["id"] == body["id"]
    assessments = api.get(
        "/api/v1/eligibility-assessments",
        params={
            "study_id": str(services["study"]),
            "site_id": str(services["site_a"]),
        },
    )
    assert assessments.status_code == 200
    assert len(assessments.json()) == 1

    first_result = by_key["I01"]
    reviewed = api.patch(
        f"/api/v1/eligibility-results/{first_result['id']}",
        headers={**_headers(api), "Idempotency-Key": "elig-review"},
        json={
            "expected_revision": first_result["revision"],
            "idempotency_key": "elig-review",
            "decision": "confirmed",
            "note": "CRA checked the synthetic record quote.",
        },
    )
    assert reviewed.status_code == 200, reviewed.text
    reviewed_body = reviewed.json()
    assert reviewed_body["review_status"] == "confirmed"
    assert reviewed_body["reviewed_outcome"] == "met"
    assert reviewed_body["revision"] == 2
    assert [item["action"] for item in reviewed_body["history"]] == [
        "evaluated",
        "reviewed",
    ]
    review_replay = api.patch(
        f"/api/v1/eligibility-results/{first_result['id']}",
        headers={**_headers(api), "Idempotency-Key": "elig-review"},
        json={
            "expected_revision": first_result["revision"],
            "idempotency_key": "elig-review",
            "decision": "confirmed",
            "note": "CRA checked the synthetic record quote.",
        },
    )
    assert review_replay.status_code == 200
    assert review_replay.json()["revision"] == 2
    assert len(review_replay.json()["history"]) == 2

    detail = api.get(f"/api/v1/eligibility-assessments/{body['id']}")
    assert detail.status_code == 200
    assert (
        detail.json()["results"][0]["review_status"] == "confirmed"
    )

    provider = SyntheticIdentityProvider(settings)
    other_identity = provider.create_identity(actor_id="synthetic-cra-b")
    with TestClient(api.app) as other:
        other.cookies.set(
            "cra_session", provider.issue_session(other_identity), path="/"
        )
        denied = other.get(
            f"/api/v1/eligibility-assessments/{body['id']}"
        )
        assert denied.status_code == 403
        assert denied.json()["error"]["code"] == "authorization_denied"


def test_record_image_is_explicitly_rejected_without_pretending_ocr(api, services):
    protocol_upload = _upload(
        api,
        services,
        filename="synthetic_eligibility_protocol.docx",
        content=(ARTIFACTS / "synthetic_eligibility_protocol.docx").read_bytes(),
        key="protocol-for-image-test",
        document_type="protocol",
        purpose="rule",
    )
    services["documents"].process_job(uuid.UUID(protocol_upload["job_id"]))
    matrix = api.post(
        "/api/v1/eligibility-matrices",
        headers={**_headers(api), "Idempotency-Key": "image-matrix"},
        json={
            "expected_revision": 0,
            "idempotency_key": "image-matrix",
            "source_document_version_id": protocol_upload["document_version_id"],
            "title": "Synthetic matrix",
        },
    ).json()
    image = _upload(
        api,
        services,
        filename="synthetic_record_photo.png",
        content=(
            ROOT / "fixtures/labs/artifacts/synthetic_lab_report_eval.png"
        ).read_bytes(),
        key="record-photo",
        document_type="other",
        purpose="fact",
    )
    rejected = api.post(
        "/api/v1/eligibility-assessments",
        headers=_headers(api),
        json={
            "expected_revision": 0,
            "idempotency_key": "image-assessment",
            "matrix_id": matrix["id"],
            "record_document_version_id": image["document_version_id"],
        },
    )
    assert rejected.status_code == 422
    assert rejected.json()["error"]["code"] == "eligibility_validation_failed"
    assert "普通病历图片OCR未启用" in rejected.json()["error"]["message"]
