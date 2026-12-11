from pydantic import BaseModel, Field
from shared.models.statuses import JobStatus, JobStepStatus


class JobAcceptedResponse(BaseModel):
    job_id: str


class JobResponse(BaseModel):
    id: str
    type: str
    status: JobStatus
    generation_id: str | None = None


class JobStepResponse(BaseModel):
    name: str
    status: JobStepStatus
    error: str | None
    error_lines: list[str] = Field(default_factory=list)
