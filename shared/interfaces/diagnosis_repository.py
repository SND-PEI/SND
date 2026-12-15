"""Transaction ownership stays with the backend/worker caller; no network tools here."""
from typing import Protocol
from uuid import UUID
from shared.models.diagnosis import DiagnosisRequest, DiagnosisResult, DiagnosisEvidence
from shared.models.diagnosis_record import DiagnosisRecord


class DiagnosisAccessError(RuntimeError):
    """Uniform missing/foreign-owner failure, without disclosing another user's records."""


class DiagnosisConflictError(RuntimeError):
    """Invalid transition, conflicting replay or mismatched immutable context."""


class DiagnosisRepository(Protocol):
    async def create(self, user_id: UUID, request: DiagnosisRequest) -> DiagnosisRecord: ...
    async def get(self, user_id: UUID, diagnosis_id: UUID) -> DiagnosisRecord | None: ...
    async def list_for_deployment(self, user_id: UUID, deployment_id: UUID, *, limit: int = 20, offset: int = 0) -> list[DiagnosisRecord]: ...
    async def record_evidence(self, user_id: UUID, diagnosis_id: UUID, evidence: list[DiagnosisEvidence]) -> DiagnosisRecord: ...
    async def complete(self, user_id: UUID, diagnosis_id: UUID, result: DiagnosisResult) -> DiagnosisRecord: ...
