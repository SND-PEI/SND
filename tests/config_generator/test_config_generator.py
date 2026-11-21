import pytest
import yaml

from worker.config_generator.derive import DEFAULT_KEY, DEFAULT_OPC, derive, imsi
from worker.config_generator.render import render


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


def test_render_rejects_second_gnb(scenario):
    spec = scenario("s1")
    spec.gnbs.append(spec.gnbs[0].model_copy(update={"id": "gnb-2"}))

    with pytest.raises(ValueError, match="one gNB"):
        render(spec)
