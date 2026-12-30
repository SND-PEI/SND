"""Turns a spec into config files: {path on the VM: contents}."""

import json
import re
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
from jinja2 import Environment, FileSystemLoader, StrictUndefined

from worker.config_generator.derive import by_slice, derive, operators
from worker.config_generator.plugins.open5gs.subscribers import subscribers_json

PLUGINS = Path(__file__).parent / "plugins"
OPEN5GS = "open5gs/templates"
UERANSIM = "ueransim/templates"

# Loaded into MongoDB by the deploy, not read by Open5GS itself.
SUBSCRIBERS = "/var/lib/snd/subscribers.json"
# Run by the deploy once the tuns are up; only made when a DNN asks for delay or loss.
DELAY_LOSS = "/var/lib/snd/delay-loss.sh"
# Core's private key to read the hidden IMSIs; only made when a UE group hides them.
HOME_KEY = "/etc/open5gs/hnet/snd.key"
# Run by the deploy once the UEs are up; only made when a UE has a network behind it.
UE_NETWORKS = "/var/lib/snd/ue-networks.sh"
# What snd-check compares the running network against.
EXPECTED = "/var/lib/snd/expected.json"

# UE group ids, gNB ids and DNN names end up in file names, unit names (snd-ue@<id>, snd-gnb@<id>), namespaces and YAML:
# no spaces, slashes or dots, and no leading dash (`dnn: -` is a YAML list, not a name).
NAME = re.compile(r"[a-z0-9][a-z0-9-]*")
# DNN: 63 = longest DNS label (3GPP). Group and gNB ids: go into unit and file names; 32 is plenty.
MAX_DNN_NAME = 63
MAX_GROUP_ID = 32
MAX_GNB_ID = 32

# Open5GS's limit in every NF config (global.max.ue). Lower it if a load test shows the VM can't run that many.
MAX_UES = 1024

# Where the gNB finds the AMF (N2) and the UPF (N3), and the UEs find the gNB. On one VM: Open5GS's and
# UERANSIM's own loopback defaults. On 3 VMs: the core's and the gNB's IPs.
ONE_VM_IPS = {"amf": "127.0.0.5", "upf": "127.0.0.7", "gnb": "127.0.0.1"}

# 5G core programs that must be running (open5gs-<name>d).
CORE_NFS = ["nrf", "scp", "ausf", "udm", "udr", "pcf", "nssf", "bsf", "amf", "smf", "upf"]

CORE_FILES = {
    "/etc/open5gs/amf.yaml": f"{OPEN5GS}/amf.yaml.j2",
    "/etc/open5gs/nrf.yaml": f"{OPEN5GS}/nrf.yaml.j2",
    "/etc/open5gs/nssf.yaml": f"{OPEN5GS}/nssf.yaml.j2",
    "/etc/open5gs/smf.yaml": f"{OPEN5GS}/smf.yaml.j2",
    "/etc/open5gs/upf.yaml": f"{OPEN5GS}/upf.yaml.j2",
    "/etc/nftables.d/snd-nat.nft": f"{OPEN5GS}/nat.nft.j2",
}

def gnb_ips(derived, first: str) -> dict[str, str]:
    """gNB id -> its IP. Every nr-gnb uses the same ports, so on one VM each extra gNB gets its own loopback address."""
    return {g.id: first if i == 0 else f"127.0.1.{i + 1}" for i, g in enumerate(derived.gnbs)}


_env = Environment(
    loader=FileSystemLoader(PLUGINS),
    trim_blocks=True,
    lstrip_blocks=True,
    keep_trailing_newline=True,
    undefined=StrictUndefined,
)


def _new_home_key() -> tuple[str, str]:
    """A new key pair: private (PEM, for the core) and public (hex, for the UEs)."""
    key = X25519PrivateKey.generate()
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    return pem.decode(), key.public_key().public_bytes_raw().hex()


def _ue_groups(derived):
    """One entry per UE group: the first UE's values plus how many UEs."""
    groups = {}
    for ue in derived.ues:
        if ue.group_id in groups:
            groups[ue.group_id]["count"] += 1
        else:
            groups[ue.group_id] = {
                "id": ue.group_id,
                "gnb_id": ue.gnb_id,
                "first_imsi": ue.imsi,
                "count": 1,
                "key": ue.key,
                "opc": ue.opc,
                "imei": ue.imei,
                "imei_sv": ue.imei_sv,
                "hide_imsi": ue.hide_imsi,
                "refused": ue.refused,
                "dnns": ue.dnns,
                "downlink_mbps": ue.downlink_mbps,
                "uplink_mbps": ue.uplink_mbps,
                "slices": list(by_slice(ue.dnns)),
            }
    return list(groups.values())


def _tun_path(tun: str, ext: str) -> str:
    name = "99-open5gs" if tun == "ogstun" else f"99-open5gs-{tun}"
    return f"/etc/systemd/network/{name}.{ext}"


def _expected(spec, derived) -> str:
    ues = [
        {
            "imsi": ue.imsi,
            "group": ue.group_id,
            "downlink_mbps": ue.downlink_mbps,
            "uplink_mbps": ue.uplink_mbps,
            "imei_sv": ue.imei_sv,
            "hide_imsi": ue.hide_imsi,
            "refused": ue.refused,
            "dnns": [
                {
                    "name": d.name,
                    "subnet": d.subnet,
                    "gateway": d.gateway,
                    "nat": d.nat,
                    "sst": d.sst,
                    "sd": d.sd,
                    "ip": ue.fixed_ips.get(d.name),
                    "ranges": d.ranges,
                    "tun": d.tun,
                    "delay_ms": d.delay_ms,
                    "loss_percent": d.loss_percent,
                    "networks_behind": [{"subnet": n.subnet, "address": n.address} for n in d.networks_behind if n.imsi == ue.imsi],
                }
                for d in ue.dnns
            ],
        }
        for ue in derived.ues
    ]
    data = {
        "nfs": CORE_NFS,
        "gnbs": [g.id for g in spec.gnbs],
        # The algorithms every UE must end up with; None = not chosen, so not checked.
        "nas_security": {"integrity": spec.core.integrity or "NIA2", "ciphering": spec.core.ciphering or "NEA0"}
        if spec.core.integrity or spec.core.ciphering else None,
        "t3512_seconds": spec.core.t3512_seconds,
        "ues": ues,
    }
    return json.dumps(data, indent=2) + "\n"


def vm_count(spec) -> int:
    """1 or 3: everything on one VM, or core / gNB / UEs each on their own VM. Anything else is refused."""
    core = spec.core.vm_id
    gnb_vms = {g.vm_id for g in spec.gnbs}
    ue_vms = {g.vm_id for g in spec.ue_groups}
    used = {core, *gnb_vms, *ue_vms}
    unused = {vm.id for vm in spec.virtual_machines} - used
    if unused:
        raise ValueError(f"Nothing runs on VM(s) {', '.join(sorted(unused))}: remove them from the spec")
    if used == {core}:
        return 1
    if len(spec.gnbs) > 1:  # they would need one IP each on the gNB VM
        raise ValueError("Several gNBs only work with everything on one VM")
    if len(ue_vms) == 1 and len(used) == 3:
        return 3
    raise ValueError("Put everything on one VM, or the core, the gNB and all UE groups on three different VMs")


def _check(spec) -> None:
    """Raises ValueError for specs we can't deploy, before any file (or VM) exists."""
    vm_count(spec)
    names = [("UE group id", g.id, MAX_GROUP_ID) for g in spec.ue_groups]
    names += [("gNB id", g.id, MAX_GNB_ID) for g in spec.gnbs]
    names += [("DNN name", d.name, MAX_DNN_NAME) for d in spec.dnns]
    for kind, name, longest in names:
        if not NAME.fullmatch(name):
            raise ValueError(f"{kind} {name!r}: use lowercase letters, digits and dashes, starting with a letter or digit")
        if len(name) > longest:
            raise ValueError(f"{kind} {name!r}: at most {longest} characters")
    # Before derive(): a huge count would build that many subscribers in memory.
    total = sum(g.count for g in spec.ue_groups)
    if total > MAX_UES:
        raise ValueError(f"{total} UEs: at most {MAX_UES} are supported")
    for d in spec.dnns:
        ues = sum(g.count for g in spec.ue_groups if d.name in g.dnn_names and d.name not in {f.dnn_name for f in g.fixed_ips})
        room = spec.automatic_room(d)
        if ues > room:
            raise ValueError(f"DNN {d.name}: {ues} UEs but {d.subnet} has room for {room}")


def render(spec, addresses: dict[str, str] | None = None) -> dict[str, str]:
    """addresses = VM IP per role, {"core": ip, "gnb": ip, "ue": ip}; None = everything on one VM."""
    _check(spec)
    ip = ONE_VM_IPS if addresses is None else \
        {"amf": addresses["core"], "upf": addresses["core"], "gnb": addresses["gnb"]}
    derived = derive(spec)
    gnb_ip = gnb_ips(derived, ip["gnb"])
    hidden = any(ue.hide_imsi for ue in derived.ues)
    private_key, public_key = _new_home_key() if hidden else (None, None)
    context = {
        "operators": operators(derived.gnbs),
        "gnbs": {g.id: g for g in derived.gnbs},
        "slices": spec.slices,
        "core": spec.core,
        "refused": {(o.mcc, o.mnc) for o in spec.core.refused_operators},
        "derived": derived,
        "ip": ip,
        "gnb_ip": gnb_ip,
        "home_key_path": HOME_KEY,
        "home_public_key": public_key,
    }

    def r(template, **extra):
        return _env.get_template(template).render(context, **extra)

    files = {path: r(t) for path, t in CORE_FILES.items()}
    if hidden:
        files[HOME_KEY] = private_key
        files["/etc/open5gs/udm.yaml"] = r(f"{OPEN5GS}/udm.yaml.j2")
    for dnn in derived.dnns:
        files[_tun_path(dnn.tun, "netdev")] = r(f"{OPEN5GS}/tun.netdev.j2", dnn=dnn)
        files[_tun_path(dnn.tun, "network")] = r(f"{OPEN5GS}/tun.network.j2", dnn=dnn)
    if any(d.delay_ms or d.loss_percent for d in derived.dnns):
        files[DELAY_LOSS] = r(f"{OPEN5GS}/delay-loss.sh.j2")
    if any(d.networks_behind for d in derived.dnns):
        files[UE_NETWORKS] = r(f"{UERANSIM}/ue-networks.sh.j2")
    for gnb in derived.gnbs:
        files[f"/etc/ueransim/gnb-{gnb.id}.yaml"] = r(f"{UERANSIM}/gnb.yaml.j2", gnb=gnb)
    for group in _ue_groups(derived):
        files[f"/etc/ueransim/ue-{group['id']}.yaml"] = r(f"{UERANSIM}/ue.yaml.j2", group=group)
        # Read by the snd-ue@<group> service: nr-ue -n $UE_COUNT
        files[f"/etc/ueransim/ue-{group['id']}.env"] = f"UE_COUNT={group['count']}\n"
    files[SUBSCRIBERS] = subscribers_json(derived.ues)
    files[EXPECTED] = _expected(spec, derived)
    return files
