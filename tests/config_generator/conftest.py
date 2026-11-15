# Stand-in for NetworkSpec until it has the new fields.

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

SCENARIOS = Path(__file__).parents[2] / "shared" / "examples" / "scenarios"


def _to_obj(value):
    if isinstance(value, dict):
        fields = {k: _to_obj(v) for k, v in value.items()}
        fields.setdefault("sd", None)
        return SimpleNamespace(**fields)
    if isinstance(value, list):
        return [_to_obj(v) for v in value]
    return value


def load_scenario(name: str):
    return _to_obj(json.loads((SCENARIOS / f"{name}.json").read_text()))


@pytest.fixture
def scenario():
    return load_scenario
