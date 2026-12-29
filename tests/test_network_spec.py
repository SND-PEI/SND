import json
from copy import deepcopy
from pathlib import Path

import pytest
from pydantic import ValidationError

from shared.models.network_spec import NetworkSpec


EXAMPLE_PATH = (
    Path(__file__).resolve().parents[1] / "shared/examples/network_spec.json"
)
COLLECTIONS = ("virtual_machines", "slices", "gnbs", "ue_groups")


@pytest.fixture
def plan_data():
    # Cada teste recebe dados novos, sem alterações de testes anteriores.
    return json.loads(EXAMPLE_PATH.read_text(encoding="utf-8"))


def test_example_and_json_round_trip():
    spec = NetworkSpec.model_validate_json(EXAMPLE_PATH.read_text(encoding="utf-8"))
    assert spec.virtual_machines[0].memory_mib == 4096
    assert sum(group.count for group in spec.ue_groups) == 10
    assert NetworkSpec.model_validate_json(spec.model_dump_json()) == spec


@pytest.mark.parametrize("collection", COLLECTIONS)
def test_duplicate_ids_are_rejected(plan_data, collection):
    duplicate = deepcopy(plan_data[collection][0])
    plan_data[collection][1:] = [duplicate]
    with pytest.raises(ValidationError) as error:
        NetworkSpec.model_validate(plan_data)
    if collection == "gnbs":
        assert error.value.errors()[0]["type"] == "too_long"
        return
    assert f"Duplicate id '{duplicate['id']}' in '{collection}'" in str(error.value)


@pytest.mark.parametrize("collection", ("gnbs", "ue_groups"))
def test_unknown_vm_is_rejected(plan_data, collection):
    plan_data[collection][0]["vm_id"] = "missing-vm"
    with pytest.raises(ValidationError, match="unknown VM 'missing-vm'"):
        NetworkSpec.model_validate(plan_data)


@pytest.mark.parametrize("collection", ("gnbs", "dnns"))
def test_unknown_slice_is_rejected(plan_data, collection):
    if collection == "gnbs":
        plan_data[collection][0]["slice_ids"].append("missing-slice")
    else:
        plan_data[collection][0]["slice_id"] = "missing-slice"
    with pytest.raises(ValidationError, match="unknown slice 'missing-slice'"):
        NetworkSpec.model_validate(plan_data)


@pytest.mark.parametrize("nested", (False, True))
def test_unknown_fields_are_rejected(plan_data, nested):
    target = plan_data["virtual_machines"][0] if nested else plan_data
    target["unexpected"] = "value"
    with pytest.raises(ValidationError) as error:
        NetworkSpec.model_validate(plan_data)
    assert error.value.errors()[0]["type"] == "extra_forbidden"
