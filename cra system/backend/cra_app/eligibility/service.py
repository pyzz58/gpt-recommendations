"""Authorized eligibility extraction, record assessment and CRA review service."""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session, sessionmaker

from cra_app.documents.models import DocumentVersion, SourceAnchor, SourceDocument
from cra_app.documents.service import DocumentService
from cra_app.eligibility.contracts import (
    CriterionDefinition,
    CreateEligibilityAssessmentCommand,
    CreateEligibilityMatrixCommand,
    EligibilityPreview,
    ReviewEligibilityResultCommand,
)
from cra_app.eligibility.evaluator import evaluate_eligibility
from cra_app.eligibility.extractor import (
    PROVIDER_NAME as EXTRACTION_PROVIDER,
    PROVIDER_VERSION as EXTRACTION_PROVIDER_VERSION,
    extract_eligibility,
)
from cra_app.eligibility.models import (
    EligibilityAssessment,
    EligibilityMatrix,
    EligibilityResult,
    EligibilityResultHistory,
)
from cra_app.governance.models import AuditEvent, IdempotencyRecord
from cra_app.governance.service import (
    GovernanceService,
    IdempotencyConflict,
    RevisionConflict,
    ScopeContext,
)
from cra_app.platform.jobs import digest_payload
from cra_app.providers.ports import ParsedAnchor

TEXT_MEDIA_TYPES = {
    "application/pdf",
    "text/plain",
    "text/csv",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}
TEXT_EXTENSIONS = (".pdf", ".txt", ".csv", ".docx")
RECORD_DOCUMENT_TYPES = {"other", "text", "manual"}


class EligibilityError(Exception):
    pass


class EligibilityNotFound(EligibilityError):
    pass


class EligibilityValidationError(EligibilityError):
    pass


class EligibilityConflict(EligibilityError):
    pass


@dataclass(frozen=True)
class EvaluationResultDetail:
    result: EligibilityResult
    history: tuple[EligibilityResultHistory, ...]


@dataclass(frozen=True)
class EligibilityAssessmentDetail:
    assessment: EligibilityAssessment
    matrix: EligibilityMatrix
    results: tuple[EvaluationResultDetail, ...]


def _parsed_anchor(row: SourceAnchor) -> ParsedAnchor:
    return ParsedAnchor(
        anchor_type=row.anchor_type,
        logical_node_id=row.logical_node_id,
        text=row.text,
        ordinal=row.ordinal,
        section_path=list(row.section_path),
        style=dict(row.style),
        page_number=row.page_number,
        bbox=row.bbox,
        table_index=row.table_index,
        row_index=row.row_index,
        column_index=row.column_index,
        footnote_id=row.footnote_id,
        metadata={},
    )


class EligibilityService:
    def __init__(
        self,
        session_factory: sessionmaker[Session],
        *,
        governance: GovernanceService | None = None,
        documents: DocumentService | None = None,
    ):
        self.session_factory = session_factory
        self.governance = governance or GovernanceService(session_factory)
        if documents is None:
            raise ValueError("eligibility service requires document service")
        self.documents = documents

    @staticmethod
    def _scope_fingerprint(
        scope: ScopeContext, study_id: uuid.UUID, site_id: uuid.UUID
    ) -> str:
        return digest_payload(
            {
                "tenant_id": scope.tenant_id,
                "study_id": str(study_id),
                "site_id": str(site_id),
            }
        )

    def _reserve(
        self,
        session: Session,
        *,
        scope: ScopeContext,
        study_id: uuid.UUID,
        site_id: uuid.UUID,
        command_name: str,
        command,
        request_payload: dict[str, Any] | None = None,
    ) -> tuple[IdempotencyRecord, bool]:
        fingerprint = self._scope_fingerprint(scope, study_id, site_id)
        request_digest = digest_payload(
            {
                "command_name": command_name,
                "scope_fingerprint": fingerprint,
                "command": command.model_dump(mode="json"),
                "request": request_payload or {},
            }
        )
        session.execute(
            pg_insert(IdempotencyRecord)
            .values(
                id=uuid.uuid4(),
                actor_id=scope.actor_id,
                tenant_id=scope.tenant_id,
                study_id=study_id,
                site_id=site_id,
                scope_fingerprint=fingerprint,
                command_name=command_name,
                idempotency_key=command.idempotency_key,
                request_digest=request_digest,
            )
            .on_conflict_do_nothing(
                index_elements=[
                    "actor_id",
                    "tenant_id",
                    "scope_fingerprint",
                    "command_name",
                    "idempotency_key",
                ]
            )
        )
        record = session.scalar(
            select(IdempotencyRecord)
            .where(
                IdempotencyRecord.actor_id == scope.actor_id,
                IdempotencyRecord.tenant_id == scope.tenant_id,
                IdempotencyRecord.scope_fingerprint == fingerprint,
                IdempotencyRecord.command_name == command_name,
                IdempotencyRecord.idempotency_key == command.idempotency_key,
            )
            .with_for_update()
        )
        if record is None:
            raise RuntimeError("failed to reserve eligibility idempotency key")
        if record.request_digest != request_digest:
            raise IdempotencyConflict(
                "idempotency key was already used with different input"
            )
        return record, record.response_resource_id is not None

    @staticmethod
    def _complete(
        record: IdempotencyRecord, resource_id: uuid.UUID, revision: int
    ) -> None:
        record.response_resource_id = resource_id
        record.response_revision = revision
        record.completed_at = datetime.now(UTC)

    def _document_for_version(
        self,
        scope: ScopeContext,
        version: DocumentVersion,
    ) -> SourceDocument:
        if version.site_id is None:
            raise EligibilityValidationError(
                "eligibility screening requires a site-scoped uploaded document"
            )
        documents = self.documents.list_documents(
            scope, version.study_id, version.site_id
        )
        document = next(
            (item for item in documents if item.id == version.document_id),
            None,
        )
        if document is None:
            raise EligibilityNotFound("source document was not found")
        return document

    def _parsed_anchors(
        self,
        scope: ScopeContext,
        version: DocumentVersion,
        *,
        role: str,
    ) -> list[ParsedAnchor]:
        filename = version.original_filename.casefold()
        if (
            version.media_type not in TEXT_MEDIA_TYPES
            and not filename.endswith(TEXT_EXTENSIONS)
        ):
            raise EligibilityValidationError(
                f"{role}当前只支持可提取文字的DOCX、文字PDF或TXT；"
                "普通病历图片OCR未启用"
            )
        if version.parse_status not in {"completed", "partial"}:
            raise EligibilityConflict(
                f"{role}尚未完成文字解析，当前状态为 {version.parse_status}"
            )
        anchors = [
            _parsed_anchor(item)
            for item in self.documents.anchors(scope, version.id)
        ]
        if not anchors:
            raise EligibilityValidationError(
                f"{role}没有可读文字锚点；扫描件或图片不能用当前能力冒充已读取"
            )
        return anchors

    def preview_protocol(
        self, scope: ScopeContext, version_id: uuid.UUID
    ) -> EligibilityPreview:
        version = self.documents.get_version(scope, version_id)
        document = self._document_for_version(scope, version)
        if document.document_type != "protocol" or document.purpose != "rule":
            raise EligibilityValidationError(
                "入排提取要求上传“方案/规则依据”资料"
            )
        anchors = self._parsed_anchors(scope, version, role="方案")
        extracted = extract_eligibility(anchors)
        return EligibilityPreview(
            source_document_version_id=version.id,
            study_id=version.study_id,
            site_id=version.site_id or uuid.UUID(int=0),
            protocol_title=document.title,
            provider_name=EXTRACTION_PROVIDER,
            provider_version=EXTRACTION_PROVIDER_VERSION,
            inclusion_count=sum(
                item.kind == "inclusion" for item in extracted.criteria
            ),
            exclusion_count=sum(
                item.kind == "exclusion" for item in extracted.criteria
            ),
            criteria=list(extracted.criteria),
            warnings=list(extracted.warnings),
        )

    def create_matrix(
        self,
        scope: ScopeContext,
        command: CreateEligibilityMatrixCommand,
    ) -> EligibilityMatrix:
        preview = self.preview_protocol(
            scope, command.source_document_version_id
        )
        if not preview.criteria:
            raise EligibilityValidationError(
                "没有可确认的入排标准；请先修正方案的明确标题和编号"
            )
        site_id = preview.site_id
        self.governance.authorize(
            scope, "write_site", preview.study_id, site_id
        )
        with self.session_factory() as session:
            session.expire_on_commit = False
            with session.begin():
                record, replayed = self._reserve(
                    session,
                    scope=scope,
                    study_id=preview.study_id,
                    site_id=site_id,
                    command_name="eligibility.matrix.create",
                    command=command,
                )
                existing = session.scalar(
                    select(EligibilityMatrix).where(
                        EligibilityMatrix.tenant_id == scope.tenant_id,
                        EligibilityMatrix.study_id == preview.study_id,
                        EligibilityMatrix.site_id == site_id,
                        EligibilityMatrix.source_document_version_id
                        == command.source_document_version_id,
                    )
                )
                if existing is not None:
                    self._complete(record, existing.id, existing.revision)
                    if replayed:
                        assert record.response_resource_id is not None
                    return existing
                matrix = EligibilityMatrix(
                    id=uuid.uuid4(),
                    tenant_id=scope.tenant_id,
                    study_id=preview.study_id,
                    site_id=site_id,
                    source_document_version_id=(
                        command.source_document_version_id
                    ),
                    title=command.title,
                    criteria_json=[
                        item.model_dump(mode="json")
                        for item in preview.criteria
                    ],
                    warnings=preview.warnings,
                    provider_name=preview.provider_name,
                    provider_version=preview.provider_version,
                    revision=1,
                    created_by=scope.actor_id,
                )
                session.add(matrix)
                session.flush()
                session.add(
                    AuditEvent(
                        id=uuid.uuid4(),
                        tenant_id=scope.tenant_id,
                        study_id=preview.study_id,
                        site_id=site_id,
                        actor_id=scope.actor_id,
                        action="eligibility.matrix.create",
                        resource_type="eligibility_matrix",
                        resource_id=matrix.id,
                        revision_before=None,
                        revision_after=matrix.revision,
                        before_state=None,
                        after_state={
                            "title": matrix.title,
                            "source_document_version_id": str(
                                matrix.source_document_version_id
                            ),
                            "criteria_count": len(preview.criteria),
                            "provider": matrix.provider_name,
                        },
                        command_name="eligibility.matrix.create",
                        correlation_id=record.id,
                    )
                )
                self._complete(record, matrix.id, matrix.revision)
                return matrix

    def list_matrices(
        self,
        scope: ScopeContext,
        study_id: uuid.UUID,
        site_id: uuid.UUID,
    ) -> list[EligibilityMatrix]:
        self.governance.authorize(scope, "read_site", study_id, site_id)
        with self.session_factory() as session:
            return list(
                session.scalars(
                    select(EligibilityMatrix)
                    .where(
                        EligibilityMatrix.tenant_id == scope.tenant_id,
                        EligibilityMatrix.study_id == study_id,
                        EligibilityMatrix.site_id == site_id,
                    )
                    .order_by(EligibilityMatrix.created_at.desc())
                )
            )

    def create_assessment(
        self,
        scope: ScopeContext,
        command: CreateEligibilityAssessmentCommand,
    ) -> EligibilityAssessmentDetail:
        with self.session_factory() as session:
            session.expire_on_commit = False
            with session.begin():
                matrix = session.scalar(
                    select(EligibilityMatrix).where(
                        EligibilityMatrix.id == command.matrix_id,
                        EligibilityMatrix.tenant_id == scope.tenant_id,
                    )
                )
                if matrix is None:
                    raise EligibilityNotFound("eligibility matrix was not found")
                self.governance.authorize(
                    scope, "write_site", matrix.study_id, matrix.site_id
                )
                version = session.scalar(
                    select(DocumentVersion).where(
                        DocumentVersion.id
                        == command.record_document_version_id,
                        DocumentVersion.tenant_id == scope.tenant_id,
                        DocumentVersion.study_id == matrix.study_id,
                        DocumentVersion.site_id == matrix.site_id,
                    )
                )
                if version is None:
                    raise EligibilityNotFound(
                        "record document version was not found in current site"
                    )
                document = session.scalar(
                    select(SourceDocument).where(
                        SourceDocument.id == version.document_id,
                        SourceDocument.tenant_id == scope.tenant_id,
                        SourceDocument.study_id == matrix.study_id,
                        SourceDocument.site_id == matrix.site_id,
                    )
                )
                if document is None:
                    raise EligibilityNotFound("record document was not found")
                if (
                    document.purpose != "fact"
                    or document.document_type not in RECORD_DOCUMENT_TYPES
                ):
                    raise EligibilityValidationError(
                        "病历核对要求上传“事实资料/其他（或文字、手册）”资料"
                    )

        anchors = self._parsed_anchors(scope, version, role="病历")
        criteria = [
            CriterionDefinition.model_validate(item)
            for item in matrix.criteria_json
        ]
        evaluation = evaluate_eligibility(criteria, anchors)

        with self.session_factory() as session:
            session.expire_on_commit = False
            with session.begin():
                # Reserve now in the same transaction as persistence.
                record, replayed = self._reserve(
                    session,
                    scope=scope,
                    study_id=matrix.study_id,
                    site_id=matrix.site_id,
                    command_name="eligibility.assessment.create",
                    command=command,
                )
                if replayed and record.response_resource_id is not None:
                    return self._assessment_detail(
                        session, scope, record.response_resource_id
                    )
                assessment = EligibilityAssessment(
                    id=uuid.uuid4(),
                    tenant_id=scope.tenant_id,
                    study_id=matrix.study_id,
                    site_id=matrix.site_id,
                    matrix_id=matrix.id,
                    record_document_version_id=version.id,
                    provider_name=evaluation.provider_name,
                    provider_version=evaluation.provider_version,
                    summary_status=evaluation.summary_status,
                    summary_text=evaluation.summary_text,
                    summary_json={
                        "counts": evaluation.counts,
                        "automatic_completion_allowed": False,
                        "limitation": (
                            "自动结果仅是逐条来源证据候选，不是最终入组决定。"
                        ),
                    },
                    revision=1,
                    created_by=scope.actor_id,
                )
                session.add(assessment)
                session.flush()
                for ordinal, item in enumerate(evaluation.results):
                    criterion = item.criterion
                    result = EligibilityResult(
                        id=uuid.uuid4(),
                        tenant_id=scope.tenant_id,
                        study_id=matrix.study_id,
                        site_id=matrix.site_id,
                        assessment_id=assessment.id,
                        ordinal=ordinal,
                        criterion_key=criterion.criterion_key,
                        kind=criterion.kind,
                        statement=criterion.statement,
                        source_locator=criterion.source_locator,
                        source_anchor_key=criterion.source_anchor_key,
                        source_quote=criterion.source_quote,
                        criterion_snapshot=criterion.model_dump(mode="json"),
                        outcome=item.outcome,
                        reason_code=item.reason_code,
                        reason_text=item.reason_text,
                        evidence_json=[
                            evidence.model_dump(mode="json")
                            for evidence in item.evidence
                        ],
                        review_status="unreviewed",
                        reviewed_outcome=None,
                        review_note=None,
                        reviewed_by=None,
                        reviewed_at=None,
                        revision=1,
                        created_by=scope.actor_id,
                    )
                    session.add(result)
                    session.flush()
                    session.add(
                        EligibilityResultHistory(
                            id=uuid.uuid4(),
                            tenant_id=scope.tenant_id,
                            study_id=matrix.study_id,
                            site_id=matrix.site_id,
                            eligibility_result_id=result.id,
                            ordinal=1,
                            actor_id=scope.actor_id,
                            action="evaluated",
                            details={
                                "outcome": result.outcome,
                                "reason_code": result.reason_code,
                                "evidence_count": len(item.evidence),
                            },
                        )
                    )
                session.add(
                    AuditEvent(
                        id=uuid.uuid4(),
                        tenant_id=scope.tenant_id,
                        study_id=matrix.study_id,
                        site_id=matrix.site_id,
                        actor_id=scope.actor_id,
                        action="eligibility.assessment.create",
                        resource_type="eligibility_assessment",
                        resource_id=assessment.id,
                        revision_before=None,
                        revision_after=assessment.revision,
                        before_state=None,
                        after_state={
                            "matrix_id": str(matrix.id),
                            "record_document_version_id": str(version.id),
                            "summary_status": assessment.summary_status,
                            "result_count": len(evaluation.results),
                            "provider": assessment.provider_name,
                        },
                        command_name="eligibility.assessment.create",
                        correlation_id=record.id,
                    )
                )
                self._complete(record, assessment.id, assessment.revision)
                return self._assessment_detail(session, scope, assessment.id)

    def _assessment_detail(
        self,
        session: Session,
        scope: ScopeContext,
        assessment_id: uuid.UUID,
    ) -> EligibilityAssessmentDetail:
        assessment = session.scalar(
            select(EligibilityAssessment).where(
                EligibilityAssessment.id == assessment_id,
                EligibilityAssessment.tenant_id == scope.tenant_id,
            )
        )
        if assessment is None:
            raise EligibilityNotFound("eligibility assessment was not found")
        matrix = session.scalar(
            select(EligibilityMatrix).where(
                EligibilityMatrix.id == assessment.matrix_id,
                EligibilityMatrix.tenant_id == scope.tenant_id,
            )
        )
        if matrix is None:
            raise EligibilityNotFound("eligibility matrix was not found")
        rows = list(
            session.scalars(
                select(EligibilityResult)
                .where(
                    EligibilityResult.assessment_id == assessment.id,
                    EligibilityResult.tenant_id == scope.tenant_id,
                )
                .order_by(EligibilityResult.ordinal)
            )
        )
        results: list[EvaluationResultDetail] = []
        for row in rows:
            history = tuple(
                session.scalars(
                    select(EligibilityResultHistory)
                    .where(
                        EligibilityResultHistory.eligibility_result_id
                        == row.id
                    )
                    .order_by(EligibilityResultHistory.ordinal)
                )
            )
            results.append(EvaluationResultDetail(result=row, history=history))
        return EligibilityAssessmentDetail(
            assessment=assessment,
            matrix=matrix,
            results=tuple(results),
        )

    def get_assessment(
        self, scope: ScopeContext, assessment_id: uuid.UUID
    ) -> EligibilityAssessmentDetail:
        with self.session_factory() as session:
            assessment = session.scalar(
                select(EligibilityAssessment).where(
                    EligibilityAssessment.id == assessment_id,
                    EligibilityAssessment.tenant_id == scope.tenant_id,
                )
            )
            if assessment is None:
                raise EligibilityNotFound("eligibility assessment was not found")
            self.governance.authorize(
                scope, "read_site", assessment.study_id, assessment.site_id
            )
            return self._assessment_detail(session, scope, assessment.id)

    def list_assessments(
        self,
        scope: ScopeContext,
        study_id: uuid.UUID,
        site_id: uuid.UUID,
    ) -> list[EligibilityAssessment]:
        self.governance.authorize(scope, "read_site", study_id, site_id)
        with self.session_factory() as session:
            return list(
                session.scalars(
                    select(EligibilityAssessment)
                    .where(
                        EligibilityAssessment.tenant_id == scope.tenant_id,
                        EligibilityAssessment.study_id == study_id,
                        EligibilityAssessment.site_id == site_id,
                    )
                    .order_by(EligibilityAssessment.created_at.desc())
                )
            )

    def review_result(
        self,
        scope: ScopeContext,
        result_id: uuid.UUID,
        command: ReviewEligibilityResultCommand,
    ) -> EvaluationResultDetail:
        with self.session_factory() as session:
            session.expire_on_commit = False
            with session.begin():
                result = session.scalar(
                    select(EligibilityResult)
                    .where(
                        EligibilityResult.id == result_id,
                        EligibilityResult.tenant_id == scope.tenant_id,
                    )
                    .with_for_update()
                )
                if result is None:
                    raise EligibilityNotFound("eligibility result was not found")
                self.governance.authorize(
                    scope, "write_site", result.study_id, result.site_id
                )
                record, replayed = self._reserve(
                    session,
                    scope=scope,
                    study_id=result.study_id,
                    site_id=result.site_id,
                    command_name="eligibility.result.review",
                    command=command,
                    request_payload={"result_id": str(result.id)},
                )
                if replayed and record.response_resource_id is not None:
                    existing = session.get(
                        EligibilityResult, record.response_resource_id
                    )
                    if existing is None:
                        raise EligibilityNotFound(
                            "replayed eligibility result was not found"
                        )
                    return self._result_detail(session, existing)
                if result.revision != command.expected_revision:
                    raise RevisionConflict(
                        "eligibility result revision changed",
                        current_revision=result.revision,
                    )
                before = {
                    "review_status": result.review_status,
                    "reviewed_outcome": result.reviewed_outcome,
                    "review_note": result.review_note,
                    "revision": result.revision,
                }
                result.review_status = command.decision
                result.reviewed_outcome = (
                    command.final_outcome
                    if command.decision == "changed"
                    else result.outcome
                    if command.decision == "confirmed"
                    else None
                )
                result.review_note = (
                    command.note.strip() if command.note and command.note.strip() else None
                )
                result.reviewed_by = scope.actor_id
                result.reviewed_at = datetime.now(UTC)
                result.revision += 1
                session.flush()
                max_ordinal = session.scalar(
                    select(func.max(EligibilityResultHistory.ordinal)).where(
                        EligibilityResultHistory.eligibility_result_id
                        == result.id
                    )
                )
                session.add(
                    EligibilityResultHistory(
                        id=uuid.uuid4(),
                        tenant_id=scope.tenant_id,
                        study_id=result.study_id,
                        site_id=result.site_id,
                        eligibility_result_id=result.id,
                        ordinal=(max_ordinal or 0) + 1,
                        actor_id=scope.actor_id,
                        action="reviewed",
                        details={
                            "decision": command.decision,
                            "final_outcome": command.final_outcome,
                            "note": result.review_note,
                        },
                    )
                )
                session.add(
                    AuditEvent(
                        id=uuid.uuid4(),
                        tenant_id=scope.tenant_id,
                        study_id=result.study_id,
                        site_id=result.site_id,
                        actor_id=scope.actor_id,
                        action="eligibility.result.review",
                        resource_type="eligibility_result",
                        resource_id=result.id,
                        revision_before=before["revision"],  # type: ignore[arg-type]
                        revision_after=result.revision,
                        before_state=before,
                        after_state={
                            "review_status": result.review_status,
                            "reviewed_outcome": result.reviewed_outcome,
                            "review_note": result.review_note,
                            "revision": result.revision,
                        },
                        command_name="eligibility.result.review",
                        correlation_id=record.id,
                    )
                )
                session.flush()
                self._complete(record, result.id, result.revision)
                return self._result_detail(session, result)

    @staticmethod
    def _result_detail(
        session: Session, result: EligibilityResult
    ) -> EvaluationResultDetail:
        history = tuple(
            session.scalars(
                select(EligibilityResultHistory)
                .where(
                    EligibilityResultHistory.eligibility_result_id == result.id
                )
                .order_by(EligibilityResultHistory.ordinal)
            )
        )
        return EvaluationResultDetail(result=result, history=history)
