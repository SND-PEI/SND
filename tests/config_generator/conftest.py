import json
from pathlib import Path

import pytest

from shared.models.network_spec import NetworkSpec

SCENARIOS = Path(__file__).parents[2] / "shared" / "examples" / "scenarios"


def load_scenario(name: str) -> NetworkSpec:
    return NetworkSpec.model_validate(json.loads((SCENARIOS / f"{name}.json").read_text()))


@pytest.fixture
def scenario():
    return load_scenario
