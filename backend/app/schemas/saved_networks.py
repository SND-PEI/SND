from datetime import datetime
from pydantic import BaseModel
from app.schemas.configurations import GeneratedConfigResponse


class SaveNetworkRequest(BaseModel):
    name: str
    spec_id: str
    version: int
    # TODO: Resolve original request and associated configs from the spec (FR29).


class UpdateSavedNetworkRequest(BaseModel):
    """Editable metadata only; NetworkSpec refinement uses conversations."""

    name: str | None = None
    # TODO: Define explicit-null semantics before integrating partial updates.


class SavedNetworkResponse(BaseModel):
    id: str
    name: str
    savedAt: datetime
    spec_id: str
    version: int
    user_request: str
    configurations: list[GeneratedConfigResponse]
