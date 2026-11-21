import uuid
from datetime import datetime

from sqlalchemy import Column, Table, DateTime, ForeignKey, String, Text, CheckConstraint, text, func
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
