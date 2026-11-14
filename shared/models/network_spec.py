from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator


Identifier = Annotated[str, Field(min_length=1)]
PositiveInteger = Annotated[int, Field(strict=True, gt=0)]


class ContractModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class VirtualMachineSpec(ContractModel):
    id: Identifier
    name: Annotated[str, Field(min_length=1)]
    vcpu_count: PositiveInteger
    memory_mb: PositiveInteger
    disk_gb: PositiveInteger


class NetworkFunctionSpec(ContractModel):
    id: Identifier
    name: Annotated[str, Field(min_length=1)]
    implementation: Literal["open5gs"]
    vm_id: Identifier


class SliceSpec(ContractModel):
    id: Identifier
    name: Annotated[str, Field(min_length=1)]
    sst: Annotated[int, Field(strict=True, ge=0, le=255)]
    sd: Annotated[str, Field(pattern=r"^[0-9A-Fa-f]{6}$")] | None = None


class GnbSpec(ContractModel):
    id: Identifier
    implementation: Literal["ueransim"]
    vm_id: Identifier
    slice_ids: Annotated[list[Identifier], Field(min_length=1)]


class UeSpec(ContractModel):
    id: Identifier
    implementation: Literal["ueransim"]
    vm_id: Identifier
    slice_id: Identifier


class NetworkSpec(ContractModel):
    schema_version: Literal["1.0"] = "1.0"
    revision: PositiveInteger = 1
    name: Annotated[str, Field(min_length=1)]

    virtual_machines: Annotated[
        list[VirtualMachineSpec],
        Field(min_length=1, max_length=3),
    ]

    network_functions: Annotated[
        list[NetworkFunctionSpec],
        Field(min_length=1),
    ]

    slices: Annotated[list[SliceSpec], Field(min_length=1)]
    gnbs: Annotated[list[GnbSpec], Field(min_length=1)]
    ues: Annotated[list[UeSpec], Field(min_length=1)]

    @model_validator(mode="after")
    def validate_identifiers_and_references(self) -> Self:
        # Garantir IDs únicos dentro de cada lista.
        collections = {
            "virtual_machines": self.virtual_machines,
            "network_functions": self.network_functions,
            "slices": self.slices,
            "gnbs": self.gnbs,
            "ues": self.ues,
        }

        for collection_name, items in collections.items():
            seen_ids: set[str] = set()

            for item in items:
                if item.id in seen_ids:
                    raise ValueError(
                        f"Duplicate id '{item.id}' in '{collection_name}'."
                    )
                seen_ids.add(item.id)

        # Garantir que as referências a VMs existem.
        vm_ids = {vm.id for vm in self.virtual_machines}
        vm_consumers = {
            "network_functions": self.network_functions,
            "gnbs": self.gnbs,
            "ues": self.ues,
        }

        for collection_name, items in vm_consumers.items():
            for item in items:
                if item.vm_id not in vm_ids:
                    raise ValueError(
                        f"'{collection_name}' item '{item.id}' references "
                        f"unknown VM '{item.vm_id}'."
                    )

        # Garantir que as referências a slices existem.
        slice_ids = {slice_spec.id for slice_spec in self.slices}

        for gnb in self.gnbs:
            for slice_id in gnb.slice_ids:
                if slice_id not in slice_ids:
                    raise ValueError(
                        f"gNB '{gnb.id}' references "
                        f"unknown slice '{slice_id}'."
                    )

        for ue in self.ues:
            if ue.slice_id not in slice_ids:
                raise ValueError(
                    f"UE '{ue.id}' references "
                    f"unknown slice '{ue.slice_id}'."
                )

        return self
