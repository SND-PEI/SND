import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from shared.models.network_spec import NetworkSpec


@pytest.fixture
def plan():
    path = Path(__file__).resolve().parents[1] / "shared/examples/network_spec.json"
    return json.loads(path.read_text())


@pytest.mark.parametrize("mnc", ["01", "001"])
def test_plmn_preserves_leading_zeroes(plan, mnc):
    plan["plmn"] = {"mcc": "001", "mnc": mnc}
    spec = NetworkSpec.model_validate(plan)
    assert spec.plmn.mcc == "001"
    assert spec.plmn.mnc == mnc
    assert NetworkSpec.model_validate_json(spec.model_dump_json()).plmn == spec.plmn


@pytest.mark.parametrize("field,value", [
    ("mcc", 1), ("mcc", "01"), ("mcc", "0001"), ("mcc", "abc"),
    ("mcc", "001\n"), ("mnc", 1), ("mnc", "1"), ("mnc", "0001"),
    ("mnc", "ab"), ("mnc", "０１"),
])
def test_invalid_plmn(plan, field, value):
    plan["plmn"][field] = value
    with pytest.raises(ValidationError) as error:
        NetworkSpec.model_validate(plan)
    assert error.value.errors()[0]["loc"] == ("plmn", field)


@pytest.mark.parametrize("tac", [0, -1, 0xFFFFFE, 0x1000000, "1", True])
def test_invalid_tac(plan, tac):
    plan["tac"] = tac
    with pytest.raises(ValidationError) as error:
        NetworkSpec.model_validate(plan)
    assert error.value.errors()[0]["loc"] == ("tac",)


@pytest.mark.parametrize("tac", [1, 0xFFFFFD, 0xFFFFFF])
def test_valid_tac(plan, tac):
    plan["tac"] = tac
    assert NetworkSpec.model_validate(plan).tac == tac


def test_multiple_reference_errors_are_reported_together(plan):
    plan["core"]["vm_id"] = "missing-core"
    plan["gnbs"][0]["vm_id"] = "missing-ran"
    plan["gnbs"][0]["slice_ids"] = ["missing-slice"]
    with pytest.raises(ValidationError) as error:
        NetworkSpec.model_validate(plan)
    locations = {issue["loc"] for issue in error.value.errors()}
    assert locations == {
        ("core", "vm_id"),
        ("gnbs", 0, "vm_id"),
        ("gnbs", 0, "slice_ids", 0),
    }


@pytest.mark.parametrize("count", [0, -1, True, "10", 1.5])
def test_invalid_ue_count(plan, count):
    plan["ue_groups"][0]["count"] = count
    with pytest.raises(ValidationError) as error:
        NetworkSpec.model_validate(plan)
    assert error.value.errors()[0]["loc"] == ("ue_groups", 0, "count")


def test_multiple_dnns_and_groups(plan):
    plan["slices"].append({"id": "slice-private", "name": "Private", "sst": 2})
    plan["dnns"].append({
        "name": "private", "subnet": "10.46.0.0/16", "nat": False,
        "slice_id": "slice-private",
    })
    plan["gnbs"][0]["slice_ids"].append("slice-private")
    plan["ue_groups"][0]["dnn_names"].append("private")
    plan["ue_groups"].append({**plan["ue_groups"][0], "id": "group-2", "count": 2})
    spec = NetworkSpec.model_validate(plan)
    assert sum(group.count for group in spec.ue_groups) == 12
    assert spec.dnns[1].nat is False
    assert spec.ue_groups[0].dnn_names == ["internet", "private"]


@pytest.mark.parametrize("subnet", ["10.45.0.0/16", "10.45.1.0/24", "10.0.0.0/8"])
def test_overlapping_subnets_rejected_across_slices(plan, subnet):
    plan["slices"].append({"id": "other", "name": "Other", "sst": 2})
    plan["dnns"].append({
        "name": "other", "subnet": subnet, "nat": False, "slice_id": "other",
    })
    with pytest.raises(ValidationError, match="overlaps") as error:
        NetworkSpec.model_validate(plan)
    assert error.value.errors()[0]["loc"] == ("dnns", 1, "subnet")


def test_ipv6_subnet_overlap(plan):
    plan["dnns"][0]["subnet"] = "2001:db8::/48"
    plan["dnns"].append({**plan["dnns"][0], "name": "other", "subnet": "2001:db8:0:1::/64"})
    with pytest.raises(ValidationError, match="overlaps"):
        NetworkSpec.model_validate(plan)


def test_adjacent_subnets_and_different_families_do_not_overlap(plan):
    plan["dnns"][0]["subnet"] = "10.45.0.0/24"
    for name, subnet in [("adjacent", "10.45.1.0/24"), ("ipv6", "2001:db8::/64")]:
        plan["dnns"].append({**plan["dnns"][0], "name": name, "subnet": subnet})
    NetworkSpec.model_validate(plan)


@pytest.mark.parametrize("subnet", ["not-a-network", "10.45.0.1/24", "10.0.0.0/33"])
def test_invalid_subnet(plan, subnet):
    plan["dnns"][0]["subnet"] = subnet
    with pytest.raises(ValidationError):
        NetworkSpec.model_validate(plan)


@pytest.mark.parametrize("nat", ["true", "false", 0, 1, None])
def test_nat_requires_boolean(plan, nat):
    plan["dnns"][0]["nat"] = nat
    with pytest.raises(ValidationError) as error:
        NetworkSpec.model_validate(plan)
    assert error.value.errors()[0]["loc"] == ("dnns", 0, "nat")


@pytest.mark.parametrize("path", [("dnns",), ("ue_groups", 0, "dnn_names")])
def test_required_dnn_lists_are_nonempty(plan, path):
    target = plan
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = []
    with pytest.raises(ValidationError) as error:
        NetworkSpec.model_validate(plan)
    assert error.value.errors()[0]["loc"] == path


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


@pytest.mark.parametrize("field", ["network_functions", "ues"])
def test_legacy_fields_are_rejected(plan, field):
    plan[field] = []
    with pytest.raises(ValidationError) as error:
        NetworkSpec.model_validate(plan)
    assert error.value.errors()[0]["type"] == "extra_forbidden"


def test_core_profile_is_required(plan):
    del plan["core"]["profile"]
    with pytest.raises(ValidationError) as error:
        NetworkSpec.model_validate(plan)
    assert error.value.errors()[0]["loc"] == ("core", "profile")
