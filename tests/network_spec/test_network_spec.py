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


@pytest.fixture
def plan_data():
    # Cada teste recebe dados novos, sem alterações de testes anteriores.
    return json.loads(EXAMPLE_PATH.read_text(encoding="utf-8"))


def test_duplicate_ids_are_rejected(plan_data):
    collection = "virtual_machines"
    duplicate = deepcopy(plan_data[collection][0])
    plan_data[collection][1:] = [duplicate]
    with pytest.raises(ValidationError) as error:
        NetworkSpec.model_validate(plan_data)
    if collection == "gnbs":
        assert error.value.errors()[0]["type"] == "too_long"
        return
    assert f"Duplicate id '{duplicate['id']}' in '{collection}'" in str(error.value)


def test_unknown_vm_is_rejected(plan_data):
    collection = "ue_groups"
    plan_data[collection][0]["vm_id"] = "missing-vm"
    with pytest.raises(ValidationError, match="unknown VM 'missing-vm'"):
        NetworkSpec.model_validate(plan_data)


@pytest.fixture
def plan():
    path = Path(__file__).resolve().parents[2] / "shared/examples/network_spec.json"
    return json.loads(path.read_text())


def test_invalid_tac(plan):
    tac = 0xFFFFFE
    plan["tac"] = tac
    with pytest.raises(ValidationError) as error:
        NetworkSpec.model_validate(plan)
    assert error.value.errors()[0]["loc"] == ("tac",)


def test_unknown_and_repeated_dnn_references(plan):
    plan["ue_groups"][0]["dnn_names"] = ["missing", "internet", "internet"]
    with pytest.raises(ValidationError) as error:
        NetworkSpec.model_validate(plan)
    assert {item["loc"] for item in error.value.errors()} == {
        ("ue_groups", 0, "dnn_names", 0), ("ue_groups", 0, "dnn_names", 2),
    }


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


def test_unsupported_dnn_subnets(plan):
    subnet = "8.8.8.0/24"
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


def test_reserved_sd(plan):
    sd = "ffffff"
    plan["slices"][0]["sd"] = sd
    with pytest.raises(ValidationError, match="reserved"):
        NetworkSpec.model_validate(plan)


def test_duplicate_slice_identity(plan):
    first = "abcdef"
    second = "ABCDEF"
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


def test_committed_schema_matches_current_model():
    expected = NetworkSpec.model_json_schema(mode="validation")
    expected["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    assert json.loads(SCHEMA_PATH.read_text(encoding="utf-8")) == expected, (
        "Schema desatualizado. Executa: python -m shared.generate_schemas"
    )


def test_ue_group_needs_a_gnb_that_serves_its_slice(plan):
    plan["slices"].append({"id": "other", "name": "other", "sst": 9})
    plan["gnbs"].append({**plan["gnbs"][0], "id": "gnb-2", "slice_ids": ["other"]})
    group = plan["ue_groups"][0]

    group["gnb_id"] = plan["gnbs"][0]["id"]
    NetworkSpec.model_validate(plan)
    for gnb_id, message in ((None, "must name its gNB"), ("gnb-9", "unknown gNB"), ("gnb-2", "not served by its gNB")):
        group["gnb_id"] = gnb_id
        with pytest.raises(ValidationError, match=message):
            NetworkSpec.model_validate(plan)


def test_more_gnbs_than_open5gs_has_operators_for(plan):
    gnb = plan["gnbs"][0]
    plan["ue_groups"][0]["gnb_id"] = "gnb-1"
    plan["gnbs"] = [{**gnb, "id": f"gnb-{i}", "plmn": {"mcc": "001", "mnc": f"{i:02d}"}} for i in range(1, 12)]
    NetworkSpec.model_validate(plan)
    plan["gnbs"].append({**gnb, "id": "gnb-12"})  # the NRF crashes with 12 operators
    with pytest.raises(ValidationError, match="at most 11 items"):
        NetworkSpec.model_validate(plan)
