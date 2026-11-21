"""Values the config files need that the spec doesn't carry."""

from dataclasses import dataclass
from ipaddress import IPv4Network

# UERANSIM default SIM keys, same for every UE.
DEFAULT_KEY = "465B5CE8B199B49FAA5F0A2EE238A6BC"
DEFAULT_OPC = "E8ED289DEBA952E4283B54E88E6183CA"

IMSI_DIGITS = 15


@dataclass(frozen=True)
class Dnn:
    name: str
    subnet: str  # e.g. "192.168.100.0/24"
    gateway: str  # first host of the subnet
    prefix_len: int
    tun: str  # ogstun, ogstun2, ...
    nat: bool


@dataclass(frozen=True)
class Ue:
    imsi: str
    key: str
    opc: str
    group_id: str
    sst: int
    sd: str | None
    dnns: tuple[str, ...]


@dataclass(frozen=True)
class Derived:
    dnns: tuple[Dnn, ...]
    ues: tuple[Ue, ...]


def tun_name(index: int) -> str:
    """ogstun for the first DNN, then ogstun2, ogstun3, ..."""
    return "ogstun" if index == 0 else f"ogstun{index + 1}"


def imsi(mcc: str, mnc: str, number: int) -> str:
    """15 digits: the MSIN fills what MCC + MNC leave (10 or 9 digits)."""
    msin_digits = IMSI_DIGITS - len(mcc) - len(mnc)
    return f"{mcc}{mnc}{number:0{msin_digits}d}"


def derive(spec) -> Derived:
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
            )
        )

    slices = {s.id: s for s in spec.slices}
    dnn_slice = {d.name: d.slice_id for d in spec.dnns}

    ues = []
    number = 1
    for group in spec.ue_groups:
        # The validator makes all DNNs of a group share one slice.
        sl = slices[dnn_slice[group.dnn_names[0]]]
        for _ in range(group.count):
            ues.append(
                Ue(
                    imsi=imsi(spec.plmn.mcc, spec.plmn.mnc, number),
                    key=DEFAULT_KEY,
                    opc=DEFAULT_OPC,
                    group_id=group.id,
                    sst=sl.sst,
                    sd=sl.sd,
                    dnns=tuple(group.dnn_names),
                )
            )
            number += 1

    return Derived(dnns=tuple(dnns), ues=tuple(ues))
