"""Turns a spec into config files: {path on the VM: contents}."""

import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
from cryptography.x509.oid import NameOID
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
# For TLS between the core's programs; only made when the plan asks for it.
TLS_PATHS = {name: f"/etc/open5gs/tls/snd-{file}" for name, file in (("ca", "ca.crt"), ("cert", "core.crt"), ("key", "core.key"))}
# Names of the core's programs, added to the VM's /etc/hosts by the deploy: with TLS, Open5GS doesn't accept IPs.
TLS_HOSTS = "/var/lib/snd/hosts"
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

# Where the UEs find the gNB, with everything on one VM: UERANSIM's own loopback default.
ONE_VM_GNB_IP = "127.0.0.1"

# The core's programs that there is only one of, in the order they start, and where they listen for the others
# (port 7777). The AMFs, SMFs and UPFs come from the plan.
SINGLE_NFS = {"nrf": "127.0.0.10", "scp": "127.0.0.200", "ausf": "127.0.0.11", "udm": "127.0.0.12", "udr": "127.0.0.20",
              "pcf": "127.0.0.13", "nssf": "127.0.0.14", "bsf": "127.0.0.15"}

CORE_FILES = {
    # All of them, also the ones that rarely change: a new deploy leaves nothing from the one before.
    **{f"/etc/open5gs/{nf}.yaml": f"{OPEN5GS}/{nf}.yaml.j2" for nf in SINGLE_NFS},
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


def _sbi_ips(derived) -> dict[str, str]:
    """Program -> its IP. Not the UPFs: they only talk to the SMFs, over another protocol."""
    return SINGLE_NFS | {p.key: p.ip for p in derived.programs if p.kind != "upf"}


def _sbi_addresses(spec, derived) -> dict[str, str]:
    """Program -> where the others find it: its IP, or its name when they use TLS."""
    ips = _sbi_ips(derived)
    return {nf: f"{nf}.snd.internal" for nf in ips} if spec.core.tls else ips


def _new_certificate(names: list[str]) -> tuple[str, str, str]:
    """A new CA and one certificate for the whole core, valid for these names: (CA, certificate, key) in PEM.
    The package's ones are the same in every Open5GS, private keys included. The CA's own key is thrown away."""
    def make(name, subject_key, issuer, issuer_key, *extensions):
        now = datetime.now(timezone.utc)
        cert = (x509.CertificateBuilder().subject_name(name).issuer_name(issuer).public_key(subject_key.public_key())
                .serial_number(x509.random_serial_number())
                .not_valid_before(now - timedelta(days=1))  # the VM's clock can be a bit behind
                .not_valid_after(now + timedelta(days=3650)))
        for extension, critical in extensions:
            cert = cert.add_extension(extension, critical)
        return cert.sign(issuer_key, hashes.SHA256()).public_bytes(serialization.Encoding.PEM).decode()

    ca_key, key = (ec.generate_private_key(ec.SECP256R1()) for _ in range(2))
    ca_name, name = (x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, text)]) for text in ("SND CA", "SND core"))
    alt_names = x509.SubjectAlternativeName([x509.DNSName(n) for n in names])
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    return (make(ca_name, ca_key, ca_name, ca_key, (x509.BasicConstraints(ca=True, path_length=0), True)),
            make(name, key, ca_name, ca_key, (alt_names, False)), pem.decode())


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
                    "programs": [d.amf, d.smf, d.upf],
                    "networks_behind": [{"subnet": n.subnet, "address": n.address} for n in d.networks_behind if n.imsi == ue.imsi],
                }
                for d in ue.dnns
            ],
        }
        for ue in derived.ues
    ]
    data = {
        # In the order they start: the UPFs before the SMFs, and the AMFs last
        "nfs": [*SINGLE_NFS, *(p.id for kind in ("upf", "smf", "amf") for p in derived.of_kind(kind))],
        "gnbs": [g.id for g in spec.gnbs],
        # The algorithms every UE must end up with; None = not chosen, so not checked.
        "nas_security": {"integrity": spec.core.integrity or "NIA2", "ciphering": spec.core.ciphering or "NEA0"}
        if spec.core.integrity or spec.core.ciphering else None,
        # Name of each program that must only answer over TLS, and the CA to check it with; None = no TLS
        "tls": {"ca": TLS_PATHS["ca"], "names": _sbi_addresses(spec, derived)} if spec.core.tls else None,
        "t3512_seconds": spec.core.t3512_seconds,
        # Pairs of DNNs to test, when the plan has rules between them
        "dnn_rules": [{"dnns": [a, b], "allowed": allowed} for a, b, allowed in spec.dnn_rules()],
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
    for kind in ("amf", "upf"):  # the same on the core VM: the gNB reaches each one by its IP
        if sum(p.partition(":")[0] == kind for p in spec.programs()) > 1:
            raise ValueError(f"Several {kind.upper()}s only work with everything on one VM")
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
    derived = derive(spec)
    gnb_ip = gnb_ips(derived, addresses["gnb"] if addresses else ONE_VM_GNB_IP)
    hidden = any(ue.hide_imsi for ue in derived.ues)
    private_key, public_key = _new_home_key() if hidden else (None, None)
    sbi = _sbi_addresses(spec, derived)
    context = {
        "operators": operators(derived.gnbs),
        "gnbs": {g.id: g for g in derived.gnbs},
        "slices": spec.slices,
        "core": spec.core,
        "refused": {(o.mcc, o.mnc) for o in spec.core.refused_operators},
        "derived": derived,
        "by_slice": by_slice,
        "dnn_rules": spec.dnn_rules(),
        "tun_of": {d.name: d.tun for d in derived.dnns},
        # Where the gNB finds the AMFs (N2) and the UPFs (N3)
        "ran_ip": {p.id: addresses["core"] if addresses else p.ip for p in derived.programs},
        "gnb_ip": gnb_ip,
        "sbi": sbi,
        "scheme": "https" if spec.core.tls else "http",
        "tls_paths": TLS_PATHS,
        "home_key_path": HOME_KEY,
        "home_public_key": public_key,
    }

    def r(template, **extra):
        return _env.get_template(template).render(context, **extra)

    files = {path: r(t) for path, t in CORE_FILES.items()}
    for p in derived.programs:
        files[f"/etc/open5gs/{p.key}.yaml"] = r(f"{OPEN5GS}/{p.kind}.yaml.j2", nf=p)
    if hidden:
        files[HOME_KEY] = private_key
    if spec.core.tls:
        files |= dict(zip(TLS_PATHS.values(), _new_certificate(list(sbi.values()))))
        files[TLS_HOSTS] = "".join(f"{_sbi_ips(derived)[nf]} {name}\n" for nf, name in sbi.items())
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
