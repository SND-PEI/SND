import copy
import json
from pathlib import Path

import pytest
import yaml

from worker.config_generator.derive import DEFAULT_KEY, DEFAULT_OPC, derive, imsi
from worker.config_generator.plugins.open5gs.subscribers import subscriber
from worker.config_generator.render import EXPECTED, SUBSCRIBERS, render


def test_s1_one_ue_one_dnn(scenario):
    d = derive(scenario("s1"))

    assert len(d.ues) == 1
    ue = d.ues[0]
    assert ue.imsi == "001010000000001"
    assert (ue.key, ue.opc) == (DEFAULT_KEY, DEFAULT_OPC)
    assert (ue.sst, ue.sd) == (1, None)
    assert ue.dnns == ("internet",)

    assert len(d.dnns) == 1
    dnn = d.dnns[0]
    assert (dnn.name, dnn.tun, dnn.gateway, dnn.prefix_len, dnn.nat) == (
        "internet", "ogstun", "192.168.100.1", 24, True,
    )


def test_s2_ten_unique_imsis(scenario):
    d = derive(scenario("s2"))

    imsis = [ue.imsi for ue in d.ues]
    assert len(imsis) == 10
    assert len(set(imsis)) == 10
    assert imsis[0] == "001010000000001"
    assert imsis[-1] == "001010000000010"
    assert all(len(i) == 15 for i in imsis)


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


def test_s4_amf_lists_both_slices(scenario):
    amf = yaml.safe_load(render(scenario("s4"))["/etc/open5gs/amf.yaml"])["amf"]

    assert amf["plmn_support"][0]["s_nssai"] == [{"sst": 1}, {"sst": 2, "sd": 1}]


def test_s3_second_dnn_gets_own_tun(scenario):
    files = render(scenario("s3"))
    upf = yaml.safe_load(files["/etc/open5gs/upf.yaml"])["upf"]

    assert upf["session"][1] == {
        "subnet": "192.168.101.0/24", "gateway": "192.168.101.1", "dnn": "ims", "dev": "ogstun2",
    }
    assert "Address=192.168.101.1/24" in files["/etc/systemd/network/99-open5gs-ogstun2.network"]


def test_s4_slices_in_nssf_and_ue_groups(scenario):
    files = render(scenario("s4"))
    nssf = yaml.safe_load(files["/etc/open5gs/nssf.yaml"])["nssf"]
    urllc = yaml.safe_load(files["/etc/ueransim/ue-ues-urllc.yaml"])

    assert [n["s_nssai"] for n in nssf["sbi"]["client"]["nsi"]] == [{"sst": 1}, {"sst": 2, "sd": 1}]
    assert urllc["supi"] == "imsi-001010000000003"
    assert urllc["sessions"] == [{"type": "IPv4", "apn": "urllc", "slice": {"sst": 2, "sd": 1}}]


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


def test_s4_render_has_one_subscriber_per_ue(scenario):
    subs = json.loads(render(scenario("s4"))[SUBSCRIBERS])

    assert [s["imsi"] for s in subs] == [
        "001010000000001", "001010000000002", "001010000000003", "001010000000004",
    ]
    assert subs[2]["slice"][0]["sd"] == "000001"


def test_s3_nat_only_for_internet(scenario):
    nat = render(scenario("s3"))["/etc/nftables.d/snd-nat.nft"]

    assert 'ip saddr 192.168.100.0/24 oifname != "ogstun" masquerade' in nat
    assert "192.168.101.0/24" not in nat  # ims stays off the internet


def test_s4_ue_count_per_group(scenario):
    files = render(scenario("s4"))

    assert files["/etc/ueransim/ue-ues-embb.env"] == "UE_COUNT=2\n"
    assert files["/etc/ueransim/ue-ues-urllc.env"] == "UE_COUNT=2\n"


def test_render_rejects_second_gnb(scenario):
    spec = scenario("s1")
    spec.gnbs.append(spec.gnbs[0].model_copy(update={"id": "gnb-2"}))

    with pytest.raises(ValueError, match="one gNB"):
        render(spec)


def test_s3_expected_lists_both_dnns(scenario):
    expected = json.loads(render(scenario("s3"))[EXPECTED])

    assert expected["gnbs"] == ["gnb-1"]
    assert [ue["imsi"] for ue in expected["ues"]] == ["001010000000001"]
    assert expected["ues"][0]["dnns"] == [
        {"name": "internet", "subnet": "192.168.100.0/24", "gateway": "192.168.100.1", "nat": True},
        {"name": "ims", "subnet": "192.168.101.0/24", "gateway": "192.168.101.1", "nat": False},
    ]


def test_s4_expected_slice_per_ue(scenario):
    expected = json.loads(render(scenario("s4"))[EXPECTED])

    assert [(ue["imsi"], ue["group"], ue["sst"], ue["sd"]) for ue in expected["ues"]] == [
        ("001010000000001", "ues-embb", 1, None),
        ("001010000000002", "ues-embb", 1, None),
        ("001010000000003", "ues-urllc", 2, "000001"),
        ("001010000000004", "ues-urllc", 2, "000001"),
    ]
