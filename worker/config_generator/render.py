"""Turns a spec into config files: {path on the VM: contents}."""

from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined

from worker.config_generator.derive import derive

PLUGINS = Path(__file__).parent / "plugins"

FILES = {
    "/etc/open5gs/amf.yaml": "open5gs/templates/amf.yaml.j2",
}

_env = Environment(
    loader=FileSystemLoader(PLUGINS),
    trim_blocks=True,
    lstrip_blocks=True,
    keep_trailing_newline=True,
    undefined=StrictUndefined,
)


def render(spec) -> dict[str, str]:
    context = {
        "plmn": spec.plmn,
        "tac": spec.tac,
        "slices": spec.slices,
        "derived": derive(spec),
    }
    return {path: _env.get_template(t).render(context) for path, t in FILES.items()}
