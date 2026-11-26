from ipaddress import IPv4Network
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
PRIVATE_NETWORKS = tuple(IPv4Network(cidr) for cidr in (
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16",
))


class ContractModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PlmnSpec(ContractModel):
    mcc: Annotated[str, Field(pattern=r"^[0-9]{3}$")]
    mnc: Annotated[str, Field(pattern=r"^[0-9]{2,3}$")]


class VirtualMachineSpec(ContractModel):
    id: Identifier
    name: Annotated[str, Field(min_length=1)]
    vcpu_count: PositiveInteger
    memory_mb: PositiveInteger = Field(description="Planned RAM in decimal MB (1 MB = 1,000,000 bytes), not MiB.")
    disk_gb: PositiveInteger = Field(description="Planned disk in decimal GB (1 GB = 1,000,000,000 bytes), not GiB.")

    @property
    def memory_bytes(self) -> int:
        """Normalização para comparar com observações da infraestrutura."""
        return self.memory_mb * 1_000_000

    @property
    def disk_bytes(self) -> int:
        return self.disk_gb * 1_000_000_000


class CoreSpec(ContractModel):
    # O perfil representa o core completo; as funções não são escolhidas pelo LLM.
    profile: Literal["open5gs-5g-sa"]
    vm_id: Identifier


class SliceSpec(ContractModel):
    id: Identifier
    name: Annotated[str, Field(min_length=1)]
    sst: Annotated[int, Field(strict=True, ge=1, le=255)]
    sd: Annotated[str, Field(pattern=r"^[0-9A-Fa-f]{6}$")] | None = None

    @field_validator("sd")
    @classmethod
    def reject_reserved_sd(cls, value: str | None) -> str | None:
        if value is not None and value.upper() == "FFFFFF":
            raise ValueError("SD FFFFFF is reserved; omit SD or use null instead.")
        return value


class DnnSpec(ContractModel):
    name: Annotated[str, Field(pattern=r"^[a-z0-9-]+$")]
    subnet: IPv4Network
    nat: Annotated[bool, Field(strict=True)]
    slice_id: Identifier

    @field_validator("subnet")
    @classmethod
    def validate_private_subnet(cls, value: IPv4Network) -> IPv4Network:
        # is_private também inclui intervalos especiais fora dos três permitidos.
        if not any(value.subnet_of(network) for network in PRIVATE_NETWORKS):
            raise ValueError("DNN subnet must be within 10/8, 172.16/12 or 192.168/16.")
        if value.prefixlen > 30:
            raise ValueError("DNN subnet must have prefix length <= 30 (/30 or larger).")
        return value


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
        seen_slice_keys: set[tuple[int, str | None]] = set()
        for index, slice_spec in enumerate(self.slices):
            key = (slice_spec.sst, slice_spec.sd.upper() if slice_spec.sd is not None else None)
            if key in seen_slice_keys:
                add_error(
                    ("slices", index, "sd"), slice_spec.sd,
                    f"Duplicate SST + SD combination: {key}.",
                )
            seen_slice_keys.add(key)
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

        dnns_by_name = {dnn.name: dnn for dnn in self.dnns}
        served_slices = {slice_id for gnb in self.gnbs for slice_id in gnb.slice_ids}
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

            group_slices = {
                dnns_by_name[name].slice_id for name in group.dnn_names
                if name in dnns_by_name
            }
            if len(group_slices) > 1:
                add_error(
                    ("ue_groups", index, "dnn_names"), group.dnn_names,
                    f"All DNNs of UE group '{group.id}' must belong to the same slice.",
                )
            for slice_id in sorted(group_slices & slice_ids - served_slices):
                add_error(
                    ("ue_groups", index, "dnn_names"), group.dnn_names,
                    f"Slice '{slice_id}' of UE group '{group.id}' is not served by any gNB.",
                )

        if errors:
            raise ValidationError.from_exception_data(type(self).__name__, errors)
        return self
