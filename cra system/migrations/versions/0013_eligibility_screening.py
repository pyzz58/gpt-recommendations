"""Add source-grounded eligibility matrices, record assessments and reviews.

Revision ID: 0013_eligibility_screening
Revises: 0012_template_review
Create Date: 2026-12-18
"""
from __future__ import annotations

from typing import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0013_eligibility_screening"
down_revision: str | None = "0012_template_review"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _scope_columns() -> list[sa.Column]:
    return [
        sa.Column("tenant_id", sa.String(length=128), nullable=False),
        sa.Column("study_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("site_id", postgresql.UUID(as_uuid=True), nullable=False),
    ]


def upgrade() -> None:
    op.create_table(
        "eligibility_matrices",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        *_scope_columns(),
        sa.Column(
            "source_document_version_id",
            postgresql.UUID(as_uuid=True),
            nullable=False,
        ),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("criteria_json", postgresql.JSONB(), nullable=False),
        sa.Column("warnings", postgresql.JSONB(), nullable=False),
        sa.Column("provider_name", sa.String(64), nullable=False),
        sa.Column("provider_version", sa.String(32), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("created_by", sa.String(128), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "study_id", "site_id"],
            ["sites.tenant_id", "sites.study_id", "sites.id"],
            name="fk_eligibility_matrices_site",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "study_id", "source_document_version_id"],
            [
                "document_versions.tenant_id",
                "document_versions.study_id",
                "document_versions.id",
            ],
            name="fk_eligibility_matrices_document",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint(
            "tenant_id",
            "study_id",
            "site_id",
            "source_document_version_id",
            name="uq_eligibility_matrices_source",
        ),
        sa.UniqueConstraint(
            "tenant_id",
            "study_id",
            "id",
            name="uq_eligibility_matrices_study_id",
        ),
        sa.CheckConstraint(
            "revision >= 1", name="ck_eligibility_matrices_revision"
        ),
    )
    op.create_index(
        "ix_eligibility_matrices_scope",
        "eligibility_matrices",
        ["tenant_id", "study_id", "site_id", "created_at"],
    )

    op.create_table(
        "eligibility_assessments",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        *_scope_columns(),
        sa.Column("matrix_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "record_document_version_id",
            postgresql.UUID(as_uuid=True),
            nullable=False,
        ),
        sa.Column("provider_name", sa.String(64), nullable=False),
        sa.Column("provider_version", sa.String(32), nullable=False),
        sa.Column("summary_status", sa.String(32), nullable=False),
        sa.Column("summary_text", sa.Text(), nullable=False),
        sa.Column("summary_json", postgresql.JSONB(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("created_by", sa.String(128), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "study_id", "site_id"],
            ["sites.tenant_id", "sites.study_id", "sites.id"],
            name="fk_eligibility_assessments_site",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "study_id", "matrix_id"],
            [
                "eligibility_matrices.tenant_id",
                "eligibility_matrices.study_id",
                "eligibility_matrices.id",
            ],
            name="fk_eligibility_assessments_matrix",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "study_id", "record_document_version_id"],
            [
                "document_versions.tenant_id",
                "document_versions.study_id",
                "document_versions.id",
            ],
            name="fk_eligibility_assessments_record",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint(
            "tenant_id",
            "study_id",
            "id",
            name="uq_eligibility_assessments_study_id",
        ),
        sa.CheckConstraint(
            "summary_status IN ('not_met_candidate','evidence_gap',"
            "'supported_criteria_met')",
            name="ck_eligibility_assessments_summary",
        ),
        sa.CheckConstraint(
            "revision >= 1", name="ck_eligibility_assessments_revision"
        ),
    )
    op.create_index(
        "ix_eligibility_assessments_scope",
        "eligibility_assessments",
        ["tenant_id", "study_id", "site_id", "created_at"],
    )

    op.create_table(
        "eligibility_results",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        *_scope_columns(),
        sa.Column(
            "assessment_id", postgresql.UUID(as_uuid=True), nullable=False
        ),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("criterion_key", sa.String(64), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("statement", sa.Text(), nullable=False),
        sa.Column("source_locator", sa.String(512), nullable=False),
        sa.Column("source_anchor_key", sa.String(512), nullable=False),
        sa.Column("source_quote", sa.Text(), nullable=False),
        sa.Column("criterion_snapshot", postgresql.JSONB(), nullable=False),
        sa.Column("outcome", sa.String(32), nullable=False),
        sa.Column("reason_code", sa.String(128), nullable=False),
        sa.Column("reason_text", sa.Text(), nullable=False),
        sa.Column("evidence_json", postgresql.JSONB(), nullable=False),
        sa.Column(
            "review_status",
            sa.String(32),
            nullable=False,
            server_default=sa.text("'unreviewed'"),
        ),
        sa.Column("reviewed_outcome", sa.String(32), nullable=True),
        sa.Column("review_note", sa.Text(), nullable=True),
        sa.Column("reviewed_by", sa.String(128), nullable=True),
        sa.Column(
            "reviewed_at", sa.DateTime(timezone=True), nullable=True
        ),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("created_by", sa.String(128), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "study_id", "assessment_id"],
            [
                "eligibility_assessments.tenant_id",
                "eligibility_assessments.study_id",
                "eligibility_assessments.id",
            ],
            name="fk_eligibility_results_assessment",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint(
            "assessment_id",
            "criterion_key",
            name="uq_eligibility_results_criterion",
        ),
        sa.UniqueConstraint(
            "tenant_id",
            "study_id",
            "id",
            name="uq_eligibility_results_study_id",
        ),
        sa.CheckConstraint(
            "kind IN ('inclusion','exclusion')",
            name="ck_eligibility_results_kind",
        ),
        sa.CheckConstraint(
            "outcome IN ('met','not_met','not_found','needs_review',"
            "'manual_review')",
            name="ck_eligibility_results_outcome",
        ),
        sa.CheckConstraint(
            "review_status IN ('unreviewed','confirmed','changed',"
            "'needs_clarification')",
            name="ck_eligibility_results_review_status",
        ),
        sa.CheckConstraint(
            "reviewed_outcome IS NULL OR reviewed_outcome IN "
            "('met','not_met','not_found','needs_review','manual_review')",
            name="ck_eligibility_results_reviewed_outcome",
        ),
        sa.CheckConstraint(
            "revision >= 1", name="ck_eligibility_results_revision"
        ),
    )
    op.create_index(
        "ix_eligibility_results_assessment_order",
        "eligibility_results",
        ["assessment_id", "ordinal"],
    )

    op.create_table(
        "eligibility_result_history",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        *_scope_columns(),
        sa.Column(
            "eligibility_result_id",
            postgresql.UUID(as_uuid=True),
            nullable=False,
        ),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("actor_id", sa.String(128), nullable=False),
        sa.Column("action", sa.String(64), nullable=False),
        sa.Column("details", postgresql.JSONB(), nullable=False),
        sa.Column(
            "recorded_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "study_id", "eligibility_result_id"],
            [
                "eligibility_results.tenant_id",
                "eligibility_results.study_id",
                "eligibility_results.id",
            ],
            name="fk_eligibility_history_result",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint(
            "eligibility_result_id",
            "ordinal",
            name="uq_eligibility_history_ordinal",
        ),
    )
    op.create_index(
        "ix_eligibility_history_time",
        "eligibility_result_history",
        ["tenant_id", "study_id", "eligibility_result_id", "ordinal"],
    )
    op.execute(
        """
        CREATE FUNCTION cra_reject_eligibility_history_mutation()
        RETURNS trigger AS $$
        BEGIN
          RAISE EXCEPTION 'eligibility_result_history is append-only';
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        """
        CREATE TRIGGER eligibility_result_history_no_update
        BEFORE UPDATE OR DELETE ON eligibility_result_history
        FOR EACH ROW EXECUTE FUNCTION cra_reject_eligibility_history_mutation()
        """
    )


def downgrade() -> None:
    op.execute(
        "DROP TRIGGER IF EXISTS eligibility_result_history_no_update "
        "ON eligibility_result_history"
    )
    op.execute(
        "DROP FUNCTION IF EXISTS cra_reject_eligibility_history_mutation()"
    )
    op.drop_table("eligibility_result_history")
    op.drop_table("eligibility_results")
    op.drop_table("eligibility_assessments")
    op.drop_table("eligibility_matrices")
