import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy import CheckConstraint, ForeignKeyConstraint, Integer, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB

from app.db.base import Base


class NetworkSpecModel(Base):
    __tablename__ = "network_specs"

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

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    user: Mapped["User"] = relationship(
        back_populates="network_specs",
    )

    versions: Mapped[list["NetworkSpecVersion"]] = relationship(
        back_populates="network_spec",
        cascade="all, delete-orphan",
        order_by="NetworkSpecVersion.version",
    )


class NetworkSpecVersion(Base):
    __tablename__ = "network_spec_versions"

    __table_args__ = (
        CheckConstraint(
            "version > 0",
            name="ck_network_spec_versions_version",
        ),
        CheckConstraint(
            "jsonb_typeof(spec_data) = 'object'",
            name="ck_network_spec_versions_json_object",
        ),
        CheckConstraint(
            "spec_data ? 'revision' "
            "AND jsonb_typeof(spec_data -> 'revision') = 'number' "
            "AND (spec_data ->> 'revision') ~ '^[0-9]+$' "
            "AND (spec_data ->> 'revision')::numeric = version",
            name="ck_network_spec_versions_revision",
        ),
    )

    spec_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("network_specs.id"),
        primary_key=True,
    )

    version: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
    )

    status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        server_default="draft",
    )

    spec_data: Mapped[dict] = mapped_column(
        JSONB,
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    approved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    network_spec: Mapped["NetworkSpecModel"] = relationship(
        back_populates="versions",
    )

    produced_by_job_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("jobs.id"),
        nullable=True,
    )
