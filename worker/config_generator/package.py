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
        gnbs=derived.gnbs,
        operators=operators(derived.gnbs),
        groups=groups,
        ue_count=len(derived.ues),
        multi_slice=len(spec.slices) > 1,
        three_vms=vm_count(spec) == 3,  # no VMs here: the README lists the placeholder addresses
    )


def config_zip(spec) -> bytes:
    files = render(spec)
    del files[EXPECTED]  # only snd-check reads it
    files["/README.md"] = readme(spec)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for path in sorted(files):
            z.writestr(zipfile.ZipInfo(path.lstrip("/"), _DATE), files[path])
    return buf.getvalue()
