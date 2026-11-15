from pydantic import BaseModel


class JobAcceptedResponse(BaseModel):
    job_id: str


class JobResponse(BaseModel):
    id: str
    type: str
    intent: str
    missing_fields: list[str]
    # TODO: Specify status values with the Worker contract.
    status: str


class JobStepResponse(BaseModel):
    name: str
    status: str
    error: str | None
