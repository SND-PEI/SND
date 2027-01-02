"""Values the config files need that the spec doesn't carry."""

import secrets
from dataclasses import dataclass
from ipaddress import IPv4Network

# UERANSIM default SIM keys, for the groups without their own.
DEFAULT_KEY = "465B5CE8B199B49FAA5F0A2EE238A6BC"
DEFAULT_OPC = "E8ED289DEBA952E4283B54E88E6183CA"

IMSI_DIGITS = 15


@dataclass(frozen=True)
class NetworkBehind:
    imsi: str  # the UE that routes it
    subnet: str
    address: str  # the UE's own address in it: the first one
    prefix_len: int


@dataclass(frozen=True)
class Dnn:
    name: str
    subnet: str  # e.g. "192.168.100.0/24"
    gateway: str  # first host of the subnet
    prefix_len: int
    tun: str  # ogstun, ogstun2, ...
    nat: bool
    ranges: tuple[str, ...]  # "first-last" of the automatic addresses; empty = the whole subnet
    delay_ms: int | None  # simulated, on the traffic towards the UEs
    loss_percent: float | None
    sst: int  # the slice it belongs to
    sd: str | None
    networks_behind: tuple[NetworkBehind, ...]  # behind its UEs
    amf: str  # the programs that serve it, by Program.id
    smf: str
    upf: str


@dataclass(frozen=True)
class Program:
    """One AMF, SMF or UPF."""
    id: str  # "amf" = the main one, "amf:<name>" = an extra one
    kind: str
    number: int  # 1, 2, ... among the ones of its kind
    ip: str
    dnns: tuple[Dnn, ...]
    slices: tuple  # SliceSpec of the ones it serves

    @property
    def key(self) -> str:
        """For file and host names."""
        return self.id.replace(":", "-")

    @property
    def unit(self) -> str:
        return f"snd-{self.id.replace(':', '@')}" if ":" in self.id else f"open5gs-{self.id}d"


@dataclass(frozen=True)
class Gnb:
    id: str
    nci: int  # cell id, unique per gNB
    slices: tuple  # SliceSpec of each slice it announces
    tac: int
    plmn: object  # PlmnSpec: its operator, also of the UEs that connect to it


@dataclass(frozen=True)
class Ue:
    imsi: str
    key: str
    opc: str
    group_id: str
    gnb_id: str
    dnns: tuple[Dnn, ...]  # one connection each, on the DNN's slice
    downlink_mbps: int | None  # speed limit of each connection; None = no limit
    uplink_mbps: int | None
    fixed_ips: dict[str, str]  # DNN name -> IP; the other DNNs give an automatic one
    imei: str | None  # None = UERANSIM's default
    hide_imsi: bool
    refused: bool  # the core turns it away because of its operator

    @property
    def imei_sv(self) -> str | None:
        """What the core asks for and stores: the IMEI without its check digit, plus the software version (00)."""
        return self.imei and self.imei[:14] + "00"


@dataclass(frozen=True)
class Derived:
    dnns: tuple[Dnn, ...]
    gnbs: tuple[Gnb, ...]
    ues: tuple[Ue, ...]
    programs: tuple[Program, ...]

    def of_kind(self, kind: str) -> list[Program]:
        return [p for p in self.programs if p.kind == kind]


def program_ip(id: str, number: int) -> str:
    """The main ones keep Open5GS's own loopback addresses; the extra ones get 127.0.2.x, 127.0.3.x and 127.0.4.x."""
    main, extra = {"amf": ("127.0.0.5", 2), "smf": ("127.0.0.4", 3), "upf": ("127.0.0.7", 4)}[id.partition(":")[0]]
    return f"127.0.{extra}.{number}" if ":" in id else main


def by_slice(dnns) -> dict[tuple, list[Dnn]]:
    """(sst, sd) -> its DNNs, in the order they first appear."""
    slices = {}
    for d in dnns:
        slices.setdefault((d.sst, d.sd), []).append(d)
    return slices


def tun_name(index: int) -> str:
    """ogstun for the first DNN, then ogstun2, ogstun3, ..."""
    return "ogstun" if index == 0 else f"ogstun{index + 1}"


def imsi(mcc: str, mnc: str, number: int) -> str:
    """15 digits: the MSIN fills what MCC + MNC leave (10 or 9 digits)."""
    msin_digits = IMSI_DIGITS - len(mcc) - len(mnc)
    return f"{mcc}{mnc}{number:0{msin_digits}d}"


def operators(gnbs) -> list[dict]:
    """Each operator once, with the TACs of its gNBs: [{mcc, mnc, tacs}]. What the AMF and NRF serve."""
    tacs = {}
    for g in gnbs:
        served = tacs.setdefault((g.plmn.mcc, g.plmn.mnc), [])
        if g.tac not in served:
            served.append(g.tac)
    return [{"mcc": mcc, "mnc": mnc, "tacs": t} for (mcc, mnc), t in tacs.items()]


def program_id(kind: str, name: str | None) -> str:
    return f"{kind}:{name}" if name else kind


def derive(spec) -> Derived:
    slices = {s.id: s for s in spec.slices}
    behind = {d.name: [] for d in spec.dnns}
    number = 1
    for group in spec.ue_groups:
        plmn = spec.gnb_of(group).plmn or spec.plmn
        for n in group.networks_behind:
            behind[n.dnn_name].append(NetworkBehind(imsi=imsi(plmn.mcc, plmn.mnc, number), subnet=str(n.subnet),
                                                    address=str(n.subnet.network_address + 1), prefix_len=n.subnet.prefixlen))
        number += group.count
    dnns = []
    for i, d in enumerate(spec.dnns):
        net = IPv4Network(d.subnet)
        dnns.append(
            Dnn(
                name=d.name,
                subnet=str(net),
                gateway=str(next(net.hosts())),
                prefix_len=net.prefixlen,
                tun=tun_name(i),
                nat=d.nat,
                ranges=tuple(f"{first}-{last}" for first, last in spec.automatic_ranges(d))
                if d.ip_range or spec.fixed_blocks(d) else (),
                delay_ms=d.delay_ms,
                loss_percent=d.loss_percent,
                sst=slices[d.slice_id].sst,
                sd=slices[d.slice_id].sd,
                networks_behind=tuple(behind[d.name]),
                amf=program_id("amf", slices[d.slice_id].amf),
                smf=program_id("smf", d.smf),
                upf=program_id("upf", d.upf),
            )
        )

    # idLength 32: the last 4 bits of the NCI are the cell, the rest the gNB (1, 2, 3, ...).
    gnbs = tuple(Gnb(id=g.id, nci=i << 4, slices=tuple(slices[s] for s in g.slice_ids),
                     tac=g.tac or spec.tac, plmn=g.plmn or spec.plmn)
                 for i, g in enumerate(spec.gnbs, 1))
    gnb_by_id = {g.id: g for g in gnbs}
    dnn_by_name = {d.name: d for d in dnns}

    ues = []
    number = 1
    for group in spec.ue_groups:
        gnb = gnb_by_id[spec.gnb_of(group).id]
        # One key per group: `nr-ue -n` gives the same one to all its UEs. New on every derive().
        key, opc = (secrets.token_hex(16).upper(), secrets.token_hex(16).upper()) if group.own_key else (DEFAULT_KEY, DEFAULT_OPC)
        for i in range(group.count):
            ues.append(
                Ue(
                    imsi=imsi(gnb.plmn.mcc, gnb.plmn.mnc, number),
                    key=key,
                    opc=opc,
                    group_id=group.id,
                    gnb_id=gnb.id,
                    dnns=tuple(dnn_by_name[n] for n in group.dnn_names),
                    downlink_mbps=group.downlink_mbps,
                    uplink_mbps=group.uplink_mbps,
                    fixed_ips={f.dnn_name: str(f.first_ip + i) for f in group.fixed_ips},
                    imei=group.imei,
                    hide_imsi=group.hide_imsi,
                    refused=spec.is_refused(group),
                )
            )
            number += 1

    programs, numbers = [], {"amf": 0, "smf": 0, "upf": 0}
    for id in spec.programs():
        kind = id.partition(":")[0]
        numbers[kind] += 1
        programs.append(Program(
            id=id, kind=kind, number=numbers[kind], ip=program_ip(id, numbers[kind]),
            dnns=tuple(d for d in dnns if getattr(d, kind) == id),
            slices=tuple(s for s in spec.slices if program_id("amf", s.amf) == id)))
    return Derived(dnns=tuple(dnns), gnbs=gnbs, ues=tuple(ues), programs=tuple(programs))
