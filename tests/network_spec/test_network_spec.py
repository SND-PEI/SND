"""Which specs are accepted; the errors go back to the Planner."""
import json
from copy import deepcopy
from pathlib import Path

import pytest
from pydantic import ValidationError

from shared.generate_schemas import SCHEMA_PATH
from shared.models.network_spec import NetworkSpec


EXAMPLE_PATH = (
    Path(__file__).resolve().parents[2] / "shared/examples/network_spec.json"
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


@pytest.fixture
def plan():
    path = Path(__file__).resolve().parents[2] / "shared/examples/network_spec.json"
    return json.loads(path.read_text())


@pytest.mark.parametrize("mnc", ["01", "001"])
def test_plmn_preserves_leading_zeroes(plan, mnc):
    plan["plmn"] = {"mcc": "001", "mnc": mnc}
    spec = NetworkSpec.model_validate(plan)
    assert spec.plmn.mcc == "001"
    assert spec.plmn.mnc == mnc
    assert NetworkSpec.model_validate_json(spec.model_dump_json()).plmn == spec.plmn


@pytest.mark.parametrize("field,value", [
    ("mcc", 1), ("mcc", "01"), ("mcc", "abc"), ("mnc", "1"), ("mnc", "0001"),
])
def test_invalid_plmn(plan, field, value):
    plan["plmn"][field] = value
    with pytest.raises(ValidationError) as error:
        NetworkSpec.model_validate(plan)
    assert error.value.errors()[0]["loc"] == ("plmn", field)


@pytest.mark.parametrize("tac", [0, 0xFFFFFE, 0x1000000])
def test_invalid_tac(plan, tac):
    plan["tac"] = tac
    with pytest.raises(ValidationError) as error:
        NetworkSpec.model_validate(plan)
    assert error.value.errors()[0]["loc"] == ("tac",)


@pytest.mark.parametrize("subnet", ["10.45.0.0/16", "10.45.1.0/24", "10.0.0.0/9"])
def test_overlapping_subnets_rejected_across_slices(plan, subnet):
    plan["slices"].append({"id": "other", "name": "Other", "sst": 2})
    plan["dnns"].append({
        "name": "other", "subnet": subnet, "nat": False, "slice_id": "other",
    })
    with pytest.raises(ValidationError, match="overlaps") as error:
        NetworkSpec.model_validate(plan)
    assert error.value.errors()[0]["loc"] == ("dnns", 1, "subnet")


@pytest.mark.parametrize("subnet", ["not-a-network", "10.45.0.1/24", "10.0.0.0/33"])
def test_invalid_subnet(plan, subnet):
    plan["dnns"][0]["subnet"] = subnet
    with pytest.raises(ValidationError):
        NetworkSpec.model_validate(plan)


def test_unknown_and_repeated_dnn_references(plan):
    plan["ue_groups"][0]["dnn_names"] = ["missing", "internet", "internet"]
    with pytest.raises(ValidationError) as error:
        NetworkSpec.model_validate(plan)
    assert {item["loc"] for item in error.value.errors()} == {
        ("ue_groups", 0, "dnn_names", 0), ("ue_groups", 0, "dnn_names", 2),
    }


def test_duplicate_dnn_name(plan):
    plan["dnns"].append({**plan["dnns"][0], "subnet": "10.46.0.0/16"})
    with pytest.raises(ValidationError, match="Duplicate DNN name"):
        NetworkSpec.model_validate(plan)


def test_all_consistency_errors_collected_and_serializable(plan):
    plan["core"]["vm_id"] = "missing-core"
    plan["gnbs"][0]["slice_ids"] = ["missing-slice"]
    plan["dnns"][0]["slice_id"] = "missing-slice"
    plan["dnns"].append(dict(plan["dnns"][0]))
    plan["ue_groups"][0]["dnn_names"] = ["missing-dnn"]
    with pytest.raises(ValidationError) as error:
        NetworkSpec.model_validate(plan)
    issues = json.loads(error.value.json())
    assert len(issues) == 7
    assert {tuple(issue["loc"]) for issue in issues} == {
        ("core", "vm_id"), ("gnbs", 0, "slice_ids", 0),
        ("dnns", 0, "slice_id"), ("dnns", 1, "name"),
        ("dnns", 1, "slice_id"), ("dnns", 1, "subnet"),
        ("ue_groups", 0, "dnn_names", 0),
    }


@pytest.mark.parametrize("subnet", [
    "fd00::/64", "127.0.0.0/24", "8.8.8.0/24", "0.0.0.0/0", "172.16.0.0/11", "10.0.0.0/31",
])
def test_unsupported_dnn_subnets(plan, subnet):
    plan["dnns"][0]["subnet"] = subnet
    with pytest.raises(ValidationError) as error:
        NetworkSpec.model_validate(plan)
    assert error.value.errors()[0]["loc"] == ("dnns", 0, "subnet")


@pytest.mark.parametrize("subnet", [
    "172.16.0.0/12", "10.254.255.252/30", "192.168.121.0/24", "192.168.123.0/24",
])
def test_private_subnet_boundaries(plan, subnet):
    for group in plan["ue_groups"]:
        group["count"] = 1
    plan["dnns"][0]["subnet"] = subnet
    NetworkSpec.model_validate(plan)


@pytest.mark.parametrize("subnet", [
    "10.255.32.0/24", "192.168.122.0/24",
    # supernets que contêm a rede reservada
    "10.0.0.0/8", "192.168.0.0/16",
])
def test_dnn_subnet_rejects_vm_networks(plan, subnet):
    for group in plan["ue_groups"]:
        group["count"] = 1
    plan["dnns"][0]["subnet"] = subnet
    with pytest.raises(ValidationError) as error:
        NetworkSpec.model_validate(plan)
    assert error.value.errors()[0]["loc"] == ("dnns", 0, "subnet")
    assert "VM network" in error.value.errors()[0]["msg"]


@pytest.mark.parametrize("name", ["My Internet", "internet_1", "", "café", "internet\n"])
def test_invalid_dnn_names(plan, name):
    plan["dnns"][0]["name"] = name
    with pytest.raises(ValidationError) as error:
        NetworkSpec.model_validate(plan)
    assert error.value.errors()[0]["loc"] == ("dnns", 0, "name")


@pytest.mark.parametrize("sst", [0, 256])
def test_invalid_sst(plan, sst):
    plan["slices"][0]["sst"] = sst
    with pytest.raises(ValidationError):
        NetworkSpec.model_validate(plan)


@pytest.mark.parametrize("sd", ["FFFFFF", "ffffff"])
def test_reserved_sd(plan, sd):
    plan["slices"][0]["sd"] = sd
    with pytest.raises(ValidationError, match="reserved"):
        NetworkSpec.model_validate(plan)


@pytest.mark.parametrize("first,second", [(None, None), ("abcdef", "ABCDEF"), ("000001", "000001")])
def test_duplicate_slice_identity(plan, first, second):
    plan["slices"][0]["sd"] = first
    plan["slices"].append({**plan["slices"][0], "id": "other", "sd": second})
    with pytest.raises(ValidationError, match="Duplicate SST") as error:
        NetworkSpec.model_validate(plan)
    assert error.value.errors()[0]["loc"] == ("slices", 1, "sd")


def test_cross_slice_and_unserved_errors_accumulate(plan):
    plan["slices"].append({"id": "other", "name": "Other", "sst": 2})
    plan["dnns"].append({**plan["dnns"][0], "name": "ims", "subnet": "10.46.0.0/16", "slice_id": "other"})
    plan["ue_groups"][0]["dnn_names"].append("ims")
    with pytest.raises(ValidationError) as error:
        NetworkSpec.model_validate(plan)
    assert len(error.value.errors()) == 2
    assert "same slice" in str(error.value)
    assert "not served" in str(error.value)
    plan["gnbs"][0]["slice_ids"].append("other")
    with pytest.raises(ValidationError, match="same slice") as error:
        NetworkSpec.model_validate(plan)
    assert len(error.value.errors()) == 1


def test_second_gnb_is_rejected_in_mvp(plan):
    original = plan["gnbs"][0]
    plan["gnbs"].append({**original, "id": "second-gnb"})
    plan["slices"].append({"id": "other", "name": "Other", "sst": 2})
    original["slice_ids"] = ["other"]
    with pytest.raises(ValidationError, match="at most 1"):
        NetworkSpec.model_validate(plan)
    plan["gnbs"].pop()
    with pytest.raises(ValidationError, match="not served"):
        NetworkSpec.model_validate(plan)


SCENARIOS = sorted(
    (Path(__file__).resolve().parents[2] / "shared/examples/scenarios").glob("s*.json")
)


@pytest.mark.parametrize("path", SCENARIOS, ids=lambda path: path.stem)
def test_scenario_is_a_valid_network_spec(path):
    NetworkSpec.model_validate_json(path.read_text(encoding="utf-8"))


def test_committed_schema_matches_current_model():
    expected = NetworkSpec.model_json_schema(mode="validation")
    expected["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    assert json.loads(SCHEMA_PATH.read_text(encoding="utf-8")) == expected, (
        "Schema desatualizado. Executa: python -m shared.generate_schemas"
    )
