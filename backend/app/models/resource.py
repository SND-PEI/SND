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
