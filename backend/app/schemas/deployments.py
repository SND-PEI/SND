from datetime import datetime
from pydantic import BaseModel, Field


class CreateDeploymentRequest(BaseModel):
    spec_id: str
    version: int


class NodeResponse(BaseModel):
    name: str
    type: str
    address: str
    state: str
    created_by: str


class DeploymentResponse(BaseModel):
    id: str
    spec_id: str
    version: int
    user_id: str
    status: str
    startedAt: datetime | None
    stoppedAt: datetime | None
    nodes: list[NodeResponse]
    error_lines: list[str] = Field(default_factory=list)
    # TODO: Specify reservation/resource units and UE connectivity status representation.


class DeploymentCheckResponse(BaseModel):
    name: str
    passed: bool
    detail: str
