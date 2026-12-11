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


def test_same_id_in_different_collections_is_allowed(plan_data):
    plan_data["gnbs"][0]["id"] = plan_data["virtual_machines"][0]["id"]
    NetworkSpec.model_validate(plan_data)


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


@pytest.mark.parametrize("collection", COLLECTIONS)
def test_empty_collections_are_rejected(plan_data, collection):
    plan_data[collection] = []
    with pytest.raises(ValidationError) as error:
        NetworkSpec.model_validate(plan_data)
    assert error.value.errors()[0]["loc"] == (collection,)


@pytest.mark.parametrize("count", (1, 3, 4))
def test_vm_count_boundaries(plan_data, count):
    template = plan_data["virtual_machines"][0]
    plan_data["virtual_machines"] = [
        {**template, "id": f"vm-{index}"} for index in range(count)
    ]
    plan_data["core"]["vm_id"] = "vm-0"
    for collection in ("gnbs", "ue_groups"):
        for item in plan_data[collection]:
            item["vm_id"] = "vm-0"
    if count <= 3:
        NetworkSpec.model_validate(plan_data)
    else:
        with pytest.raises(ValidationError) as error:
            NetworkSpec.model_validate(plan_data)
        assert error.value.errors()[0]["loc"] == ("virtual_machines",)


@pytest.mark.parametrize("field", ("vcpu_count", "memory_mib", "disk_mib"))
@pytest.mark.parametrize("value", (0, -1, "2", 2.0, True))
def test_invalid_vm_resources_are_rejected(plan_data, field, value):
    plan_data["virtual_machines"][0][field] = value
    with pytest.raises(ValidationError) as error:
        NetworkSpec.model_validate(plan_data)
    assert error.value.errors()[0]["loc"] == ("virtual_machines", 0, field)


@pytest.mark.parametrize(
    "path,value",
    [
        (("name",), ""),
        (("revision",), 0),
        (("schema_version",), "1.0"),
        (("virtual_machines", 0, "id"), ""),
        (("core", "profile"), "unsupported"),
        (("slices", 0, "sst"), -1),
        (("slices", 0, "sst"), 256),
        (("slices", 0, "sd"), "ZZZZZZ"),
        (("slices", 0, "sd"), "12345"),
        (("gnbs", 0, "slice_ids"), []),
    ],
)
def test_invalid_fields_are_rejected(plan_data, path, value):
    target = plan_data
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    with pytest.raises(ValidationError) as error:
        NetworkSpec.model_validate(plan_data)
    assert error.value.errors()[0]["loc"] == path


@pytest.mark.parametrize("nested", (False, True))
def test_unknown_fields_are_rejected(plan_data, nested):
    target = plan_data["virtual_machines"][0] if nested else plan_data
    target["unexpected"] = "value"
    with pytest.raises(ValidationError) as error:
        NetworkSpec.model_validate(plan_data)
    assert error.value.errors()[0]["type"] == "extra_forbidden"


def test_required_field_is_rejected_when_missing(plan_data):
    del plan_data["virtual_machines"][0]["memory_mib"]
    with pytest.raises(ValidationError) as error:
        NetworkSpec.model_validate(plan_data)
    assert error.value.errors()[0]["loc"] == ("virtual_machines", 0, "memory_mib")
    assert error.value.errors()[0]["type"] == "missing"


def test_defaults_and_optional_sd(plan_data):
    del plan_data["schema_version"]
    del plan_data["revision"]
    del plan_data["slices"][0]["sd"]
    spec = NetworkSpec.model_validate(plan_data)
    assert spec.schema_version == "3.0"
    assert spec.revision == 1
    assert spec.slices[0].sd is None
