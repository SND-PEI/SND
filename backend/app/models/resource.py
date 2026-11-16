import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint, DateTime, ForeignKey,
    Integer, String, func
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Host(Base):
    __tablename__ = "hosts"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4
    )

    name: Mapped[str] = mapped_column(
        String,
        nullable=False,
        unique=True
    )

    total_cpu: Mapped[int] = mapped_column(
        Integer,
        nullable=False
    )

    total_ram_mb: Mapped[int] = mapped_column(
        Integer,
        nullable=False
    )

    __table_args__ = (
        CheckConstraint(
            "total_cpu > 0",
            name="ck_host_positive_cpu"
        ),
        CheckConstraint(
            "total_ram_mb > 0",
            name="ck_host_positive_ram"
        ),
    )


class Reservation(Base):
    __tablename__ = "reservations"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4
    )

    job_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("jobs.id"),
        nullable=True
    )

    deployment_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("deployments.id"),
        nullable=True
    )

    host_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("hosts.id"),
        nullable=False
    )

    cpu: Mapped[int] = mapped_column(
        Integer,
        nullable=False
    )

    ram_mb: Mapped[int] = mapped_column(
        Integer,
        nullable=False
    )

    ips: Mapped[list] = mapped_column(
        JSONB,
        nullable=False,
        default=list
    )

    status: Mapped[str] = mapped_column(
        String,
        nullable=False
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now()
    )

    released_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True
    )

    __table_args__ = (
        CheckConstraint(
            "cpu > 0",
            name="ck_reservation_positive_cpu"
        ),
        CheckConstraint(
            "ram_mb > 0",
            name="ck_reservation_positive_ram"
        ),
        CheckConstraint(
            "job_id IS NOT NULL OR deployment_id IS NOT NULL",
            name="ck_reservation_owner"
        ),
    )
