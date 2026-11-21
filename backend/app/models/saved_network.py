import uuid
from datetime import datetime

from sqlalchemy import (
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    UniqueConstraint,
    Integer,
    String,
    Text,
    Table,
    Column,
    func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class SavedNetwork(Base):
    __tablename__ = "saved_networks"

    __table_args__ = (
        ForeignKeyConstraint(
            ["spec_id", "version"],
            [
                "network_spec_versions.spec_id",
                "network_spec_versions.version",
            ],
            name="fk_saved_network_spec_version",
        ),
    )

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

    name: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    spec_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        nullable=False,
    )

    version: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    user_request: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )

    saved_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    user: Mapped["User"] = relationship(
        back_populates="saved_networks",
    )

    spec_version: Mapped["NetworkSpecVersion"] = relationship()

saved_network_config_generations = Table(
        "saved_network_config_generations",
        Base.metadata,

        Column(
            "saved_network_id",
            UUID(as_uuid=True),
            ForeignKey("saved_networks.id"),
            primary_key=True
        ),

        Column(
            "generation_id",
            UUID(as_uuid=True),
            ForeignKey("config_generations.id"),
            primary_key=True
        ),
    )
