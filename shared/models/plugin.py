from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator


class PluginMetadata(BaseModel):
    plugin_id: str
    agent: Literal["planner", "diagnosis"] = Field(default=None, validate_default=True)

    @field_validator("agent", mode="before")
    @classmethod
    def legacy_owner(cls, value, info):
        if value is None:
            return "diagnosis" if info.data.get("plugin_id") in {"checks", "logs"} else "planner"
        return value

    name: str
    description: str
    version: str
    enabled: bool = False
    config: dict[str, Any] = Field(default_factory=dict)

    created_at: datetime | None = None
    updated_at: datetime | None = None
