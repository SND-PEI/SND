from datetime import datetime
from pydantic import BaseModel, JsonValue
from shared.models.network_spec import NetworkSpec


class NetworkSpecResponse(BaseModel):
    id: str
    status: str
    createdAt: datetime
    # The exact plan version is spec.revision, from the shared contract.
    spec: NetworkSpec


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
