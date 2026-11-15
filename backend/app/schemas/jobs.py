from pydantic import BaseModel, Field


class JobAcceptedResponse(BaseModel):
    job_id: str


class JobResponse(BaseModel):
    id: str
    type: str
    # TODO: Specify status values with the Worker contract.
    status: str


class JobStepResponse(BaseModel):
    name: str
    status: str
    error: str | None
    error_lines: list[str] = Field(default_factory=list)
