"""Configs-only download: render() output as a zip laid out like the VM, plus a README."""

import io
import zipfile
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined

from worker.config_generator.derive import derive, operators
from worker.config_generator.render import EXPECTED, _ue_groups, render, vm_count

_env = Environment(
    loader=FileSystemLoader(Path(__file__).parent / "templates"),
    trim_blocks=True,
    lstrip_blocks=True,
    keep_trailing_newline=True,
    undefined=StrictUndefined,
)

# Fixed timestamp: the same spec always gives the same zip bytes.
_DATE = (1980, 1, 1, 0, 0, 0)


def readme(spec) -> str:
    derived = derive(spec)
    groups = []
    for g in _ue_groups(derived):
        groups.append({
            **g,
            "unit": f"snd-ue@{g['id']}",
            # UERANSIM names one namespace per PDU session of each UE.
            "namespaces": [
                f"ueransim-{g['first_imsi']}-{dnn.name}-psi{i}" for i, dnn in enumerate(g["dnns"], 1)
            ],
            "fixed_ips": {f.dnn_name: str(f.first_ip) for ug in spec.ue_groups if ug.id == g["id"] for f in ug.fixed_ips},
            "limits": [f"{name} {mbps} Mbit/s" for name, mbps in (("downlink", g["downlink_mbps"]), ("uplink", g["uplink_mbps"])) if mbps],
            # As the AMF log prints them; SD 0xffffff = none.
            "slices_log": [f"SST:{sst} SD:0x{int(sd, 16):x}" if sd else f"SST:{sst} SD:0xffffff" for sst, sd in g["slices"]],
        })
    return _env.get_template("readme.md.j2").render(
        spec=spec,
        core=spec.core,
        dnns=derived.dnns,
        dnn_rules=spec.dnn_rules(),
        used_dnns={d.name for ue in derived.ues if not ue.refused for d in ue.dnns},
        gnbs=derived.gnbs,
        # In the order they start
        programs=[p for kind in ("upf", "smf", "amf") for p in derived.of_kind(kind)],
        amfs=derived.of_kind("amf"),
        upfs=derived.of_kind("upf"),
        stopped=[f"open5gs-{kind}d" for kind in ("amf", "smf", "upf") if kind not in spec.programs()],
        operators=operators(derived.gnbs),
        groups=groups,
        refused_imsis={ue.imsi for ue in derived.ues if ue.refused},
        ue_count=len(derived.ues),
        multi_slice=len(spec.slices) > 1,
        three_vms=vm_count(spec) == 3,  # no VMs here: the README lists the placeholder addresses
    )


def config_zip(spec) -> bytes:
    files = render(spec)
    del files[EXPECTED]  # only snd-check reads it
    files["/README.md"] = readme(spec)
    return make_zip(files)


def make_zip(files: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for path in sorted(files):
            info = zipfile.ZipInfo(path.lstrip("/"), _DATE)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16  # as a deploy copies them; the default (0600) hides them from Open5GS
            z.writestr(info, files[path])
    return buf.getvalue()
