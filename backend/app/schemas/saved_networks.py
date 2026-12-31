from datetime import datetime
from pydantic import BaseModel, Field
from app.schemas.configurations import GeneratedConfigResponse


class SaveNetworkRequest(BaseModel):
    name: str = Field(min_length=1, max_length=255, pattern=r"\S")
    spec_id: str
    version: int = Field(gt=0)


class UpdateSavedNetworkRequest(BaseModel):
    """Editable metadata only; NetworkSpec refinement uses conversations."""

    name: str | None = Field(default=None, min_length=1, max_length=255, pattern=r"\S")


class SavedNetworkResponse(BaseModel):
    id: str
    name: str = Field(min_length=1, max_length=255, pattern=r"\S")
    savedAt: datetime
    spec_id: str
    version: int = Field(gt=0)
    conversation_id: str | None
    user_request: str
    configurations: list[GeneratedConfigResponse]
