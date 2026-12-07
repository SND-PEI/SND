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


class DiagnosisEvidence(ContractModel):
    id: Text
    tool: Literal["deployment_result", "get_checks", "read_logs", "ue_connectivity"]
    # VM attribution is optional for merged checks or deployment-level failures.
    vm_role: Role | None = None
    source: Text | None = None
    output: JsonValue


class FixChanges(ContractModel):
    """A complete replacement plan, never a shell command or an implicit patch."""

    schema_version: Literal["1.0"] = "1.0"
    kind: Literal["replace_network_spec"] = "replace_network_spec"
    deployment_id: UUID
    spec_id: UUID
    base_version: PositiveInteger
    proposed_spec: NetworkSpec
    reason: Text

    @model_validator(mode="after")
    def next_revision(self) -> Self:
        if self.proposed_spec.revision != self.base_version + 1:
            raise ValueError("proposed_spec.revision must be base_version + 1")
        return self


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
    evidence: list[DiagnosisEvidence] = Field(default_factory=list)
    cause_evidence_ids: list[Text] = Field(default_factory=list)
    proposal: FixChanges | None = None

    @model_validator(mode="after")
    def consistent_result(self) -> Self:
        ids = [item.id for item in self.evidence]
        refs = self.cause_evidence_ids
        if len(set(ids)) != len(ids):
            raise ValueError("evidence IDs must be unique")
        if len(set(refs)) != len(refs) or not set(refs) <= set(ids):
            raise ValueError("cause evidence references must be unique and exist")
        if self.outcome == "healthy" and self.health != "healthy":
            raise ValueError("healthy outcome requires healthy observed checks")
        if self.health == "healthy" and self.outcome != "healthy":
            raise ValueError("healthy observations require healthy outcome")
        if self.outcome in ("healthy", "inconclusive"):
            if self.cause is not None or refs or self.proposal is not None:
                raise ValueError("healthy/inconclusive results cannot claim a cause or propose a fix")
        elif self.cause is None or not refs:
            raise ValueError("diagnosed results require a cause and supporting evidence")
        if self.proposal is not None:
            p = self.proposal
            if (p.deployment_id, p.spec_id, p.base_version) != (self.deployment_id, self.spec_id, self.spec_version):
                raise ValueError("proposal must target the diagnosed deployment and exact spec revision")
        return self
