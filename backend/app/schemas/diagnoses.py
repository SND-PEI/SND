from pydantic import BaseModel, JsonValue


class FixProposalResponse(BaseModel):
    id: str
    # TODO: Specify the correction representation with the Worker.
    changes: JsonValue
    status: str
    approved_by: str | None
