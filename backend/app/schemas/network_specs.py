from datetime import datetime
from pydantic import BaseModel, JsonValue


class NetworkSpecResponse(BaseModel):
    id: str
    version: int
    status: str
    createdAt: datetime
    # TODO: Define the shared Component schema with the Worker; no model exists yet.
    components: list[dict[str, JsonValue]]


class NetworkSpecVersionResponse(NetworkSpecResponse):
    """The exact version requested for review."""


class NetworkSpecDiffResponse(BaseModel):
    spec_id: str
    version: int
    # TODO: Specify the FR16 diff representation before service integration.
    changes: JsonValue


class ApprovalResponse(BaseModel):
    spec_id: str
    version: int
    approved: bool
