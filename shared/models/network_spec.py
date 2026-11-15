from ipaddress import IPv4Network, IPv6Network
from typing import Annotated, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)


Identifier = Annotated[str, Field(min_length=1)]
PositiveInteger = Annotated[int, Field(strict=True, gt=0)]


class ContractModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PlmnSpec(ContractModel):
    mcc: Annotated[str, Field(pattern=r"^[0-9]{3}$")]
    mnc: Annotated[str, Field(pattern=r"^[0-9]{2,3}$")]


class VirtualMachineSpec(ContractModel):
    id: Identifier
    name: Annotated[str, Field(min_length=1)]
    vcpu_count: PositiveInteger
    memory_mb: PositiveInteger
    disk_gb: PositiveInteger


class CoreSpec(ContractModel):
    # O perfil representa o core completo; as funções não são escolhidas pelo LLM.
    profile: Literal["open5gs-5g-sa"]
    vm_id: Identifier


class SliceSpec(ContractModel):
    id: Identifier
    name: Annotated[str, Field(min_length=1)]
    sst: Annotated[int, Field(strict=True, ge=0, le=255)]
    sd: Annotated[str, Field(pattern=r"^[0-9A-Fa-f]{6}$")] | None = None


class DnnSpec(ContractModel):
    name: Identifier
    subnet: IPv4Network | IPv6Network
    nat: Annotated[bool, Field(strict=True)]
    slice_id: Identifier


class GnbSpec(ContractModel):
    id: Identifier
    implementation: Literal["ueransim"]
    vm_id: Identifier
    slice_ids: Annotated[list[Identifier], Field(min_length=1)]


class UeGroupSpec(ContractModel):
    id: Identifier
    implementation: Literal["ueransim"]
    count: PositiveInteger
    vm_id: Identifier
    dnn_names: Annotated[list[Identifier], Field(min_length=1)]


class NetworkSpec(ContractModel):
    schema_version: Literal["2.0"] = "2.0"
    revision: PositiveInteger = 1
    name: Annotated[str, Field(min_length=1)]
    plmn: PlmnSpec
    tac: Annotated[int, Field(strict=True, ge=1, le=0xFFFFFF)]
    virtual_machines: Annotated[
        list[VirtualMachineSpec], Field(min_length=1, max_length=3)
    ]
    core: CoreSpec
    slices: Annotated[list[SliceSpec], Field(min_length=1)]
    dnns: Annotated[list[DnnSpec], Field(min_length=1)]
    gnbs: Annotated[list[GnbSpec], Field(min_length=1)]
    ue_groups: Annotated[list[UeGroupSpec], Field(min_length=1)]

    @field_validator("tac")
    @classmethod
    def reject_reserved_tac(cls, value: int) -> int:
        if value == 0xFFFFFE:
            raise ValueError("TAC 0xFFFFFE is reserved.")
        return value

    @model_validator(mode="after")
    def validate_identifiers_and_references(self) -> Self:
        # Acumular erros com os caminhos dos campos para o Planner os corrigir.
        errors = []

        def add_error(location: tuple, value: object, message: str) -> None:
            errors.append({
                "type": "value_error",
                "loc": location,
                "input": value,
                "ctx": {"error": ValueError(message)},
            })

        collections = {
            "virtual_machines": self.virtual_machines,
            "slices": self.slices,
            "gnbs": self.gnbs,
            "ue_groups": self.ue_groups,
        }
        for collection_name, items in collections.items():
            seen_ids: set[str] = set()
            for index, item in enumerate(items):
                if item.id in seen_ids:
                    add_error(
                        (collection_name, index, "id"), item.id,
                        f"Duplicate id '{item.id}' in '{collection_name}'.",
                    )
                seen_ids.add(item.id)

        vm_ids = {vm.id for vm in self.virtual_machines}
        if self.core.vm_id not in vm_ids:
            add_error(
                ("core", "vm_id"), self.core.vm_id,
                f"Core references unknown VM '{self.core.vm_id}'.",
            )
        for collection_name in ("gnbs", "ue_groups"):
            for index, item in enumerate(collections[collection_name]):
                if item.vm_id not in vm_ids:
                    add_error(
                        (collection_name, index, "vm_id"), item.vm_id,
                        f"'{collection_name}' item '{item.id}' references "
                        f"unknown VM '{item.vm_id}'.",
                    )

        slice_ids = {slice_spec.id for slice_spec in self.slices}
        for index, gnb in enumerate(self.gnbs):
            seen_slices: set[str] = set()
            for reference_index, slice_id in enumerate(gnb.slice_ids):
                location = ("gnbs", index, "slice_ids", reference_index)
                if slice_id not in slice_ids:
                    add_error(
                        location, slice_id,
                        f"gNB '{gnb.id}' references unknown slice '{slice_id}'.",
                    )
                if slice_id in seen_slices:
                    add_error(location, slice_id, f"Duplicate slice reference '{slice_id}'.")
                seen_slices.add(slice_id)

        dnn_names: set[str] = set()
        for index, dnn in enumerate(self.dnns):
            if dnn.name in dnn_names:
                add_error(
                    ("dnns", index, "name"), dnn.name,
                    f"Duplicate DNN name '{dnn.name}'.",
                )
            dnn_names.add(dnn.name)
            if dnn.slice_id not in slice_ids:
                add_error(
                    ("dnns", index, "slice_id"), dnn.slice_id,
                    f"DNN '{dnn.name}' references unknown slice '{dnn.slice_id}'.",
                )
            # Subnets de DNNs não podem sobrepor-se, mesmo em slices diferentes.
            for previous in self.dnns[:index]:
                if (
                    dnn.subnet.version == previous.subnet.version
                    and dnn.subnet.overlaps(previous.subnet)
                ):
                    add_error(
                        ("dnns", index, "subnet"), str(dnn.subnet),
                        f"Subnet of DNN '{dnn.name}' overlaps DNN '{previous.name}'.",
                    )

        for index, group in enumerate(self.ue_groups):
            seen_dnns: set[str] = set()
            for reference_index, dnn_name in enumerate(group.dnn_names):
                location = ("ue_groups", index, "dnn_names", reference_index)
                if dnn_name not in dnn_names:
                    add_error(
                        location, dnn_name,
                        f"UE group '{group.id}' references unknown DNN '{dnn_name}'.",
                    )
                if dnn_name in seen_dnns:
                    add_error(location, dnn_name, f"Duplicate DNN reference '{dnn_name}'.")
                seen_dnns.add(dnn_name)

        if errors:
            raise ValidationError.from_exception_data(type(self).__name__, errors)
        return self
