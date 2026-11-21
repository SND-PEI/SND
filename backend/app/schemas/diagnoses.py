from pydantic import BaseModel, JsonValue
from shared.models.statuses import FixProposalStatus


class FixProposalResponse(BaseModel):
    id: str
    # TODO: Specify the correction representation with the Worker.
    changes: JsonValue
    status: FixProposalStatus
    approved_by: str | None
