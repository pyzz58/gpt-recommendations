"""Persistence models for protocol eligibility criteria and record reviews."""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from cra_app.shared.db import Base

ELIGIBILITY_OUTCOMES = (
    "met",
    "not_met",
    "not_found",
    "needs_review",
    "manual_review",
)


class EligibilityMatrix(Base):
    __tablename__ = "eligibility_matrices"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "study_id", "site_id"],
            ["sites.tenant_id", "sites.study_id", "sites.id"],
            name="fk_eligibility_matrices_site",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "study_id", "source_document_version_id"],
            [
                "document_versions.tenant_id",
                "document_versions.study_id",
                "document_versions.id",
            ],
            name="fk_eligibility_matrices_document",
            ondelete="RESTRICT",
        ),
        UniqueConstraint(
            "tenant_id",
            "study_id",
            "site_id",
            "source_document_version_id",
            name="uq_eligibility_matrices_source",
        ),
        UniqueConstraint(
            "tenant_id",
            "study_id",
            "id",
            name="uq_eligibility_matrices_study_id",
        ),
        CheckConstraint(
            "revision >= 1", name="ck_eligibility_matrices_revision"
        ),
        Index(
            "ix_eligibility_matrices_scope",
            "tenant_id",
            "study_id",
            "site_id",
            "created_at",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(128), nullable=False)
    study_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    site_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    source_document_version_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    criteria_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False
    )
    warnings: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    provider_name: Mapped[str] = mapped_column(String(64), nullable=False)
    provider_version: Mapped[str] = mapped_column(String(32), nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_by: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class EligibilityAssessment(Base):
    __tablename__ = "eligibility_assessments"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "study_id", "site_id"],
            ["sites.tenant_id", "sites.study_id", "sites.id"],
            name="fk_eligibility_assessments_site",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "study_id", "matrix_id"],
            [
                "eligibility_matrices.tenant_id",
                "eligibility_matrices.study_id",
                "eligibility_matrices.id",
            ],
            name="fk_eligibility_assessments_matrix",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "study_id", "record_document_version_id"],
            [
                "document_versions.tenant_id",
                "document_versions.study_id",
                "document_versions.id",
            ],
            name="fk_eligibility_assessments_record",
            ondelete="RESTRICT",
        ),
        UniqueConstraint(
            "tenant_id",
            "study_id",
            "id",
            name="uq_eligibility_assessments_study_id",
        ),
        CheckConstraint(
            "summary_status IN ('not_met_candidate','evidence_gap',"
            "'supported_criteria_met')",
            name="ck_eligibility_assessments_summary",
        ),
        CheckConstraint(
            "revision >= 1", name="ck_eligibility_assessments_revision"
        ),
        Index(
            "ix_eligibility_assessments_scope",
            "tenant_id",
            "study_id",
            "site_id",
            "created_at",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(128), nullable=False)
    study_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    site_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    matrix_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    record_document_version_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    provider_name: Mapped[str] = mapped_column(String(64), nullable=False)
    provider_version: Mapped[str] = mapped_column(String(32), nullable=False)
    summary_status: Mapped[str] = mapped_column(String(32), nullable=False)
    summary_text: Mapped[str] = mapped_column(Text, nullable=False)
    summary_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_by: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class EligibilityResult(Base):
    __tablename__ = "eligibility_results"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "study_id", "assessment_id"],
            [
                "eligibility_assessments.tenant_id",
                "eligibility_assessments.study_id",
                "eligibility_assessments.id",
            ],
            name="fk_eligibility_results_assessment",
            ondelete="RESTRICT",
        ),
        UniqueConstraint(
            "assessment_id",
            "criterion_key",
            name="uq_eligibility_results_criterion",
        ),
        UniqueConstraint(
            "tenant_id",
            "study_id",
            "id",
            name="uq_eligibility_results_study_id",
        ),
        CheckConstraint(
            "kind IN ('inclusion','exclusion')",
            name="ck_eligibility_results_kind",
        ),
        CheckConstraint(
            "outcome IN ('met','not_met','not_found','needs_review',"
            "'manual_review')",
            name="ck_eligibility_results_outcome",
        ),
        CheckConstraint(
            "review_status IN ('unreviewed','confirmed','changed',"
            "'needs_clarification')",
            name="ck_eligibility_results_review_status",
        ),
        CheckConstraint(
            "reviewed_outcome IS NULL OR reviewed_outcome IN "
            "('met','not_met','not_found','needs_review','manual_review')",
            name="ck_eligibility_results_reviewed_outcome",
        ),
        CheckConstraint(
            "revision >= 1", name="ck_eligibility_results_revision"
        ),
        Index(
            "ix_eligibility_results_assessment_order",
            "assessment_id",
            "ordinal",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(128), nullable=False)
    study_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    site_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    assessment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)
    criterion_key: Mapped[str] = mapped_column(String(64), nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    statement: Mapped[str] = mapped_column(Text, nullable=False)
    source_locator: Mapped[str] = mapped_column(String(512), nullable=False)
    source_anchor_key: Mapped[str] = mapped_column(String(512), nullable=False)
    source_quote: Mapped[str] = mapped_column(Text, nullable=False)
    criterion_snapshot: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False
    )
    outcome: Mapped[str] = mapped_column(String(32), nullable=False)
    reason_code: Mapped[str] = mapped_column(String(128), nullable=False)
    reason_text: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False
    )
    review_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="unreviewed"
    )
    reviewed_outcome: Mapped[str | None] = mapped_column(
        String(32), nullable=True
    )
    review_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    reviewed_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_by: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class EligibilityResultHistory(Base):
    __tablename__ = "eligibility_result_history"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "study_id", "eligibility_result_id"],
            [
                "eligibility_results.tenant_id",
                "eligibility_results.study_id",
                "eligibility_results.id",
            ],
            name="fk_eligibility_history_result",
            ondelete="RESTRICT",
        ),
        UniqueConstraint(
            "eligibility_result_id",
            "ordinal",
            name="uq_eligibility_history_ordinal",
        ),
        Index(
            "ix_eligibility_history_time",
            "tenant_id",
            "study_id",
            "eligibility_result_id",
            "ordinal",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(128), nullable=False)
    study_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    site_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    eligibility_result_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)
    actor_id: Mapped[str] = mapped_column(String(128), nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
