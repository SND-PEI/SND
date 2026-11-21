import uuid
from datetime import datetime

from sqlalchemy import (
    DateTime, ForeignKey, ForeignKeyConstraint,
    Integer, String, Text, UniqueConstraint, func
)
from sqlalchemy import CheckConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class ConfigGeneration(Base):
    __tablename__ = "config_generations"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4
    )

    job_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("jobs.id"),
        nullable=False,
        unique=True
    )

    spec_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        nullable=False
    )

    version: Mapped[int] = mapped_column(
        Integer,
        nullable=False
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now()
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["spec_id", "version"],
            [
                "network_spec_versions.spec_id",
                "network_spec_versions.version"
            ]
        ),
    )


class GeneratedConfig(Base):
    __tablename__ = "generated_configs"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4
    )

    generation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("config_generations.id"),
        nullable=False
    )

    path: Mapped[str] = mapped_column(
        String,
        nullable=False
    )

    content: Mapped[str | None] = mapped_column(
        Text,
        nullable=True
    )

    template: Mapped[str] = mapped_column(
        String,
        nullable=False
    )

    version: Mapped[int] = mapped_column(
        Integer,
        nullable=False
    )

    storage_uri: Mapped[str | None] = mapped_column(
        String,
        nullable=True
    )

    __table_args__ = (
        UniqueConstraint(
            "generation_id",
            "path",
            name="uq_generated_config_path",
        ),
        CheckConstraint(
            "content IS NOT NULL OR storage_uri IS NOT NULL",
            name="ck_generated_config_storage",
        ),
    )

