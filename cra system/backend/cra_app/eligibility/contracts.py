"""Contracts for protocol eligibility extraction and record-level review."""
from __future__ import annotations

import uuid
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

CriterionKind = Literal["inclusion", "exclusion"]
CriterionParserStatus = Literal["ready", "manual_review"]
CriterionStrategy = Literal[
    "numeric",
    "list",
    "diagnosis",
    "prior_therapy",
    "pregnancy_or_lactation",
    "consent_timing",
    "consent_signed",
    "manual",
]
CriterionOutcome = Literal[
    "met",
    "not_met",
    "not_found",
    "needs_review",
    "manual_review",
]
ReviewDecision = Literal["confirmed", "changed", "needs_clarification"]


class EligibilityContract(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CriterionDefinition(EligibilityContract):
    criterion_key: str = Field(min_length=1, max_length=64)
    kind: CriterionKind
    statement: str = Field(min_length=1, max_length=10000)
    source_anchor_key: str = Field(min_length=1, max_length=512)
    source_locator: str = Field(min_length=1, max_length=512)
    source_quote: str = Field(min_length=1, max_length=10000)
    parser_status: CriterionParserStatus
    strategy: CriterionStrategy
    field_label: str | None = Field(default=None, max_length=255)
    aliases: list[str] = Field(default_factory=list, max_length=30)
    operator: str | None = Field(default=None, max_length=64)
    expected_value: Any = None
    expected_values: list[str] = Field(default_factory=list, max_length=100)
    unit: str | None = Field(default=None, max_length=64)
    parser_note: str | None = Field(default=None, max_length=1000)


class EvidenceReference(EligibilityContract):
    anchor_key: str = Field(min_length=1, max_length=512)
    quote: str = Field(min_length=1, max_length=10000)
    locator: str = Field(min_length=1, max_length=512)
    page_number: int | None = None
    bbox: list[float] | None = None
    section_path: list[str] = Field(default_factory=list)
    extracted_value: str | None = None
    extraction_note: str | None = Field(default=None, max_length=1000)


class CriterionEvaluation(EligibilityContract):
    criterion: CriterionDefinition
    outcome: CriterionOutcome
    reason_code: str = Field(min_length=1, max_length=128)
    reason_text: str = Field(min_length=1, max_length=4000)
    evidence: list[EvidenceReference] = Field(default_factory=list)


class EligibilityPreview(EligibilityContract):
    source_document_version_id: uuid.UUID
    study_id: uuid.UUID
    site_id: uuid.UUID
    protocol_title: str
    provider_name: str
    provider_version: str
    inclusion_count: int = Field(ge=0)
    exclusion_count: int = Field(ge=0)
    criteria: list[CriterionDefinition] = Field(default_factory=list)
    warnings: list[dict[str, Any]] = Field(default_factory=list)
    automatic_completion_allowed: bool = False


class EligibilityEvaluation(EligibilityContract):
    provider_name: str
    provider_version: str
    summary_status: Literal[
        "not_met_candidate",
        "evidence_gap",
        "supported_criteria_met",
    ]
    summary_text: str = Field(min_length=1, max_length=4000)
    counts: dict[str, int] = Field(default_factory=dict)
    results: list[CriterionEvaluation] = Field(default_factory=list)
    automatic_completion_allowed: bool = False


class CreateEligibilityMatrixCommand(EligibilityContract):
    expected_revision: Literal[0] = 0
    idempotency_key: str = Field(min_length=1, max_length=128)
    source_document_version_id: uuid.UUID
    title: str = Field(min_length=1, max_length=255)


class CreateEligibilityAssessmentCommand(EligibilityContract):
    expected_revision: Literal[0] = 0
    idempotency_key: str = Field(min_length=1, max_length=128)
    matrix_id: uuid.UUID
    record_document_version_id: uuid.UUID


class ReviewEligibilityResultCommand(EligibilityContract):
    expected_revision: int = Field(ge=1)
    idempotency_key: str = Field(min_length=1, max_length=128)
    decision: ReviewDecision
    final_outcome: CriterionOutcome | None = None
    note: str | None = Field(default=None, max_length=4000)

    @model_validator(mode="after")
    def validate_decision(self) -> "ReviewEligibilityResultCommand":
        if self.decision == "changed" and self.final_outcome is None:
            raise ValueError("changed review requires final_outcome")
        if self.decision != "changed" and self.final_outcome is not None:
            raise ValueError("only changed review may set final_outcome")
        if self.decision == "needs_clarification" and not (
            self.note and self.note.strip()
        ):
            raise ValueError("needs_clarification requires a note")
        return self
