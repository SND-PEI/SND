import uuid
from datetime import datetime

from sqlalchemy import Column, Table, DateTime, ForeignKey, String, Text, CheckConstraint, ForeignKeyConstraint, UniqueConstraint, Index, Integer, Boolean, text, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.dialects.postgresql import JSONB

from app.db.base import Base

diagnosis_documents = Table(
    "diagnosis_documents",
    Base.metadata,

    Column(
        "diagnosis_id",
        UUID(as_uuid=True),
        ForeignKey("diagnoses.id"),
        primary_key=True,
    ),

    Column(
        "document_id",
        UUID(as_uuid=True),
        ForeignKey("knowledge_documents.id"),
        primary_key=True,
    ),
)

class Diagnosis(Base):
    __tablename__ = "diagnoses"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    job_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("jobs.id"),
        nullable=False,
    )

    # Nullable only for untouched pre-Diagnosis legacy rows (schema_version=NULL).
    schema_version: Mapped[str | None] = mapped_column(String(10), nullable=True)
    deployment_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("deployments.id"), nullable=True)
    spec_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    spec_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    purpose: Mapped[str | None] = mapped_column(String(20), nullable=True)
    include_peer_checks: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    request_snapshot: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    health: Mapped[str | None] = mapped_column(String(20), nullable=True)
    outcome: Mapped[str | None] = mapped_column(String(20), nullable=True)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    knowledge: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    cause_evidence_ids: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(30), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        ForeignKeyConstraint(["spec_id", "spec_version"], ["network_spec_versions.spec_id", "network_spec_versions.version"], name="fk_diagnoses_spec_revision"),
        ForeignKeyConstraint(["deployment_id", "spec_id", "spec_version"], ["deployments.id", "deployments.spec_id", "deployments.version"], name="fk_diagnoses_deployment_revision"),
        CheckConstraint("""(schema_version IS NULL AND deployment_id IS NULL AND spec_id IS NULL AND spec_version IS NULL
AND status IS NULL AND purpose IS NULL AND include_peer_checks IS NULL AND request_snapshot IS NULL
AND health IS NULL AND outcome IS NULL AND summary IS NULL AND cause_evidence_ids IS NULL
AND error_code IS NULL AND started_at IS NULL AND finished_at IS NULL)
OR (schema_version IS NOT NULL AND schema_version = '1.0' AND deployment_id IS NOT NULL
AND spec_id IS NOT NULL AND spec_version IS NOT NULL AND spec_version > 0
AND status IS NOT NULL AND status IN ('pending','running','succeeded','failed','cancelled')
AND purpose IS NOT NULL AND purpose IN ('investigate','health_check')
AND include_peer_checks IS NOT NULL AND request_snapshot IS NOT NULL AND jsonb_typeof(request_snapshot) = 'object'
AND cause_evidence_ids IS NOT NULL AND jsonb_typeof(cause_evidence_ids) = 'array')""", name='ck_diagnoses_context'),
        CheckConstraint("""schema_version IS NULL OR (
(status = 'pending' AND started_at IS NULL AND finished_at IS NULL)
OR (status = 'running' AND started_at IS NOT NULL AND finished_at IS NULL)
OR (status = 'succeeded' AND started_at IS NOT NULL AND finished_at IS NOT NULL)
OR (status IN ('failed','cancelled') AND finished_at IS NOT NULL))""", name='ck_diagnoses_lifecycle'),
        CheckConstraint("""schema_version IS NULL OR (
(status = 'succeeded' AND health IS NOT NULL AND health IN ('healthy','unhealthy','unknown')
AND outcome IS NOT NULL AND outcome IN ('healthy','diagnosed','inconclusive')
AND summary IS NOT NULL AND length(btrim(summary)) > 0 AND error_code IS NULL
AND ((health = 'healthy' AND outcome = 'healthy') OR (health != 'healthy' AND outcome != 'healthy'))
AND ((outcome = 'diagnosed' AND cause IS NOT NULL AND length(btrim(cause)) > 0 AND jsonb_array_length(cause_evidence_ids) > 0)
OR (outcome IN ('healthy','inconclusive') AND cause IS NULL AND cause_evidence_ids = '[]'::jsonb)))
OR (status != 'succeeded' AND health IS NULL AND outcome IS NULL AND summary IS NULL AND cause IS NULL
AND cause_evidence_ids = '[]'::jsonb
AND ((status IN ('pending','running') AND error_code IS NULL)
OR (status = 'failed' AND error_code IS NOT NULL AND error_code IN ('execution_failed','timeout'))
OR (status = 'cancelled' AND error_code IS NOT NULL AND error_code = 'cancelled'))))""", name='ck_diagnoses_result'),
        Index("uq_diagnoses_structured_job", "job_id", unique=True, postgresql_where=text("schema_version IS NOT NULL")),
        Index("ix_diagnoses_deployment_created", "deployment_id", "created_at", "id", postgresql_where=text("schema_version IS NOT NULL")),
    )

    cause: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    evidence: Mapped[list["DiagnosisEvidence"]] = relationship(
        back_populates="diagnosis",
    )

    fix_proposals: Mapped[list["FixProposal"]] = relationship(
        back_populates="diagnosis",
    )

    documents = relationship(
        "KnowledgeDocument",
        secondary=diagnosis_documents,
        back_populates="diagnoses",
    )

class DiagnosisEvidence(Base):
    __tablename__ = "diagnosis_evidence"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    diagnosis_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("diagnoses.id"),
        nullable=False,
    )

    tool: Mapped[str] = mapped_column(
        String,
        nullable=False,
    )

    evidence_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    position: Mapped[int | None] = mapped_column(Integer, nullable=True)
    payload: Mapped[dict | None] = mapped_column(JSONB, nullable=True)

    __table_args__ = (
        UniqueConstraint("diagnosis_id", "evidence_key", name="uq_diagnosis_evidence_key"),
        UniqueConstraint("diagnosis_id", "position", name="uq_diagnosis_evidence_position"),
        CheckConstraint("""(payload IS NULL AND evidence_key IS NULL AND position IS NULL)
OR (payload IS NOT NULL AND jsonb_typeof(payload) = 'object' AND payload ? 'id' AND payload ? 'tool'
AND jsonb_typeof(payload -> 'id') = 'string' AND jsonb_typeof(payload -> 'tool') = 'string'
AND evidence_key IS NOT NULL AND length(btrim(evidence_key)) > 0 AND position IS NOT NULL AND position BETWEEN 0 AND 12
AND payload ->> 'id' = evidence_key AND payload ->> 'tool' = tool AND command IS NULL AND output IS NULL
AND tool IN ('deployment_result','get_checks','read_logs','ue_connectivity','ping','iperf'))""", name="ck_diagnosis_evidence_payload"),
    )

    command: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    output: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    diagnosis: Mapped["Diagnosis"] = relationship(
        back_populates="evidence",
    )

class FixProposal(Base):
    __tablename__ = "fix_proposals"

    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'approved', 'rejected')",
            name="ck_fix_proposals_status",
        ),
        CheckConstraint(
            "(status = 'pending' AND approved_by IS NULL AND decided_at IS NULL)"
            " OR (status = 'approved' AND approved_by IS NOT NULL AND decided_at IS NOT NULL)"
            " OR (status = 'rejected' AND approved_by IS NULL AND decided_at IS NOT NULL)",
            name="ck_fix_proposals_decision",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    diagnosis_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("diagnoses.id"),
        nullable=False,
    )

    changes: Mapped[dict] = mapped_column(
        JSONB,
        nullable=False,
    )

    status: Mapped[str] = mapped_column(
        String,
        nullable=False,
        default="pending",
        server_default=text("'pending'"),
    )

    approved_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id"),
        nullable=True,
    )

    decided_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    diagnosis: Mapped["Diagnosis"] = relationship(
        back_populates="fix_proposals",
    )
