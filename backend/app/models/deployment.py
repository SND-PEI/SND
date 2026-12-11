import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Deployment(Base):
    __tablename__ = "deployments"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id"),
        nullable=False
    )

    spec_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        nullable=False
    )

    version: Mapped[int] = mapped_column(
        Integer,
        nullable=False
    )

    job_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("jobs.id"),
        nullable=True
    )

    status: Mapped[str] = mapped_column(
        String,
        nullable=False,
        default="pending"
    )

    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True
    )

    stopped_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True
    )


    error_lines: Mapped[list] = mapped_column(
        JSONB,
        nullable=False,
        default=list
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["spec_id", "version"],
            [
                "network_spec_versions.spec_id",
                "network_spec_versions.version"
            ]
        ),

        CheckConstraint(
            "status IN ("
            "'pending', 'deploying', 'running', "
            "'failed', 'stopping', 'stopped')",
            name="ck_deployment_status"
        ),
    )


class Node(Base):
    __tablename__ = "nodes"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4
    )

    deployment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("deployments.id"),
        nullable=False
    )

    reservation_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("reservations.id"),
        nullable=True
    )

    name: Mapped[str] = mapped_column(
        String,
        nullable=False
    )

    type: Mapped[str] = mapped_column(
        String,
        nullable=False
    )

    address: Mapped[str | None] = mapped_column(
        String,
        nullable=True
    )

    # Proxmox VM id; delete_vm needs it to remove the VM on stop.
    vmid: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True
    )

    state: Mapped[str] = mapped_column(
        String,
        nullable=False
    )

    created_by: Mapped[str] = mapped_column(
        String,
        nullable=False
    )

    __table_args__ = (
        UniqueConstraint(
            "deployment_id", "name",
            name="uq_deployment_node_name"
        ),
    )


class DeploymentCheck(Base):
    __tablename__ = "deployment_checks"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4
    )

    deployment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("deployments.id"),
        nullable=False
    )

    name: Mapped[str] = mapped_column(
        String,
        nullable=False
    )

    # What the check looked at (an NF, an IMSI, IMSI/DNN); None for whole-network checks.
    target: Mapped[str | None] = mapped_column(
        String,
        nullable=True
    )

    passed: Mapped[bool] = mapped_column(
        nullable=False
    )

    detail: Mapped[str] = mapped_column(
        String,
        nullable=False,
        default=""
    )

    checked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now()
    )
