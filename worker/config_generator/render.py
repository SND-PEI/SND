"""Turns a spec into config files: {path on the VM: contents}."""

import json
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined

from worker.config_generator.derive import derive
from worker.config_generator.plugins.open5gs.subscribers import subscribers_json

PLUGINS = Path(__file__).parent / "plugins"
OPEN5GS = "open5gs/templates"
UERANSIM = "ueransim/templates"

# Loaded into MongoDB by the deploy, not read by Open5GS itself.
SUBSCRIBERS = "/var/lib/snd/subscribers.json"
# What snd-check compares the running network against.
EXPECTED = "/var/lib/snd/expected.json"

# 5G core programs that must be running (open5gs-<name>d).
CORE_NFS = ["nrf", "scp", "ausf", "udm", "udr", "pcf", "nssf", "bsf", "amf", "smf", "upf"]

CORE_FILES = {
    "/etc/open5gs/amf.yaml": f"{OPEN5GS}/amf.yaml.j2",
    "/etc/open5gs/nrf.yaml": f"{OPEN5GS}/nrf.yaml.j2",
    "/etc/open5gs/nssf.yaml": f"{OPEN5GS}/nssf.yaml.j2",
    "/etc/open5gs/smf.yaml": f"{OPEN5GS}/smf.yaml.j2",
    "/etc/open5gs/upf.yaml": f"{OPEN5GS}/upf.yaml.j2",
    "/etc/ueransim/gnb.yaml": f"{UERANSIM}/gnb.yaml.j2",
    "/etc/nftables.d/snd-nat.nft": f"{OPEN5GS}/nat.nft.j2",
}

_env = Environment(
    loader=FileSystemLoader(PLUGINS),
    trim_blocks=True,
    lstrip_blocks=True,
    keep_trailing_newline=True,
    undefined=StrictUndefined,
)


def _ue_groups(derived):
    """One entry per UE group: the first UE's values plus how many UEs."""
    groups = {}
    for ue in derived.ues:
        if ue.group_id in groups:
            groups[ue.group_id]["count"] += 1
        else:
            groups[ue.group_id] = {
                "id": ue.group_id,
                "first_imsi": ue.imsi,
                "count": 1,
                "key": ue.key,
                "opc": ue.opc,
                "sst": ue.sst,
                "sd": ue.sd,
                "dnns": ue.dnns,
            }
    return list(groups.values())


def _tun_path(tun: str, ext: str) -> str:
    name = "99-open5gs" if tun == "ogstun" else f"99-open5gs-{tun}"
    return f"/etc/systemd/network/{name}.{ext}"


def _expected(spec, derived) -> str:
    dnns = {d.name: d for d in derived.dnns}
    ues = [
        {
            "imsi": ue.imsi,
            "group": ue.group_id,
            "sst": ue.sst,
            "sd": ue.sd,
            "dnns": [
                {
                    "name": n,
                    "subnet": dnns[n].subnet,
                    "gateway": dnns[n].gateway,
                    "nat": dnns[n].nat,
                }
                for n in ue.dnns
            ],
        }
        for ue in derived.ues
    ]
    data = {"nfs": CORE_NFS, "gnbs": [g.id for g in spec.gnbs], "ues": ues}
    return json.dumps(data, indent=2) + "\n"


def render(spec) -> dict[str, str]:
    # MVP: one gNB.
    if len(spec.gnbs) > 1:
        raise ValueError("Only one gNB is supported for now")

    derived = derive(spec)
    slices = {s.id: s for s in spec.slices}
    context = {
        "plmn": spec.plmn,
        "tac": spec.tac,
        "slices": spec.slices,
        "gnb_slices": [slices[i] for i in spec.gnbs[0].slice_ids],
        "derived": derived,
    }

    def r(template, **extra):
        return _env.get_template(template).render(context, **extra)

    files = {path: r(t) for path, t in CORE_FILES.items()}
    for dnn in derived.dnns:
        files[_tun_path(dnn.tun, "netdev")] = r(f"{OPEN5GS}/tun.netdev.j2", dnn=dnn)
        files[_tun_path(dnn.tun, "network")] = r(f"{OPEN5GS}/tun.network.j2", dnn=dnn)
    for group in _ue_groups(derived):
        files[f"/etc/ueransim/ue-{group['id']}.yaml"] = r(f"{UERANSIM}/ue.yaml.j2", group=group)
        # Read by the snd-ue@<group> service: nr-ue -n $UE_COUNT
        files[f"/etc/ueransim/ue-{group['id']}.env"] = f"UE_COUNT={group['count']}\n"
    files[SUBSCRIBERS] = subscribers_json(derived.ues)
    files[EXPECTED] = _expected(spec, derived)
    return files
