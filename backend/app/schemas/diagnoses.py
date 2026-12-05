from pydantic import BaseModel
from shared.models.diagnosis import FixChanges
from shared.models.statuses import FixProposalStatus


class FixProposalResponse(BaseModel):
    id: str
    changes: FixChanges
    status: FixProposalStatus
    approved_by: str | None
