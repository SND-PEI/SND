from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class PluginMetadata(BaseModel):
    plugin_id: str
    name: str
    description: str
    version: str
    enabled: bool = False
    config: dict[str, Any] = Field(default_factory=dict)

    created_at: datetime | None = None
    updated_at: datetime | None = None
