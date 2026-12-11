"""Persistence views; execution state belongs to the associated job."""
from datetime import datetime
from uuid import UUID
from typing import Literal
from pydantic import Field, model_validator
from shared.models.network_spec import ContractModel, PositiveInteger
from shared.models.diagnosis import DiagnosisEvidence, DiagnosisResult
from shared.models.statuses import JobStatus


class PartialDiagnosisResult(ContractModel):
    evidence: list[DiagnosisEvidence] = Field(default_factory=list)

    @model_validator(mode='after')
    def unique_evidence(self):
        if len({item.id for item in self.evidence}) != len(self.evidence):
            raise ValueError('Evidence identifiers must be unique.')
        return self


class DiagnosisRecord(ContractModel):
    id: UUID
    deployment_id: UUID
    job_id: UUID
    spec_id: UUID
    spec_version: PositiveInteger
    with_rag: bool = Field(default=False, strict=True)
    error_code: Literal['cancelled', 'timeout', 'execution_failed'] | None = None
    status: JobStatus
    created_at: datetime
    evidence: list[DiagnosisEvidence]
    result: DiagnosisResult | None
