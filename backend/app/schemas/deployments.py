from datetime import datetime
from pydantic import BaseModel, Field
from shared.models.statuses import DeploymentStatus


class CreateDeploymentRequest(BaseModel):
    spec_id: str
    version: int


class DeploymentAcceptedResponse(BaseModel):
    deployment_id: str
    job_id: str


class NodeResponse(BaseModel):
    name: str
    type: str
    address: str | None  # None when the VM never got an IP
    vmid: int | None = None
    state: str
    created_by: str


class DeploymentResponse(BaseModel):
    id: str
    spec_id: str
    spec_name: str | None = None
    version: int
    user_id: str
    job_id: str | None = None
    status: DeploymentStatus
    startedAt: datetime | None
    stoppedAt: datetime | None
    nodes: list[NodeResponse]
    error_lines: list[str] = Field(default_factory=list)
    # TODO: Specify reservation/resource units and UE connectivity status representation.


class DeploymentCheckResponse(BaseModel):
    name: str
    passed: bool
    detail: str
    target: str | None = None
