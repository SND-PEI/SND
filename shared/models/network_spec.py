from collections import Counter
from ipaddress import IPv4Address, IPv4Network
from typing import Annotated, Literal, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)


Identifier = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9-]*$")]
MAX_UES = 1024
# Limites do Open5GS 2.8.0: com 5 DNNs no mesmo slice de um UE, ou 9 slices num UE, o UDR vai abaixo;
# com 16 DNNs na rede o SMF não arranca.
MAX_DNNS_PER_UE_SLICE = 4
MAX_SLICES_PER_UE = 8
MAX_DNNS = 15
# Os mesmos limites que o render(): DNN = rótulo DNS (3GPP); o id do grupo vai para nomes de ficheiros e units.
MAX_DNN_NAME = 63
MAX_UE_GROUP_ID = 32
MAX_GNB_ID = 32
# Cada gNB pode ter o seu operador e o NRF do Open5GS 2.8.0 não arranca com 12 ou mais.
MAX_GNBS = 11
# O Open5GS aceita 16 intervalos de IPs por DNN; cada bloco de IPs fixos pode partir um em dois.
MAX_FIXED_IP_GROUPS = 15
# Acima disto os próprios pings do snd-check deixam de ser fiáveis.
MAX_DELAY_MS = 1000
MAX_LOSS_PERCENT = 20
# Sem limite pedido, cada ligação já leva 1 Gbit/s.
MAX_SPEED_MBPS = 1000
PositiveInteger = Annotated[int, Field(strict=True, gt=0)]
PRIVATE_NETWORKS = tuple(IPv4Network(cidr) for cidr in (
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16",
))
# Redes usadas pelas próprias VMs (rede ATNoG e libvirt default). Uma subnet de DNN
# que se sobreponha a estas quebra o routing da VM sem deixar erros nos logs.
RESERVED_VM_NETWORKS = tuple(IPv4Network(cidr) for cidr in (
    "10.255.0.0/16", "192.168.122.0/24",
))


def reject_reserved_tac(value: int) -> int:
    if value == 0xFFFFFE:
        raise ValueError("TAC 0xFFFFFE is reserved.")
    return value


Tac = Annotated[int, Field(strict=True, ge=1, le=0xFFFFFF), AfterValidator(reject_reserved_tac)]


SpeedLimit = Annotated[int, Field(strict=True, ge=1, le=MAX_SPEED_MBPS)]


class ContractModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PlmnSpec(ContractModel):
    mcc: Annotated[str, Field(pattern=r"^[0-9]{3}$")]
    mnc: Annotated[str, Field(pattern=r"^[0-9]{2,3}$")]


class VirtualMachineSpec(ContractModel):
    id: Identifier
    name: Annotated[str, Field(min_length=1)]
    vcpu_count: PositiveInteger
    memory_mib: PositiveInteger = Field(description="Planned RAM in MiB (1 MiB = 1,048,576 bytes).")
    disk_mib: PositiveInteger = Field(description="Planned boot disk in MiB (1 MiB = 1,048,576 bytes).")

    @property
    def memory_bytes(self) -> int:
        """Normalização para comparar com observações da infraestrutura."""
        return self.memory_mib * 2**20

    @property
    def disk_bytes(self) -> int:
        return self.disk_mib * 2**20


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


class IpRangeSpec(ContractModel):
    first_ip: IPv4Address
    last_ip: IPv4Address


class DnnSpec(ContractModel):
    name: Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9-]*$", max_length=MAX_DNN_NAME)]
    subnet: IPv4Network
    nat: Annotated[bool, Field(strict=True)]
    slice_id: Identifier
    ip_range: IpRangeSpec | None = Field(
        default=None, description="Part of the subnet the UEs get their addresses from; null = the whole subnet.")
    delay_ms: Annotated[int, Field(strict=True, ge=1, le=MAX_DELAY_MS)] | None = Field(
        default=None, description="Simulated delay added to the traffic towards the UEs, so to every round trip; null = none.")
    loss_percent: Annotated[float, Field(ge=0.1, le=MAX_LOSS_PERCENT)] | None = Field(
        default=None, description="Simulated loss of the packets towards the UEs, at most one decimal; null = none.")

    @field_validator("loss_percent")
    @classmethod
    def one_decimal(cls, value: float | None) -> float | None:
        if value is not None and round(value, 1) != value:
            raise ValueError("loss_percent has at most one decimal.")
        return value

    @property
    def ue_addresses(self) -> tuple[IPv4Address, IPv4Address]:
        """Primeiro e último IP que um UE pode ter: sem rede, gateway (o primeiro) e broadcast."""
        return self.subnet.network_address + 2, self.subnet.broadcast_address - 1

    @field_validator("subnet")
    @classmethod
    def validate_private_subnet(cls, value: IPv4Network) -> IPv4Network:
        # is_private também inclui intervalos especiais fora dos três permitidos.
        if not any(value.subnet_of(network) for network in PRIVATE_NETWORKS):
            raise ValueError("DNN subnet must be within 10/8, 172.16/12 or 192.168/16.")
        if value.prefixlen > 30:
            raise ValueError("DNN subnet must have prefix length <= 30 (/30 or larger).")
        # overlaps cobre tanto subnets dentro da rede reservada como supernets que a contêm.
        for reserved in RESERVED_VM_NETWORKS:
            if value.overlaps(reserved):
                raise ValueError(
                    f"DNN subnet must not overlap the VM network {reserved}; choose another private range."
                )
        return value


class GnbSpec(ContractModel):
    id: Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9-]*$", max_length=MAX_GNB_ID)]
    implementation: Literal["ueransim"]
    vm_id: Identifier
    slice_ids: Annotated[list[Identifier], Field(min_length=1)]
    tac: Tac | None = Field(default=None, description="Tracking area of this gNB; null = the network's tac.")
    plmn: PlmnSpec | None = Field(default=None, description="Operator of this gNB and its UEs; null = the network's plmn.")


class FixedIpsSpec(ContractModel):
    dnn_name: Identifier
    first_ip: IPv4Address = Field(description="Address of the group's first UE; the others get the next ones, in order.")


class UeGroupSpec(ContractModel):
    id: Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9-]*$", max_length=MAX_UE_GROUP_ID)]
    implementation: Literal["ueransim"]
    count: Annotated[int, Field(strict=True, gt=0, le=MAX_UES)]
    vm_id: Identifier
    dnn_names: Annotated[list[Identifier], Field(min_length=1, max_length=MAX_DNNS)]
    gnb_id: Identifier | None = Field(
        default=None, description="gNB the group connects to; required when the network has several gNBs.")
    downlink_mbps: SpeedLimit | None = Field(
        default=None, description="Speed limit towards the UE, in Mbit/s, of each connection of each UE; null = no limit.")
    uplink_mbps: SpeedLimit | None = Field(
        default=None, description="Speed limit from the UE, in Mbit/s, of each connection of each UE; null = no limit.")
    fixed_ips: list[FixedIpsSpec] = Field(
        default_factory=list, description="DNNs where the UEs of the group have fixed addresses; the others are automatic.")


class NetworkSpec(ContractModel):
    schema_version: Literal["3.0"] = "3.0"
    revision: PositiveInteger = 1
    name: Annotated[str, Field(min_length=1)]
    plmn: PlmnSpec
    tac: Tac
    virtual_machines: Annotated[
        list[VirtualMachineSpec], Field(min_length=1, max_length=3)
    ]
    core: CoreSpec
    slices: Annotated[list[SliceSpec], Field(min_length=1)]
    dnns: Annotated[list[DnnSpec], Field(min_length=1, max_length=MAX_DNNS)]
    gnbs: Annotated[list[GnbSpec], Field(min_length=1, max_length=MAX_GNBS)]
    ue_groups: Annotated[list[UeGroupSpec], Field(min_length=1)]

    def gnb_of(self, group: UeGroupSpec) -> GnbSpec | None:
        """O gNB do grupo: o indicado, ou o único da rede. None = não existe ou falta indicar."""
        if group.gnb_id is None:
            return self.gnbs[0] if len(self.gnbs) == 1 else None
        return next((gnb for gnb in self.gnbs if gnb.id == group.gnb_id), None)

    def fixed_blocks(self, dnn: DnnSpec) -> list[tuple[int, IPv4Address, IPv4Address]]:
        """(índice do grupo, primeiro IP, último IP) de cada grupo com IPs fixos neste DNN."""
        return [(index, fixed.first_ip, fixed.first_ip + group.count - 1)
                for index, group in enumerate(self.ue_groups) for fixed in group.fixed_ips
                if fixed.dnn_name == dnn.name]

    def automatic_ranges(self, dnn: DnnSpec) -> list[tuple[IPv4Address, IPv4Address]]:
        """IPs dados automaticamente: o ip_range (ou a subnet toda) sem os fixos, que o SMF não reserva sozinho."""
        start, end = (dnn.ip_range.first_ip, dnn.ip_range.last_ip) if dnn.ip_range else dnn.ue_addresses
        ranges = []
        for _, first, last in sorted(self.fixed_blocks(dnn), key=lambda block: block[1]):
            if first > start:
                ranges.append((start, min(first - 1, end)))
            start = max(start, last + 1)
            if start > end:
                break
        if start <= end:
            ranges.append((start, end))
        return ranges

    def automatic_room(self, dnn: DnnSpec) -> int:
        """Quantos UEs podem ter IP automático. Com IPs fixos sobra sempre um: sem IPs automáticos livres
        o SMF recusa também os fixos."""
        free = sum(int(last) - int(first) + 1 for first, last in self.automatic_ranges(dnn))
        return max(0, free - 1) if self.fixed_blocks(dnn) else free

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

            # O slice de cada ligação é o do seu DNN; um grupo pode usar vários.
            dnns_per_slice = Counter(
                dnns_by_name[name].slice_id for name in group.dnn_names
                if name in dnns_by_name
            )
            group_slices = set(dnns_per_slice)
            if len(group_slices) > MAX_SLICES_PER_UE:
                add_error(
                    ("ue_groups", index, "dnn_names"), group.dnn_names,
                    f"UE group '{group.id}' uses {len(group_slices)} slices; at most {MAX_SLICES_PER_UE} per UE.",
                )
            for slice_id, dnn_count in dnns_per_slice.items():
                if dnn_count > MAX_DNNS_PER_UE_SLICE:
                    add_error(
                        ("ue_groups", index, "dnn_names"), group.dnn_names,
                        f"UE group '{group.id}' has {dnn_count} DNNs in slice '{slice_id}'; "
                        f"at most {MAX_DNNS_PER_UE_SLICE} per slice of a UE.",
                    )
            gnb = self.gnb_of(group)
            if gnb is None:
                add_error(
                    ("ue_groups", index, "gnb_id"), group.gnb_id,
                    f"UE group '{group.id}' must name its gNB: the network has several."
                    if group.gnb_id is None else
                    f"UE group '{group.id}' references unknown gNB '{group.gnb_id}'.",
                )
                continue
            for slice_id in sorted(group_slices & slice_ids - set(gnb.slice_ids)):
                add_error(
                    ("ue_groups", index, "dnn_names"), group.dnn_names,
                    f"Slice '{slice_id}' of UE group '{group.id}' is not served by its gNB '{gnb.id}'.",
                )

        total_ues = sum(group.count for group in self.ue_groups)
        if total_ues > MAX_UES:
            add_error(("ue_groups",), total_ues, f"At most {MAX_UES} total UEs are supported.")
        for index, group in enumerate(self.ue_groups):
            names = [fixed.dnn_name for fixed in group.fixed_ips]
            for fixed_index, name in enumerate(names):
                location = ("ue_groups", index, "fixed_ips", fixed_index, "dnn_name")
                if name not in group.dnn_names:
                    add_error(location, name, f"UE group '{group.id}' has fixed IPs on DNN '{name}', which it doesn't use.")
                if name in names[:fixed_index]:
                    add_error(location, name, f"Duplicate fixed IPs on DNN '{name}'.")
        if errors:  # as contas dos IPs só fazem sentido com referências certas
            raise ValidationError.from_exception_data(type(self).__name__, errors)

        for index, dnn in enumerate(self.dnns):
            lowest, highest = dnn.ue_addresses
            usable = f"{lowest} to {highest}"
            if dnn.ip_range and not lowest <= dnn.ip_range.first_ip <= dnn.ip_range.last_ip <= highest:
                add_error(("dnns", index, "ip_range"), f"{dnn.ip_range.first_ip}-{dnn.ip_range.last_ip}",
                          f"The ip_range of DNN '{dnn.name}' must be an ascending range within {usable}.")
                continue
            blocks = self.fixed_blocks(dnn)
            if len(blocks) > MAX_FIXED_IP_GROUPS:
                add_error(("dnns", index, "name"), dnn.name,
                          f"DNN '{dnn.name}': at most {MAX_FIXED_IP_GROUPS} UE groups can have fixed IPs.")
            for position, (group_index, first, last) in enumerate(blocks):
                group = self.ue_groups[group_index]
                location = ("ue_groups", group_index, "fixed_ips")
                if first < lowest or last > highest:
                    add_error(location, f"{first}-{last}",
                              f"The {group.count} fixed IPs of UE group '{group.id}' ({first} to {last}) "
                              f"must be within {usable} (DNN '{dnn.name}').")
                for other_index, other_first, other_last in blocks[:position]:
                    if first <= other_last and other_first <= last:
                        add_error(location, f"{first}-{last}",
                                  f"Fixed IPs of UE group '{group.id}' ({first} to {last}) overlap those of "
                                  f"'{self.ue_groups[other_index].id}' ({other_first} to {other_last}).")
            fixed_groups = {block[0] for block in blocks}
            count = sum(group.count for group_index, group in enumerate(self.ue_groups)
                        if dnn.name in group.dnn_names and group_index not in fixed_groups)
            room = self.automatic_room(dnn)
            if count > room:
                add_error(("dnns", index, "subnet"), str(dnn.subnet),
                          f"DNN '{dnn.name}' has room for {room} UEs with automatic IPs, but {count} are assigned.")

        if errors:
            raise ValidationError.from_exception_data(type(self).__name__, errors)
        return self
