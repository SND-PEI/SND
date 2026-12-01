import copy
import json
from ipaddress import IPv4Network
from pathlib import Path

import pytest
import yaml

from shared.models.network_spec import NetworkSpec
from worker.config_generator.derive import derive, imsi
from worker.config_generator.plugins.open5gs.subscribers import subscriber
from worker.config_generator.render import EXPECTED, SUBSCRIBERS, render


def test_s2_ten_unique_imsis(scenario):
    d = derive(scenario("s2"))

    imsis = [ue.imsi for ue in d.ues]
    assert len(imsis) == 10
    assert (imsis[0], imsis[-1]) == ("001010000000001", "001010000000010")


def test_imsi_is_15_digits_with_3_digit_mnc():
    assert imsi("001", "01", 1) == "001010000000001"
    assert imsi("001", "001", 1) == "001001000000001"


def test_s3_two_dnns_two_tuns(scenario):
    d = derive(scenario("s3"))

    assert [(x.name, x.tun, x.gateway, x.nat) for x in d.dnns] == [
        ("internet", "ogstun", "192.168.100.1", True),
        ("ims", "ogstun2", "192.168.101.1", False),
    ]
    assert d.ues[0].dnns == ("internet", "ims")


def test_s4_numbering_continues_across_groups(scenario):
    d = derive(scenario("s4"))

    assert [(ue.imsi, ue.sst, ue.sd, ue.dnns) for ue in d.ues] == [
        ("001010000000001", 1, None, ("internet",)),
        ("001010000000002", 1, None, ("internet",)),
        ("001010000000003", 2, "000001", ("urllc",)),
        ("001010000000004", 2, "000001", ("urllc",)),
    ]


def test_s1_amf_fields(scenario):
    amf = yaml.safe_load(render(scenario("s1"))["/etc/open5gs/amf.yaml"])["amf"]

    plmn = {"mcc": 1, "mnc": 1}
    assert amf["guami"][0]["plmn_id"] == plmn
    assert amf["tai"][0]["plmn_id"] == plmn
    assert amf["tai"][0]["tac"] == 1
    assert amf["plmn_support"][0]["plmn_id"] == plmn
    assert amf["plmn_support"][0]["s_nssai"] == [{"sst": 1}]


def test_s3_second_dnn_gets_own_tun(scenario):
    files = render(scenario("s3"))
    upf = yaml.safe_load(files["/etc/open5gs/upf.yaml"])["upf"]

    assert upf["session"][1] == {
        "subnet": "192.168.101.0/24", "gateway": "192.168.101.1", "dnn": "ims", "dev": "ogstun2",
    }
    assert "Address=192.168.101.1/24" in files["/etc/systemd/network/99-open5gs-ogstun2.network"]


def test_s4_slices_in_amf_nssf_and_ue_groups(scenario):
    files = render(scenario("s4"))
    amf = yaml.safe_load(files["/etc/open5gs/amf.yaml"])["amf"]
    nssf = yaml.safe_load(files["/etc/open5gs/nssf.yaml"])["nssf"]
    urllc = yaml.safe_load(files["/etc/ueransim/ue-ues-urllc.yaml"])

    assert amf["plmn_support"][0]["s_nssai"] == [{"sst": 1}, {"sst": 2, "sd": 1}]
    assert [n["s_nssai"] for n in nssf["sbi"]["client"]["nsi"]] == [{"sst": 1}, {"sst": 2, "sd": 1}]
    assert urllc["supi"] == "imsi-001010000000003"
    assert urllc["sessions"] == [{"type": "IPv4", "apn": "urllc", "slice": {"sst": 2, "sd": 1}}]
    assert files["/etc/ueransim/ue-ues-urllc.env"] == "UE_COUNT=2\n"


# Subscribers exported from MongoDB on the dev VM, made by open5gs-dbctl.
REFERENCE = Path(__file__).parent / "reference_subscribers"


def _reference(imsi):
    doc = json.loads((REFERENCE / f"sub-{imsi}.json").read_text())

    def drop_ids(x):
        if isinstance(x, dict):
            return {k: drop_ids(v) for k, v in x.items() if k != "_id"}
        if isinstance(x, list):
            return [drop_ids(v) for v in x]
        return x

    doc = drop_ids(doc)
    # Filled in by the core after the UE registered, not by us.
    doc["imeisv"] = []
    doc["security"].pop("sqn", None)
    return doc


def test_subscriber_one_dnn_matches_dbctl(scenario):
    ue = derive(scenario("s1")).ues[0]
    assert subscriber(ue) == _reference("001010000000001")


def test_subscriber_slice_with_sd_matches_dbctl(scenario):
    ue = derive(scenario("s4")).ues[2]
    assert subscriber(ue) == _reference("001010000000003")


def test_subscriber_two_dnns_matches_dbctl(scenario):
    ue = derive(scenario("s3")).ues[0]
    doc = subscriber(ue)
    doc["imsi"] = "001010000000099"

    expected = _reference("001010000000099")
    # dbctl's update_apn writes other defaults for the 2nd DNN; we write it like the 1st.
    sessions = expected["slice"][0]["session"]
    sessions[1] = copy.deepcopy(sessions[0]) | {"name": "ims"}
    assert doc == expected


def test_s3_nat_only_for_internet(scenario):
    nat = render(scenario("s3"))["/etc/nftables.d/snd-nat.nft"]

    assert 'ip saddr 192.168.100.0/24 oifname != "ogstun" masquerade' in nat
    assert "192.168.101.0/24" not in nat  # ims stays off the internet


def test_render_rejects_second_gnb(scenario):
    spec = scenario("s1")
    spec.gnbs.append(spec.gnbs[0].model_copy(update={"id": "gnb-2"}))

    with pytest.raises(ValueError, match="one gNB"):
        render(spec)


# (core, gNB, each UE group) -> VM; S4 has two UE groups
@pytest.mark.parametrize("core, gnb, ues, ok", [
    ("vm-1", "vm-1", ["vm-1", "vm-1"], True),
    ("vm-1", "vm-2", ["vm-3", "vm-3"], True),
    ("vm-1", "vm-1", ["vm-2", "vm-2"], False),  # core + gNB together
    ("vm-1", "vm-2", ["vm-2", "vm-2"], False),  # gNB + UEs together
    ("vm-1", "vm-2", ["vm-3", "vm-1"], False),  # UE groups split
])
def test_render_layouts(scenario, core, gnb, ues, ok):
    spec = scenario("s4")
    spec.core.vm_id, spec.gnbs[0].vm_id = core, gnb
    for group, vm in zip(spec.ue_groups, ues, strict=True):
        group.vm_id = vm

    if ok:
        render(spec)
    else:
        with pytest.raises(ValueError, match="three different VMs"):
            render(spec)


def test_render_refuses_unused_vm(scenario):
    spec = scenario("s1")
    spec.virtual_machines.append(spec.virtual_machines[0].model_copy(update={"id": "vm-2"}))

    with pytest.raises(ValueError, match="Nothing runs on VM"):
        render(spec)


def test_render_three_vm_addresses(scenario):
    spec = scenario("s1")
    spec.core.vm_id, spec.gnbs[0].vm_id, spec.ue_groups[0].vm_id = "vm-1", "vm-2", "vm-3"
    core, gnb = "10.255.32.91", "10.255.32.78"

    files = render(spec, {"core": core, "gnb": gnb, "ue": "10.255.32.141"})
    load = lambda path: yaml.safe_load(files[path])
    gnb_yaml = load("/etc/ueransim/gnb.yaml")

    assert load("/etc/open5gs/amf.yaml")["amf"]["ngap"]["server"][0]["address"] == core
    assert load("/etc/open5gs/upf.yaml")["upf"]["gtpu"]["server"][0]["address"] == core
    assert (gnb_yaml["linkIp"], gnb_yaml["ngapIp"], gnb_yaml["gtpIp"]) == (gnb, gnb, gnb)
    assert gnb_yaml["amfConfigs"][0]["address"] == core
    assert load("/etc/ueransim/ue-ues.yaml")["gnbSearchList"] == [gnb]

@pytest.mark.parametrize("name", ["my group", "a/b", "../../x", "Phones", "-"])
def test_render_rejects_bad_names(scenario, name):
    spec = scenario("s1")
    spec.ue_groups[0].id = name
    with pytest.raises(ValueError, match="UE group id"):
        render(spec)

    spec = scenario("s1")
    spec.dnns[0].name = name
    with pytest.raises(ValueError, match="DNN name"):
        render(spec)


def test_render_rejects_long_names(scenario):
    spec = scenario("s1")
    spec.ue_groups[0].id = "a" * 33
    with pytest.raises(ValueError, match="at most 32"):
        render(spec)

    spec = scenario("s1")
    spec.dnns[0].name = "a" * 64
    with pytest.raises(ValueError, match="at most 63"):
        render(spec)


@pytest.mark.parametrize("name", ["true", "null", "123"])
def test_dnn_name_stays_a_string(scenario, name):
    # Allowed names that YAML would read as a bool, nothing or a number unless quoted.
    spec = scenario("s1")
    spec.dnns[0].name = name
    spec.ue_groups[0].dnn_names = [name]
    files = render(spec)
    for nf in ("smf", "upf"):
        conf = yaml.safe_load(files[f"/etc/open5gs/{nf}.yaml"])
        assert conf[nf]["session"][0]["dnn"] == name


def test_render_rejects_too_many_ues(scenario):
    spec = scenario("s2")  # 10 UEs on internet
    spec.dnns[0].subnet = IPv4Network("192.168.100.0/29")  # room for 5
    with pytest.raises(ValueError, match="has room for 5"):
        render(spec)

    spec = scenario("s2")
    spec.dnns[0].subnet = IPv4Network("10.45.0.0/16")
    spec.ue_groups[0].count = 1025
    with pytest.raises(ValueError, match="at most 1024"):
        render(spec)


def test_s3_expected_lists_both_dnns(scenario):
    expected = json.loads(render(scenario("s3"))[EXPECTED])

    assert expected["gnbs"] == ["gnb-1"]
    assert [ue["imsi"] for ue in expected["ues"]] == ["001010000000001"]
    assert expected["ues"][0]["dnns"] == [
        {"name": "internet", "subnet": "192.168.100.0/24", "gateway": "192.168.100.1", "nat": True},
        {"name": "ims", "subnet": "192.168.101.0/24", "gateway": "192.168.101.1", "nat": False},
    ]


def test_s4_subscriber_and_expected_entry_per_ue(scenario):
    files = render(scenario("s4"))
    expected = json.loads(files[EXPECTED])

    assert len(json.loads(files[SUBSCRIBERS])) == 4

    assert [(ue["imsi"], ue["group"], ue["sst"], ue["sd"]) for ue in expected["ues"]] == [
        ("001010000000001", "ues-embb", 1, None),
        ("001010000000002", "ues-embb", 1, None),
        ("001010000000003", "ues-urllc", 2, "000001"),
        ("001010000000004", "ues-urllc", 2, "000001"),
    ]


@pytest.mark.parametrize("name", ["s1", "s2", "s3", "s4"])
def test_values_agree_across_files(scenario, name):
    """Values that must be equal in several files, or nothing connects. Read as text (BaseLoader): 01 stays 01."""
    # Not the scenarios' 001/01 and TAC 1, so a value written by hand in a template can't pass by luck.
    spec = NetworkSpec.model_validate({**scenario(name).model_dump(), "plmn": {"mcc": "999", "mnc": "700"}, "tac": 7})
    files = render(spec)
    load = lambda path: yaml.load(files[path], Loader=yaml.BaseLoader)
    amf, nrf, gnb = load("/etc/open5gs/amf.yaml")["amf"], load("/etc/open5gs/nrf.yaml")["nrf"], load("/etc/ueransim/gnb.yaml")
    ues = [load(path) for path in files if path.startswith("/etc/ueransim/ue-") and path.endswith(".yaml")]
    subs = {s["imsi"]: s for s in json.loads(files[SUBSCRIBERS])}
    plmn = {"mcc": spec.plmn.mcc, "mnc": spec.plmn.mnc}

    # PLMN in the AMF, NRF, gNB, every UE and every IMSI
    for plmn_id in (amf["guami"][0]["plmn_id"], amf["tai"][0]["plmn_id"], amf["plmn_support"][0]["plmn_id"],
                    nrf["serving"][0]["plmn_id"], {"mcc": gnb["mcc"], "mnc": gnb["mnc"]},
                    *({"mcc": ue["mcc"], "mnc": ue["mnc"]} for ue in ues)):
        assert plmn_id == plmn
    assert all(imsi.startswith(spec.plmn.mcc + spec.plmn.mnc) for imsi in subs)

    # TAC in the AMF and gNB
    assert amf["tai"][0]["tac"] == gnb["tac"] == str(spec.tac)

    # SMF and UPF hand out the same pools
    pools = lambda nf: [(x["subnet"], x["gateway"], x.get("dnn")) for x in load(f"/etc/open5gs/{nf}.yaml")[nf]["session"]]
    assert pools("smf") == pools("upf")

    # each UE's keys are the ones in its subscriber entry
    for ue in ues:
        security = subs[ue["supi"].removeprefix("imsi-")]["security"]
        assert (ue["key"], ue["op"]) == (security["k"], security["opc"])

    # the gNB only announces slices the AMF serves
    sd = lambda s: int(s["sd"], 16) if "sd" in s else None
    amf_slices = {(s["sst"], sd(s)) for s in amf["plmn_support"][0]["s_nssai"]}
    assert {(s["sst"], sd(s)) for s in gnb["slices"]} <= amf_slices
