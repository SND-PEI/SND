"""Stored attempt lifecycle, separate from observed network health and job scheduling."""
from datetime import datetime
from typing import Literal
from uuid import UUID
from shared.models.network_spec import ContractModel, PositiveInteger
from shared.models.diagnosis import DiagnosisEvidence, DiagnosisResult

ExecutionState = Literal['pending', 'running', 'succeeded', 'failed', 'cancelled']
FailureCode = Literal['execution_failed', 'timeout']


class DiagnosisRecord(ContractModel):
    id: UUID
    deployment_id: UUID
    job_id: UUID
    spec_id: UUID
    spec_version: PositiveInteger
    status: ExecutionState
    purpose: Literal['investigate', 'health_check']
    include_peer_checks: bool
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    error_code: Literal['execution_failed', 'timeout', 'cancelled'] | None
    evidence: list[DiagnosisEvidence]
    result: DiagnosisResult | None
