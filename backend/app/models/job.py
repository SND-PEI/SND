import uuid
from datetime import datetime

from sqlalchemy import (
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy import CheckConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from shared.models.statuses import JobStatus, JobStepStatus
from app.db.base import Base


class Job(Base):
    __tablename__ = "jobs"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id"),
        nullable=False,
        index=True,
    )

    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("conversations.id"),
        nullable=True,
        index=True,
    )

    triggering_message_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("messages.id"),
        nullable=True,
    )

    type: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
    )

    input: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict, server_default='{}')

    intent: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
    )

    missing_fields: Mapped[list | None] = mapped_column(
        JSONB,
        nullable=True,
    )

    status: Mapped[JobStatus] = mapped_column(
        Enum(
            JobStatus,
            values_callable=lambda enum: [
                item.value for item in enum
            ],
            native_enum=False,
            create_constraint=True,
            name="job_status",
        ),
        nullable=False,
        default=JobStatus.PENDING,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    steps: Mapped[list["JobStep"]] = relationship(
        back_populates="job",
        cascade="all, delete-orphan",
        order_by="JobStep.position",
    )


class JobStep(Base):
    __tablename__ = "job_steps"

    __table_args__ = (
        UniqueConstraint(
            "job_id",
            "position",
            name="uq_job_steps_position",
        ),
        CheckConstraint(
            "position >= 0",
            name="ck_job_steps_position_non_negative",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    job_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("jobs.id"),
        nullable=False,
        index=True,
    )

    position: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    name: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )

    status: Mapped[JobStepStatus] = mapped_column(
        Enum(
            JobStepStatus,
            values_callable=lambda enum: [
                item.value for item in enum
            ],
            native_enum=False,
            create_constraint=True,
            name="job_step_status",
        ),
        nullable=False,
        default=JobStepStatus.PENDING,
    )

    error: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    error_lines: Mapped[list] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
    )

    job: Mapped["Job"] = relationship(
        back_populates="steps",
    )
