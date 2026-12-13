"""Versioned diagnosis handoff; validation alone never runs tools or repairs."""

from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import Field, IPvAnyAddress, JsonValue, model_validator

from shared.models.network_spec import ContractModel, NetworkSpec, PositiveInteger

Text = Annotated[str, Field(min_length=1, pattern=r"\S")]
Role = Literal["all", "core", "gnb", "ue"]


class DeploymentVM(ContractModel):
    role: Role
    vmid: PositiveInteger
    ip: IPvAnyAddress | None


class DeploymentFailure(ContractModel):
    """Previous run_deployment observation; the legacy class/field name is retained."""

    status: Literal["ok", "deploy_failed", "not_working"]
    failed_step: Text | None = None
    # Preserve snd-check fields without inventing a different check protocol.
    checks: list[dict[str, JsonValue]] = Field(default_factory=list)
    error_lines: list[str] = Field(default_factory=list)
    vms: list[DeploymentVM] = Field(default_factory=list)

    @model_validator(mode="after")
    def unique_vms(self) -> Self:
        roles = [vm.role for vm in self.vms]
        if len(set(roles)) != len(roles) or len({vm.vmid for vm in self.vms}) != len(self.vms):
            raise ValueError("VM roles and VM IDs must be unique")
        if "all" in roles and len(roles) != 1:
            raise ValueError("all cannot be mixed with split VM roles")
        return self


class DiagnosisRequest(ContractModel):
    schema_version: Literal["1.0"] = "1.0"
    purpose: Literal["investigate", "health_check"] = "investigate"
    deployment_id: UUID
    job_id: UUID
    spec_id: UUID
    spec_version: PositiveInteger
    spec: NetworkSpec
    failure: DeploymentFailure

    @model_validator(mode="after")
    def matching_revision(self) -> Self:
        if self.purpose == "investigate" and self.failure.status == "ok":
            raise ValueError("a successful previous deployment requires health_check purpose")
        if self.spec.revision != self.spec_version:
            raise ValueError("spec_version must match spec.revision")
        return self


class Measurement(ContractModel):
    """An observed value with explicit units, not an invented quality threshold."""

    name: Text
    value: Annotated[float, Field(strict=True, ge=0, allow_inf_nan=False)]
    unit: Literal["bps", "ms", "percent", "count"]

    @model_validator(mode="after")
    def valid_percent(self) -> Self:
        if self.unit == "percent" and self.value > 100:
            raise ValueError("percentage must not exceed 100")
        return self


class TestCoverage(ContractModel):
    strategy: Literal["single", "ring", "all_pairs", "none"]
    requested: Annotated[int, Field(strict=True, ge=0)]
    executed: Annotated[int, Field(strict=True, ge=0)]

    @model_validator(mode="after")
    def valid_counts(self) -> Self:
        if self.executed > self.requested:
            raise ValueError("executed cannot exceed requested")
        return self


class DiagnosticTestResult(ContractModel):
    """Common result boundary for existing tools and future ping/iperf plugins."""

    status: Literal["pass", "fail", "unavailable", "not_applicable", "not_run", "partial"]
    targets: list[Text] = Field(default_factory=list)
    detail: Text
    measurements: list[Measurement] = Field(default_factory=list)
    coverage: TestCoverage | None = None

    @model_validator(mode="after")
    def consistent_observation(self) -> Self:
        if self.status in ("unavailable", "not_applicable", "not_run") and self.measurements:
            raise ValueError("unexecuted tests cannot claim measurements")
        if self.status == "pass" and self.coverage is not None:
            if not self.coverage.requested or self.coverage.executed != self.coverage.requested:
                raise ValueError("pass requires nonempty complete coverage")
        return self


class DiagnosisEvidence(ContractModel):
    id: Text
    tool: Literal["deployment_result", "get_checks", "read_logs", "iperf"]
    # VM attribution is optional for merged checks or deployment-level failures.
    vm_role: Role | None = None
    source: Text | None = None
    output: JsonValue
    result: DiagnosticTestResult | None = None


class KnowledgeReference(ContractModel):
    id: Text
    source: Text
    content: Annotated[str, Field(max_length=8000)]


class DiagnosisResult(ContractModel):
    schema_version: Literal["1.0"] = "1.0"
    deployment_id: UUID
    job_id: UUID
    spec_id: UUID
    spec_version: PositiveInteger
    health: Literal["healthy", "unhealthy", "unknown"] = "unknown"
    outcome: Literal["healthy", "diagnosed", "inconclusive"]
    summary: Text
    cause: Text | None = None
    probable_causes: list[Annotated[str, Field(min_length=1, max_length=160, pattern=r'\S')]] = Field(default_factory=list, max_length=13)
    evidence: list[DiagnosisEvidence] = Field(default_factory=list)
    knowledge_sources: list[KnowledgeReference] = Field(default_factory=list, max_length=40)
    knowledge_reference_ids: list[Text] = Field(default_factory=list, max_length=40)
    cause_evidence_ids: list[Text] = Field(default_factory=list)

    @model_validator(mode="after")
    def consistent_result(self) -> Self:
        if self.probable_causes and self.outcome != 'diagnosed':
            raise ValueError('Brief causes require an evidence-supported diagnosed result')
        source_ids = [item.id for item in self.knowledge_sources]
        if len(set(source_ids)) != len(source_ids) or len(set(self.knowledge_reference_ids)) != len(self.knowledge_reference_ids) or not set(self.knowledge_reference_ids) <= set(source_ids):
            raise ValueError('Invalid knowledge references')
        ids = [item.id for item in self.evidence]
        refs = self.cause_evidence_ids
        if len(set(ids)) != len(ids):
            raise ValueError("evidence IDs must be unique")
        if len(set(refs)) != len(refs) or not set(refs) <= set(ids):
            raise ValueError("cause evidence references must be unique and exist")
        by_id = {item.id: item for item in self.evidence}
        for ref in refs:
            item = by_id[ref]
            if (not item.output
                    or (item.result is not None and item.result.status in ('unavailable', 'not_applicable'))
                    or (isinstance(item.output, dict) and 'error' in item.output)):
                raise ValueError("cause requires usable evidence")
        if self.outcome == "healthy" and self.health != "healthy":
            raise ValueError("healthy outcome requires healthy observed checks")
        if self.health == "healthy" and self.outcome == "diagnosed":
            raise ValueError("healthy observations cannot claim a diagnosed cause")
        if self.outcome in ("healthy", "inconclusive"):
            if self.cause is not None or refs:
                raise ValueError("healthy/inconclusive results cannot claim a cause")
        elif self.cause is None or not refs:
            raise ValueError("diagnosed results require a cause and supporting evidence")
        return self
