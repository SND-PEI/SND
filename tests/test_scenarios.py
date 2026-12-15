from pathlib import Path

import pytest

from shared.models.network_spec import NetworkSpec


SCENARIOS = sorted(
    (Path(__file__).resolve().parents[1] / "shared/examples/scenarios").glob("s*.json")
)


@pytest.mark.parametrize("path", SCENARIOS, ids=lambda path: path.stem)
def test_scenario_is_a_valid_network_spec(path):
    NetworkSpec.model_validate_json(path.read_text(encoding="utf-8"))
