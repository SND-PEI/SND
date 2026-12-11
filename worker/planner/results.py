"""Saídas de planeamento validadas localmente; nunca autorizam deployment."""
import json
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, field_validator
from shared.models.network_spec import NetworkSpec
from .mvp import VCPU_COUNT, MEMORY_MIB, DISK_MIB
from infrastructure.proxmox.client import NodeResources

Text = Annotated[str, Field(min_length=1, max_length=4000, pattern=r"\S")]


class ResultModel(BaseModel):
    model_config = ConfigDict(extra='forbid')


class PlanProposal(ResultModel):
    status: Literal['proposal']
    summary: Text
    assumptions: list[Text] = Field(default_factory=list, max_length=30)
    network_spec: NetworkSpec

    @field_validator("network_spec")
    @classmethod
    def deployable_vm_layout(cls, spec: NetworkSpec) -> NetworkSpec:
        # The deployer's own rule (1 VM, or core / gNB / all UE groups on 3), so the Planner
        # never proposes a layout the deployment would refuse.
        from worker.config_generator.render import vm_count
        vm_count(spec)
        for vm in spec.virtual_machines:
            if (vm.vcpu_count, vm.memory_mib, vm.disk_mib) != (VCPU_COUNT, MEMORY_MIB, DISK_MIB):
                raise ValueError(f"MVP template 136 requires {VCPU_COUNT} vCPUs, {MEMORY_MIB} MiB RAM and {DISK_MIB} MiB disk on every VM; sizes are not selected by the model.")
        return spec


class SoftwareReference(ResultModel):
    software: str
    documentation_version: str
    source: str
    deployment_version: None = None


class SoftwareVersions(ResultModel):
    status: Literal['deployment_versions_pending'] = 'deployment_versions_pending'
    references: tuple[SoftwareReference, ...]


def documentary_software_versions() -> SoftwareVersions:
    """Références locales uniquement; aucune version d'installation approuvée."""
    return SoftwareVersions(references=(
        SoftwareReference(software='open5gs', documentation_version='2.8.0',
                          source='worker/rag/knowledge/open5gs_5g_sa_core.md'),
        SoftwareReference(software='ueransim', documentation_version='3.3.0',
                          source='worker/rag/knowledge/ueransim_ran_ue.md'),
        SoftwareReference(software='mongodb', documentation_version='8.0',
                          source='worker/rag/knowledge/open5gs_5g_sa_core.md'),
    ))


class ObservedPlanProposal(PlanProposal):
    """Enriquecimento local; este campo nunca é solicitado ao modelo."""

    observed_resources: NodeResources
    software_versions: SoftwareVersions = Field(default_factory=documentary_software_versions)


class ClarificationRequest(ResultModel):
    status: Literal['clarification']
    questions: list[Text] = Field(min_length=1, max_length=10)


class PlanningBlocked(ResultModel):
    status: Literal['blocked']
    reason: Text


PlannerResult = Annotated[
    PlanProposal | ClarificationRequest | PlanningBlocked, Field(discriminator='status')
]
RESULT_ADAPTER = TypeAdapter(PlannerResult)
# Server-side constrained decoding for corrections: syntactically valid JSON that follows the schema
# (no missing braces, no extra keys). Pydantic still validates every rule the grammar cannot express.
RESULT_RESPONSE_FORMAT = {"type": "json_schema", "json_schema": {
    "name": "planner_result", "schema": RESULT_ADAPTER.json_schema(), "strict": True}}


class ResultFormatError(ValueError):
    """Mensagem segura: não inclui excertos nem nomes de chaves recebidos."""


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ResultFormatError('Duplicate JSON keys are not allowed.')
        result[key] = value
    return result


def _invalid_constant(value):
    raise ResultFormatError('Non-finite JSON numbers are not allowed.')


def parse_result(content: str) -> PlannerResult:
    # Rejeitar NaN/Infinity e duplicados antes de Pydantic normalizar o JSON.
    if not content.strip():
        raise ResultFormatError('Empty response.')
    if content.lstrip().startswith('```'):
        raise ResultFormatError('Markdown code fence detected; return a JSON object without fences.')
    try:
        json.loads(content, object_pairs_hook=_unique_object, parse_constant=_invalid_constant)
    except json.JSONDecodeError as error:
        # msg vem do parser JSON, nunca do texto recebido.
        raise ResultFormatError(
            f'JSON syntax: {error.msg} at line {error.lineno}, column {error.colno}.') from None
    # O modo JSON aceita subnet como string mas preserva validação estrita de números/bools.
    return RESULT_ADAPTER.validate_json(content, strict=True)
