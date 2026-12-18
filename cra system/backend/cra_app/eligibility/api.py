"""HTTP endpoints for protocol eligibility extraction and record review."""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict

from cra_app.eligibility.contracts import (
    CriterionDefinition,
    CreateEligibilityAssessmentCommand,
    CreateEligibilityMatrixCommand,
    EvidenceReference,
    ReviewEligibilityResultCommand,
)
from cra_app.eligibility.models import (
    EligibilityAssessment,
    EligibilityMatrix,
    EligibilityResult,
    EligibilityResultHistory,
)
from cra_app.eligibility.service import (
    EligibilityAssessmentDetail,
    EligibilityService,
    EvaluationResultDetail,
)
from cra_app.governance.api import (
    require_csrf,
    require_identity,
    scope_from_identity,
)
from cra_app.governance.identity import AuthenticatedIdentity

router = APIRouter(prefix="/api/v1", tags=["eligibility-screening"])


class EligibilityPreviewView(BaseModel):
    source_document_version_id: uuid.UUID
    study_id: uuid.UUID
    site_id: uuid.UUID
    protocol_title: str
    provider_name: str
    provider_version: str
    inclusion_count: int
    exclusion_count: int
    criteria: list[CriterionDefinition]
    warnings: list[dict[str, Any]]
    automatic_completion_allowed: bool = False


class EligibilityMatrixView(BaseModel):
    id: uuid.UUID
    study_id: uuid.UUID
    site_id: uuid.UUID
    source_document_version_id: uuid.UUID
    title: str
    criteria: list[CriterionDefinition]
    warnings: list[dict[str, Any]]
    provider_name: str
    provider_version: str
    revision: int
    created_by: str
    created_at: datetime


class EligibilityHistoryView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    ordinal: int
    actor_id: str
    action: str
    details: dict[str, Any]
    recorded_at: datetime


class EligibilityResultView(BaseModel):
    id: uuid.UUID
    assessment_id: uuid.UUID
    ordinal: int
    criterion_key: str
    kind: str
    statement: str
    source_locator: str
    source_anchor_key: str
    source_quote: str
    outcome: str
    reason_code: str
    reason_text: str
    evidence: list[EvidenceReference]
    review_status: str
    reviewed_outcome: str | None
    review_note: str | None
    reviewed_by: str | None
    reviewed_at: datetime | None
    revision: int
    history: list[EligibilityHistoryView]


class EligibilityAssessmentView(BaseModel):
    id: uuid.UUID
    study_id: uuid.UUID
    site_id: uuid.UUID
    matrix_id: uuid.UUID
    record_document_version_id: uuid.UUID
    provider_name: str
    provider_version: str
    summary_status: str
    summary_text: str
    summary: dict[str, Any]
    revision: int
    created_by: str
    created_at: datetime
    results: list[EligibilityResultView]
    automatic_completion_allowed: bool = False


class EligibilityAssessmentSummaryView(BaseModel):
    id: uuid.UUID
    matrix_id: uuid.UUID
    record_document_version_id: uuid.UUID
    summary_status: str
    summary_text: str
    created_by: str
    created_at: datetime


def _service(request: Request) -> EligibilityService:
    return request.app.state.eligibility_service


def _matrix_view(matrix: EligibilityMatrix) -> EligibilityMatrixView:
    return EligibilityMatrixView(
        id=matrix.id,
        study_id=matrix.study_id,
        site_id=matrix.site_id,
        source_document_version_id=matrix.source_document_version_id,
        title=matrix.title,
        criteria=[
            CriterionDefinition.model_validate(item)
            for item in matrix.criteria_json
        ],
        warnings=matrix.warnings,
        provider_name=matrix.provider_name,
        provider_version=matrix.provider_version,
        revision=matrix.revision,
        created_by=matrix.created_by,
        created_at=matrix.created_at,
    )


def _history_view(
    history: EligibilityResultHistory,
) -> EligibilityHistoryView:
    return EligibilityHistoryView.model_validate(history)


def _result_view(detail: EvaluationResultDetail) -> EligibilityResultView:
    result = detail.result
    return EligibilityResultView(
        id=result.id,
        assessment_id=result.assessment_id,
        ordinal=result.ordinal,
        criterion_key=result.criterion_key,
        kind=result.kind,
        statement=result.statement,
        source_locator=result.source_locator,
        source_anchor_key=result.source_anchor_key,
        source_quote=result.source_quote,
        outcome=result.outcome,
        reason_code=result.reason_code,
        reason_text=result.reason_text,
        evidence=[
            EvidenceReference.model_validate(item)
            for item in result.evidence_json
        ],
        review_status=result.review_status,
        reviewed_outcome=result.reviewed_outcome,
        review_note=result.review_note,
        reviewed_by=result.reviewed_by,
        reviewed_at=result.reviewed_at,
        revision=result.revision,
        history=[_history_view(item) for item in detail.history],
    )


def _assessment_view(
    detail: EligibilityAssessmentDetail,
) -> EligibilityAssessmentView:
    assessment = detail.assessment
    return EligibilityAssessmentView(
        id=assessment.id,
        study_id=assessment.study_id,
        site_id=assessment.site_id,
        matrix_id=assessment.matrix_id,
        record_document_version_id=assessment.record_document_version_id,
        provider_name=assessment.provider_name,
        provider_version=assessment.provider_version,
        summary_status=assessment.summary_status,
        summary_text=assessment.summary_text,
        summary=assessment.summary_json,
        revision=assessment.revision,
        created_by=assessment.created_by,
        created_at=assessment.created_at,
        results=[_result_view(item) for item in detail.results],
    )


@router.post(
    "/document-versions/{version_id}/eligibility-preview",
    response_model=EligibilityPreviewView,
    dependencies=[Depends(require_csrf)],
)
def preview_eligibility(
    version_id: uuid.UUID,
    request: Request,
    identity: AuthenticatedIdentity = Depends(require_identity),
) -> EligibilityPreviewView:
    preview = _service(request).preview_protocol(
        scope_from_identity(identity), version_id
    )
    return EligibilityPreviewView.model_validate(
        preview.model_dump(mode="json")
    )


@router.post(
    "/eligibility-matrices",
    response_model=EligibilityMatrixView,
    dependencies=[Depends(require_csrf)],
)
def create_eligibility_matrix(
    command: CreateEligibilityMatrixCommand,
    request: Request,
    identity: AuthenticatedIdentity = Depends(require_identity),
) -> EligibilityMatrixView:
    return _matrix_view(
        _service(request).create_matrix(
            scope_from_identity(identity), command
        )
    )


@router.get(
    "/eligibility-matrices",
    response_model=list[EligibilityMatrixView],
)
def list_eligibility_matrices(
    study_id: uuid.UUID,
    site_id: uuid.UUID,
    request: Request,
    identity: AuthenticatedIdentity = Depends(require_identity),
) -> list[EligibilityMatrixView]:
    return [
        _matrix_view(item)
        for item in _service(request).list_matrices(
            scope_from_identity(identity), study_id, site_id
        )
    ]


@router.post(
    "/eligibility-assessments",
    response_model=EligibilityAssessmentView,
    dependencies=[Depends(require_csrf)],
)
def create_eligibility_assessment(
    command: CreateEligibilityAssessmentCommand,
    request: Request,
    identity: AuthenticatedIdentity = Depends(require_identity),
) -> EligibilityAssessmentView:
    return _assessment_view(
        _service(request).create_assessment(
            scope_from_identity(identity), command
        )
    )


@router.get(
    "/eligibility-assessments",
    response_model=list[EligibilityAssessmentSummaryView],
)
def list_eligibility_assessments(
    study_id: uuid.UUID,
    site_id: uuid.UUID,
    request: Request,
    identity: AuthenticatedIdentity = Depends(require_identity),
) -> list[EligibilityAssessmentSummaryView]:
    return [
        EligibilityAssessmentSummaryView(
            id=item.id,
            matrix_id=item.matrix_id,
            record_document_version_id=item.record_document_version_id,
            summary_status=item.summary_status,
            summary_text=item.summary_text,
            created_by=item.created_by,
            created_at=item.created_at,
        )
        for item in _service(request).list_assessments(
            scope_from_identity(identity), study_id, site_id
        )
    ]


@router.get(
    "/eligibility-assessments/{assessment_id}",
    response_model=EligibilityAssessmentView,
)
def get_eligibility_assessment(
    assessment_id: uuid.UUID,
    request: Request,
    identity: AuthenticatedIdentity = Depends(require_identity),
) -> EligibilityAssessmentView:
    return _assessment_view(
        _service(request).get_assessment(
            scope_from_identity(identity), assessment_id
        )
    )


@router.patch(
    "/eligibility-results/{result_id}",
    response_model=EligibilityResultView,
    dependencies=[Depends(require_csrf)],
)
def review_eligibility_result(
    result_id: uuid.UUID,
    command: ReviewEligibilityResultCommand,
    request: Request,
    identity: AuthenticatedIdentity = Depends(require_identity),
) -> EligibilityResultView:
    return _result_view(
        _service(request).review_result(
            scope_from_identity(identity), result_id, command
        )
    )
