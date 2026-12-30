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
    # Each test gets fresh data, without changes from earlier tests.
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
    # supernets that contain the reserved network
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


def test_ue_group_on_several_slices(plan):
    def use(slices, dnns_per_slice):
        plan["slices"] = [{"id": f"s{i}", "name": "s", "sst": i + 1} for i in range(slices)]
        plan["gnbs"][0]["slice_ids"] = [s["id"] for s in plan["slices"]]
        plan["dnns"] = [{"name": f"d{i}-{j}", "subnet": f"10.{i}.{j}.0/24", "nat": True, "slice_id": f"s{i}"}
                        for i in range(slices) for j in range(dnns_per_slice)]
        plan["ue_groups"][0]["dnn_names"] = [d["name"] for d in plan["dnns"]]

    for slices, dnns_per_slice in ((2, 4), (8, 1)):
        use(slices, dnns_per_slice)
        NetworkSpec.model_validate(plan)
    # one more of either crashes the UDR when the UE connects
    for slices, dnns_per_slice, message in ((2, 5, "at most 4 per slice"), (9, 1, "at most 8 per UE")):
        use(slices, dnns_per_slice)
        with pytest.raises(ValidationError, match=message):
            NetworkSpec.model_validate(plan)

    use(2, 1)
    plan["gnbs"][0]["slice_ids"] = ["s0"]
    with pytest.raises(ValidationError, match="'s1' of UE group .* is not served"):
        NetworkSpec.model_validate(plan)


def test_fixed_ips_and_range(plan):
    dnn, group = plan["dnns"][0], plan["ue_groups"][0]
    dnn["subnet"], name = "192.168.100.0/28", dnn["name"]  # UEs: .2 to .14
    plan["ue_groups"] = [{**group, "id": "fixed", "count": 3}, {**group, "id": "other", "count": 3}, {**group, "id": "auto", "count": 5}]

    def use(first, other, ip_range=None):
        ip = lambda last: f"192.168.100.{last}"
        for index, address in enumerate((first, other)):
            plan["ue_groups"][index]["fixed_ips"] = [{"dnn_name": name, "first_ip": ip(address)}]
        dnn["ip_range"] = ip_range and {"first_ip": ip(ip_range[0]), "last_ip": ip(ip_range[1])}

    for good in ((2, 12), (5, 8), (2, 5, (8, 13)), (6, 9, (3, 14))):
        use(*good)
        NetworkSpec.model_validate(plan)
    for bad, message in (
        ((1, 12), "must be within"),  # the gateway
        ((2, 13), "must be within"),  # the last one is the broadcast
        ((2, 4), "overlap those of"),
        ((2, 5, (8, 12)), "room for 4 UEs"),  # 5, but with none free the SMF refuses the fixed ones too
        ((6, 9, (4, 12)), "room for 2 UEs"),  # fixed ones inside the range don't count
        ((2, 5, (12, 8)), "ascending range"),
        ((2, 5, (8, 15)), "ascending range"),
    ):
        use(*bad)
        with pytest.raises(ValidationError, match=message):
            NetworkSpec.model_validate(plan)

    use(2, 5)
    plan["ue_groups"][0]["fixed_ips"][0]["dnn_name"] = "ims"
    with pytest.raises(ValidationError, match="doesn't use"):
        NetworkSpec.model_validate(plan)


def test_committed_schema_matches_current_model():
    expected = NetworkSpec.model_json_schema(mode="validation")
    expected["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    assert json.loads(SCHEMA_PATH.read_text(encoding="utf-8")) == expected, (
        "Outdated schema. Run: python -m shared.generate_schemas"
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


def test_imei_identifies_one_device(plan):
    group = plan["ue_groups"][0]
    plan["ue_groups"] = [{**group, "count": 1, "imei": "490154203237518"}, {**group, "id": "other", "count": 1, "imei": "356938035643809"}]
    NetworkSpec.model_validate(plan)
    for change, message in (({"count": 2}, "must have 1 UE"), ({"imei": "490154203237518"}, "Duplicate IMEI")):
        bad = deepcopy(plan)
        bad["ue_groups"][1] |= change
        with pytest.raises(ValidationError, match=message):
            NetworkSpec.model_validate(bad)


def test_networks_behind_a_ue(plan):
    group, name, subnet = plan["ue_groups"][0], plan["dnns"][0]["name"], plan["dnns"][0]["subnet"]
    behind = lambda *subnets: [{"dnn_name": name, "subnet": s} for s in subnets]
    eight = [f"10.99.{i}.0/24" for i in range(8)]
    plan["ue_groups"] = [{**group, "count": 1, "networks_behind": behind(*eight)}, {**group, "id": "other", "count": 1}]
    NetworkSpec.model_validate(plan)
    for change, message in (
        ({"count": 2, "networks_behind": behind("10.98.0.0/24")}, "must have 1 UE"),
        ({"networks_behind": behind("10.99.3.0/28")}, "overlaps 10.99.3.0/24 of UE group"),
        ({"networks_behind": behind(subnet)}, "overlaps .* of DNN"),
        ({"networks_behind": behind("10.255.1.0/24")}, "VM network"),
        ({"networks_behind": behind(*(f"10.98.{i}.0/24" for i in range(9)))}, "at most 8"),
        ({"networks_behind": [{"dnn_name": "missing", "subnet": "10.98.0.0/24"}]}, "doesn't use"),
    ):
        bad = deepcopy(plan)
        bad["ue_groups"][1] |= change
        with pytest.raises(ValidationError, match=message):
            NetworkSpec.model_validate(bad)


def test_t3512_only_with_values_the_amf_can_send(plan_data):
    # any other value stops the AMF from starting
    def accepted(seconds):
        plan_data["core"]["t3512_seconds"] = seconds
        try:
            return bool(NetworkSpec.model_validate(plan_data))
        except ValidationError:
            return False
    assert [s for s in (30, 45, 930, 945, 960, 990, 1860, 1920, 2400, 18600, 19200, 21600, 111600, 115200) if accepted(s)] == [
        30, 930, 960, 1860, 2400, 18600, 21600, 111600]


def test_refused_operators(plan):
    data = deepcopy(plan)
    own, other = data["plmn"], {"mcc": "268", "mnc": "06"}

    def errors(*refused):
        try:
            NetworkSpec.model_validate(data | {"core": data["core"] | {"refused_operators": list(refused)}})
        except ValidationError as error:
            return [e["loc"] for e in error.errors()]
        return []
    assert errors(own) == [("core", "refused_operators")]  # nobody would be left
    assert errors(other) == [("core", "refused_operators", 0)]  # not in the network
    group = data["ue_groups"][0]
    data["gnbs"].append(data["gnbs"][0] | {"id": "gnb-other", "plmn": other})
    data["ue_groups"] = [group | {"gnb_id": data["gnbs"][0]["id"]}, group | {"id": "refused", "gnb_id": "gnb-other"}]
    assert errors(other) == []
    assert errors(other, other) == [("core", "refused_operators", 1)]


def test_links_between_dnns(plan):
    plan["dnns"].append({**plan["dnns"][0], "name": "other", "subnet": "10.77.0.0/24"})
    name = plan["dnns"][0]["name"]
    link = {"dnn_a": name, "dnn_b": "other"}
    for good in (None, [], [link]):
        NetworkSpec.model_validate({**plan, "dnn_links": good})
    for bad, message in (([{**link, "dnn_b": "missing"}], "does not exist"), ([{**link, "dnn_b": name}], "always reach each other"),
                         ([link, {"dnn_a": "other", "dnn_b": name}], "Duplicate pair")):
        with pytest.raises(ValidationError, match=message):
            NetworkSpec.model_validate({**plan, "dnn_links": bad})


def test_extra_amfs_follow_the_slices(plan):
    base = plan["slices"][0]
    plan["slices"] = [{**base, "id": "one", "sst": 1, "sd": None}, {**base, "id": "same-sst", "sst": 1, "sd": "000001"}, {**base, "id": "two", "sst": 2, "sd": None, "amf": "b"}]
    dnn = plan["dnns"][0]
    plan["dnns"] = [{**dnn, "name": n, "subnet": f"10.77.{i}.0/24", "slice_id": s} for i, (n, s) in enumerate((("x", "one"), ("y", "same-sst"), ("z", "two")))]
    plan["gnbs"] = [{**plan["gnbs"][0], "slice_ids": ["one", "same-sst", "two"]}]
    group = {**plan["ue_groups"][0], "gnb_id": None}
    plan["ue_groups"] = [{**group, "id": "a", "dnn_names": ["x", "y"]}, {**group, "id": "b", "dnn_names": ["z"]}]
    assert NetworkSpec.model_validate(plan).programs() == ["amf", "amf:b", "smf", "upf"]

    plan["dnns"] += [{**plan["dnns"][0], "name": f"d{i}", "subnet": f"10.78.{i}.0/24", "smf": f"s{i}"} for i in range(8)]
    with pytest.raises(ValidationError, match="9 SMFs; at most 8"):
        NetworkSpec.model_validate(plan)
    del plan["dnns"][3:]

    plan["ue_groups"][1]["dnn_names"] = ["y", "z"]
    with pytest.raises(ValidationError, match="slices of different AMFs"):
        NetworkSpec.model_validate(plan)
    plan["ue_groups"][1]["dnn_names"] = ["z"]
    plan["slices"][1]["amf"] = "b"
    with pytest.raises(ValidationError, match="same SST, so they must have the same AMF"):
        NetworkSpec.model_validate(plan)
