from collections import Counter
from ipaddress import IPv4Address, IPv4Network
from itertools import combinations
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
# nr-ue doesn't start with more; each group is one nr-ue.
MAX_UES_PER_GROUP = 512
# Open5GS 2.8.0 limits: with 5 DNNs on the same slice of a UE, or 9 slices on a UE, the UDR crashes;
# with 16 DNNs in the network the SMF doesn't start.
MAX_DNNS_PER_UE_SLICE = 4
MAX_SLICES_PER_UE = 8
MAX_DNNS = 15
# Same limits as render(): DNN = DNS label (3GPP); the group id goes into file and unit names.
MAX_DNN_NAME = 63
MAX_UE_GROUP_ID = 32
MAX_GNB_ID = 32
# Each gNB can have its own operator and the Open5GS 2.8.0 NRF doesn't start with 12 or more.
MAX_GNBS = 11
# Open5GS accepts 16 address ranges per DNN; each block of fixed IPs can split one in two.
MAX_RANGES = 16
# Open5GS keeps room for 4 connections per UE of its global.max.ue; with one more the AMF stops.
MAX_CONNECTIONS = 4 * MAX_UES
# Open5GS ignores the ones after the 8th, on each connection.
MAX_NETWORKS_BEHIND = 8
# Above this snd-check's own pings stop being reliable.
MAX_DELAY_MS = 1000
MAX_LOSS_PERCENT = 20
# Without a limit each connection already gets 1 Gbit/s.
MAX_SPEED_MBPS = 1000
MAX_NETWORK_NAME = 64
# (step, longest) in seconds: the message to the UE has 5 bits for the number. (It could also
# carry 32 to 62 s in steps of 2; left out.)
T3512_STEPS = ((30, 31 * 30), (60, 31 * 60), (600, 31 * 600), (3600, 31 * 3600))
PositiveInteger = Annotated[int, Field(strict=True, gt=0)]
# Each one is a client of the NRF and the SCP, and Open5GS only has room for 64: with 15 of each, some SMFs stay out.
# There can be one UPF per DNN, they don't talk to the NRF.
MAX_AMFS = MAX_SMFS = 8
# Of an extra AMF, SMF or UPF: goes into its unit and file names.
ProgramName = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9-]*$", max_length=32)]
PRIVATE_NETWORKS = tuple(IPv4Network(cidr) for cidr in (
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16",
))
# Networks used by the VMs themselves (ATNoG network and libvirt default). A DNN subnet
# that overlaps them breaks the VM's routing without leaving errors in the logs.
RESERVED_VM_NETWORKS = tuple(IPv4Network(cidr) for cidr in (
    "10.255.0.0/16", "192.168.122.0/24",
))


def reject_reserved_tac(value: int) -> int:
    if value == 0xFFFFFE:
        raise ValueError("TAC 0xFFFFFE is reserved.")
    return value


Tac = Annotated[int, Field(strict=True, ge=1, le=0xFFFFFF), AfterValidator(reject_reserved_tac)]


def reject_unsendable_t3512(value: int) -> int:
    allowed = [n for step, longest in T3512_STEPS for n in range(step, longest + 1, step)]
    if value not in allowed:
        raise ValueError(f"T3512 can't be {value} s; the nearest ones are {max(n for n in allowed if n < value)} "
                         f"and {min(n for n in allowed if n > value)}.")
    return value


def reject_unusable_network(value: IPv4Network) -> IPv4Network:
    # is_private also includes special ranges outside the three allowed ones.
    if not any(value.subnet_of(network) for network in PRIVATE_NETWORKS):
        raise ValueError("Subnet must be within 10/8, 172.16/12 or 192.168/16.")
    if value.prefixlen > 30:
        raise ValueError("Subnet must have prefix length <= 30 (/30 or larger).")
    # overlaps covers both subnets inside the reserved network and supernets that contain it.
    for reserved in RESERVED_VM_NETWORKS:
        if value.overlaps(reserved):
            raise ValueError(f"Subnet must not overlap the VM network {reserved}; choose another private range.")
    return value


PrivateNetwork = Annotated[IPv4Network, AfterValidator(reject_unusable_network)]
SpeedLimit = Annotated[int, Field(strict=True, ge=1, le=MAX_SPEED_MBPS)]


def countable_ranges(first: IPv4Address, last: IPv4Address) -> list[tuple[IPv4Address, IPv4Address]]:
    """Cut a range where Open5GS 2.8.0 can't count: on a PC its carry goes to the wrong byte of the address."""
    pieces, start, end = [], int(first), int(last)
    while start <= end:
        # From x.x.x.5 it counts to the next .255; from x.x.5.0 to the next .255.255; ...
        block = next((size for size in (2**8, 2**16, 2**24) if start % size), 2**24)
        stop = min(end, start | (block - 1))
        if stop % 256 == 255 and start % 256 == 0:  # it would take the first .0 as the end
            stop -= 1
        pieces.append((IPv4Address(start), IPv4Address(stop)))
        start = stop + 1
    return pieces


class ContractModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PlmnSpec(ContractModel):
    # 001 to 999: UERANSIM doesn't start with 000.
    mcc: Annotated[str, Field(pattern=r"^([0-9]{2}[1-9]|[0-9][1-9][0-9]|[1-9][0-9]{2})$")]
    mnc: Annotated[str, Field(pattern=r"^[0-9]{2,3}$")]


class VirtualMachineSpec(ContractModel):
    id: Identifier
    name: Annotated[str, Field(min_length=1)]
    vcpu_count: PositiveInteger
    memory_mib: PositiveInteger = Field(description="Planned RAM in MiB (1 MiB = 1,048,576 bytes).")
    disk_mib: PositiveInteger = Field(description="Planned boot disk in MiB (1 MiB = 1,048,576 bytes).")

    @property
    def memory_bytes(self) -> int:
        """Normalized to compare with what the infrastructure reports."""
        return self.memory_mib * 2**20

    @property
    def disk_bytes(self) -> int:
        return self.disk_mib * 2**20


class CoreSpec(ContractModel):
    # The profile is the whole core; the LLM doesn't choose its functions.
    profile: Literal["open5gs-5g-sa"]
    vm_id: Identifier
    # NEA0 = no encryption. NIA0 (no integrity) is only for emergency calls: the UEs refuse it.
    ciphering: Literal["NEA0", "NEA1", "NEA2", "NEA3"] | None = Field(
        default=None, description="Encryption of the messages between the UEs and the core; null = NEA0, none.")
    integrity: Literal["NIA1", "NIA2", "NIA3"] | None = Field(
        default=None, description="Protection of those messages against changes; null = NIA2.")
    network_name: Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9 ._-]*$", max_length=MAX_NETWORK_NAME)] | None = Field(
        default=None, description="Network name the core sends to the UEs, the one a phone shows; null = Open5GS.")
    t3512_seconds: Annotated[int, Field(strict=True, ge=T3512_STEPS[0][0], le=T3512_STEPS[-1][1]),
                             AfterValidator(reject_unsendable_t3512)] | None = Field(
        default=None, description="How often an idle UE tells the core it is still there (timer T3512), in seconds; null = 540.")
    tls: Annotated[bool, Field(strict=True)] = Field(
        default=False, description="The core's programs talk to each other encrypted (TLS), with certificates generated by SND; false = in clear.")
    refused_operators: list[PlmnSpec] = Field(
        default_factory=list, description="Operators of gNBs of this network whose UEs the core turns away when they register.")


class SliceSpec(ContractModel):
    id: Identifier
    name: Annotated[str, Field(min_length=1)]
    sst: Annotated[int, Field(strict=True, ge=1, le=255)]
    sd: Annotated[str, Field(pattern=r"^[0-9A-Fa-f]{6}$")] | None = None
    amf: ProgramName | None = Field(
        default=None, description="Name of the extra AMF that serves this slice; null = the main AMF.")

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
    subnet: PrivateNetwork
    nat: Annotated[bool, Field(strict=True)]
    slice_id: Identifier
    ip_range: IpRangeSpec | None = Field(
        default=None, description="Part of the subnet the UEs get their addresses from; null = the whole subnet.")
    delay_ms: Annotated[int, Field(strict=True, ge=1, le=MAX_DELAY_MS)] | None = Field(
        default=None, description="Simulated delay added to the traffic towards the UEs, so to every round trip; null = none.")
    loss_percent: Annotated[float, Field(ge=0.1, le=MAX_LOSS_PERCENT)] | None = Field(
        default=None, description="Simulated loss of the packets towards the UEs, at most one decimal; null = none.")
    smf: ProgramName | None = Field(
        default=None, description="Name of the extra SMF that manages this DNN's connections; null = the main SMF.")
    upf: ProgramName | None = Field(
        default=None, description="Name of the extra UPF that carries this DNN's traffic; null = the main UPF.")

    @field_validator("loss_percent")
    @classmethod
    def one_decimal(cls, value: float | None) -> float | None:
        if value is not None and round(value, 1) != value:
            raise ValueError("loss_percent has at most one decimal.")
        return value

    @property
    def ue_addresses(self) -> tuple[IPv4Address, IPv4Address]:
        """First and last IP a UE can have: not the network, the gateway (the first one) or the broadcast."""
        return self.subnet.network_address + 2, self.subnet.broadcast_address - 1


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


class NetworkBehindSpec(ContractModel):
    dnn_name: Identifier = Field(description="Connection of the UE that reaches this network.")
    subnet: PrivateNetwork


class UeGroupSpec(ContractModel):
    id: Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9-]*$", max_length=MAX_UE_GROUP_ID)]
    implementation: Literal["ueransim"]
    count: Annotated[int, Field(strict=True, gt=0, le=MAX_UES_PER_GROUP)]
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
    own_key: Annotated[bool, Field(strict=True)] = Field(
        default=False, description="SIMs of the group have a secret key of their own, generated by SND; false = the shared test key.")
    imei: Annotated[str, Field(pattern=r"^[0-9]{15}$")] | None = Field(
        default=None, description="Identity of the device, 15 digits; only in a group of 1 UE. null = UERANSIM's default.")
    hide_imsi: Annotated[bool, Field(strict=True)] = Field(
        default=False, description="UEs encrypt their IMSI when they register, so it can't be read on the radio side; false = sent in clear.")
    networks_behind: list[NetworkBehindSpec] = Field(
        default_factory=list, description="Networks the UE is the router of (devices behind it); only in a group of 1 UE.")


class DnnLinkSpec(ContractModel):
    dnn_a: Identifier
    dnn_b: Identifier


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
    dnn_links: list[DnnLinkSpec] | None = Field(
        default=None, description="Pairs of DNNs whose UEs may talk to each other, in both directions; every other pair is blocked. "
                                  "Empty list = all blocked; null = no rules, all DNNs reach each other.")

    def gnb_of(self, group: UeGroupSpec) -> GnbSpec | None:
        """The group's gNB: the one it names, or the only one. None = doesn't exist or isn't named."""
        if group.gnb_id is None:
            return self.gnbs[0] if len(self.gnbs) == 1 else None
        return next((gnb for gnb in self.gnbs if gnb.id == group.gnb_id), None)

    def programs(self) -> list[str]:
        """AMFs, SMFs and UPFs of the network: "amf" is the main one, "amf:<name>" an extra one. One nobody uses doesn't run."""
        names = [("amf", s.amf) for s in self.slices] + [("smf", d.smf) for d in self.dnns] + [("upf", d.upf) for d in self.dnns]
        return list(dict.fromkeys(f"{kind}:{name}" if name else kind for kind, name in names))

    def is_refused(self, group: UeGroupSpec) -> bool:
        """The core turns the group's UEs away, because of their operator."""
        gnb = self.gnb_of(group)
        return gnb is not None and (gnb.plmn or self.plmn) in self.core.refused_operators

    def dnn_rules(self) -> list[tuple[str, str, bool]]:
        """(DNN, DNN, allowed) of every pair, in the order of the plan; empty without rules."""
        if self.dnn_links is None:
            return []
        allowed = {frozenset((link.dnn_a, link.dnn_b)) for link in self.dnn_links}
        return [(a.name, b.name, frozenset((a.name, b.name)) in allowed) for a, b in combinations(self.dnns, 2)]

    def fixed_blocks(self, dnn: DnnSpec) -> list[tuple[int, IPv4Address, IPv4Address]]:
        """(group index, first IP, last IP) of each group with fixed IPs on this DNN."""
        return [(index, fixed.first_ip, fixed.first_ip + group.count - 1)
                for index, group in enumerate(self.ue_groups) for fixed in group.fixed_ips
                if fixed.dnn_name == dnn.name]

    def automatic_ranges(self, dnn: DnnSpec) -> list[tuple[IPv4Address, IPv4Address]]:
        """Addresses given automatically: the ip_range (or whole subnet) minus the fixed ones, which the SMF doesn't reserve."""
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
        return [piece for first, last in ranges for piece in countable_ranges(first, last)]

    def automatic_room(self, dnn: DnnSpec) -> int:
        """How many UEs can have an automatic IP. With fixed IPs one is always left over: with no automatic
        IP free the SMF refuses the fixed ones too."""
        free = sum(int(last) - int(first) + 1 for first, last in self.automatic_ranges(dnn))
        return max(0, free - 1) if self.fixed_blocks(dnn) else free

    @model_validator(mode="after")
    def validate_identifiers_and_references(self) -> Self:
        # Collect the errors with their field paths, so the Planner can fix them.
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

        operators = [gnb.plmn or self.plmn for gnb in self.gnbs]
        dnn_names, linked = {dnn.name for dnn in self.dnns}, set()
        for index, link in enumerate(self.dnn_links or []):
            location, pair = ("dnn_links", index), frozenset((link.dnn_a, link.dnn_b))
            for name in sorted(pair - dnn_names):
                add_error(location, name, f"DNN '{name}' of dnn_links does not exist.")
            if len(pair) == 1:  # the UPF switches that traffic itself: no rule can allow or block it
                add_error(location, link.dnn_a, f"UEs of DNN '{link.dnn_a}' always reach each other; dnn_links is for two different DNNs.")
            if pair in linked:
                add_error(location, link.dnn_a, f"Duplicate pair of DNNs '{link.dnn_a}' and '{link.dnn_b}'.")
            linked.add(pair)

        for index, plmn in enumerate(self.core.refused_operators):
            location, name = ("core", "refused_operators", index), f"{plmn.mcc}/{plmn.mnc}"
            if plmn not in operators:  # nobody would be refused
                add_error(location, name, f"Refused operator {name} is not the operator of any gNB.")
            if plmn in self.core.refused_operators[:index]:
                add_error(location, name, f"Duplicate refused operator {name}.")
        if all(self.is_refused(group) for group in self.ue_groups):
            add_error(("core", "refused_operators"), len(self.core.refused_operators),
                      "The core would refuse every UE; at least one UE group must be on an operator it accepts.")

        for kind, most in (("amf", MAX_AMFS), ("smf", MAX_SMFS)):
            amount = sum(program.partition(":")[0] == kind for program in self.programs())
            if amount > most:
                add_error(("slices" if kind == "amf" else "dnns",), amount, f"{amount} {kind.upper()}s; at most {most} are supported.")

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
            other = next((s for s in self.slices[:index] if s.sst == slice_spec.sst and s.amf != slice_spec.amf), None)
            if other:  # the UERANSIM gNB picks the AMF by the SST only
                add_error(("slices", index, "amf"), slice_spec.amf,
                          f"Slices '{other.id}' and '{slice_spec.id}' have the same SST, so they must have the same AMF.")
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
            # DNN subnets can't overlap, even on different slices.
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

            # The slice of each connection is its DNN's; a group can use several.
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
            if len({s.amf for s in self.slices if s.id in group_slices}) > 1:
                add_error(
                    ("ue_groups", index, "dnn_names"), group.dnn_names,
                    f"UE group '{group.id}' uses slices of different AMFs; a UE registers with only one.",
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
        connections = sum(group.count * len(group.dnn_names) for group in self.ue_groups)
        if connections > MAX_CONNECTIONS:
            add_error(("ue_groups",), connections,
                      f"{connections} connections (UEs x their DNNs); at most {MAX_CONNECTIONS} are supported.")
        for index, group in enumerate(self.ue_groups):
            names = [fixed.dnn_name for fixed in group.fixed_ips]
            for fixed_index, name in enumerate(names):
                location = ("ue_groups", index, "fixed_ips", fixed_index, "dnn_name")
                if name not in group.dnn_names:
                    add_error(location, name, f"UE group '{group.id}' has fixed IPs on DNN '{name}', which it doesn't use.")
                if name in names[:fixed_index]:
                    add_error(location, name, f"Duplicate fixed IPs on DNN '{name}'.")
        devices: set[str] = set()
        for index, group in enumerate(self.ue_groups):
            if group.imei is None:
                continue
            location = ("ue_groups", index, "imei")
            if group.count > 1:  # nr-ue would give the others the same device number
                add_error(location, group.imei, f"UE group '{group.id}' has an IMEI, so it must have 1 UE.")
            if group.imei[:14] in devices:  # the last digit is only a check digit
                add_error(location, group.imei, f"Duplicate IMEI '{group.imei}'.")
            devices.add(group.imei[:14])
        used = [(dnn.subnet, f"DNN '{dnn.name}'") for dnn in self.dnns]
        for index, group in enumerate(self.ue_groups):
            if group.networks_behind and group.count > 1:  # a network can only be behind one UE
                add_error(("ue_groups", index, "networks_behind"), group.count,
                          f"UE group '{group.id}' has a network behind it, so it must have 1 UE.")
            for name, amount in Counter(network.dnn_name for network in group.networks_behind).items():
                if amount > MAX_NETWORKS_BEHIND:
                    add_error(("ue_groups", index, "networks_behind"), amount,
                              f"UE group '{group.id}': at most {MAX_NETWORKS_BEHIND} networks behind it on DNN '{name}'.")
            for network_index, network in enumerate(group.networks_behind):
                location = ("ue_groups", index, "networks_behind", network_index)
                if network.dnn_name not in group.dnn_names:
                    add_error((*location, "dnn_name"), network.dnn_name,
                              f"UE group '{group.id}' has a network behind it on DNN '{network.dnn_name}', which it doesn't use.")
                for other, owner in used:
                    if network.subnet.overlaps(other):
                        add_error((*location, "subnet"), str(network.subnet),
                                  f"Network {network.subnet} behind UE group '{group.id}' overlaps {other} of {owner}.")
                used.append((network.subnet, f"UE group '{group.id}'"))
        if errors:  # the address checks need valid references
            raise ValidationError.from_exception_data(type(self).__name__, errors)

        for index, dnn in enumerate(self.dnns):
            lowest, highest = dnn.ue_addresses
            usable = f"{lowest} to {highest}"
            if dnn.ip_range and not lowest <= dnn.ip_range.first_ip <= dnn.ip_range.last_ip <= highest:
                add_error(("dnns", index, "ip_range"), f"{dnn.ip_range.first_ip}-{dnn.ip_range.last_ip}",
                          f"The ip_range of DNN '{dnn.name}' must be an ascending range within {usable}.")
                continue
            blocks = self.fixed_blocks(dnn)
            if (blocks or dnn.ip_range) and len(self.automatic_ranges(dnn)) > MAX_RANGES:
                add_error(("dnns", index, "name"), dnn.name,
                          f"DNN '{dnn.name}': the fixed IPs leave the automatic ones in too many pieces for Open5GS; "
                          f"put the fixed blocks next to each other (at most {MAX_RANGES} pieces).")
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
