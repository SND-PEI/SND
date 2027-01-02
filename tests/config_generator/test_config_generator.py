import copy
import json
from ipaddress import IPv4Network
from pathlib import Path

import pytest
import yaml
from cryptography import x509
from cryptography.hazmat.primitives import serialization

from shared.models.network_spec import NetworkSpec, PlmnSpec
from worker.config_generator.derive import DEFAULT_KEY, DEFAULT_OPC, derive, imsi
from worker.config_generator.plugins.open5gs.subscribers import subscriber
from worker.config_generator.render import DELAY_LOSS, SUBSCRIBERS, TLS_HOSTS, UE_NETWORKS, render


def test_imsi_is_15_digits_with_3_digit_mnc():
    assert imsi("001", "01", 1) == "001010000000001"
    assert imsi("001", "001", 1) == "001001000000001"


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


def test_ue_on_two_slices(scenario):
    data = scenario("s4").model_dump()
    data["ue_groups"][0]["dnn_names"] = ["urllc", "internet"]
    files = render(NetworkSpec.model_validate(data))
    ue = yaml.safe_load(files["/etc/ueransim/ue-ues-embb.yaml"])
    first, second = {"sst": 2, "sd": 1}, {"sst": 1}

    # each connection asks for its own DNN's slice, and the UE may use both
    assert [(s["apn"], s["slice"]) for s in ue["sessions"]] == [("urllc", first), ("internet", second)]
    assert ue["configured-nssai"] == ue["default-nssai"] == [first, second]
    # the core allows each DNN on its slice only
    slices = json.loads(files[SUBSCRIBERS])[0]["slice"]
    assert [(s["sst"]["$numberInt"], s.get("sd"), [d["name"] for d in s["session"]]) for s in slices] == [
        ("2", "000001", ["urllc"]), ("1", None, ["internet"])]
    expected = json.loads(files["/var/lib/snd/expected.json"])["ues"][0]["dnns"]
    assert [(d["name"], d["sst"], d["sd"]) for d in expected] == [("urllc", 2, "000001"), ("internet", 1, None)]


def test_speed_limit_on_every_connection_of_the_group(scenario):
    data = scenario("s3").model_dump()
    data["ue_groups"][0] |= {"downlink_mbps": 10, "uplink_mbps": 2}
    files = render(NetworkSpec.model_validate(data))
    bps = lambda ambr: [int(ambr[way]["value"]["$numberInt"]) * 1000 ** int(ambr[way]["unit"]["$numberInt"])
                        for way in ("downlink", "uplink")]
    subscriber = json.loads(files[SUBSCRIBERS])[0]

    assert [bps(s["ambr"]) for s in subscriber["slice"][0]["session"]] == [[10_000_000, 2_000_000]] * 2
    ue = json.loads(files["/var/lib/snd/expected.json"])["ues"][0]
    assert (ue["downlink_mbps"], ue["uplink_mbps"]) == (10, 2)


def test_fixed_ips_and_range(scenario):
    data = scenario("s4").model_dump()
    dnn = data["dnns"][0]["name"]
    data["dnns"][0]["ip_range"] = {"first_ip": "192.168.100.10", "last_ip": "192.168.100.20"}
    data["ue_groups"][0]["fixed_ips"] = [{"dnn_name": dnn, "first_ip": "192.168.100.12"}]
    files = render(NetworkSpec.model_validate(data))
    smf = yaml.safe_load(files["/etc/open5gs/smf.yaml"])["smf"]["session"]

    # consecutive addresses, in the order of the UEs
    sessions = [s["slice"][0]["session"][0] for s in json.loads(files[SUBSCRIBERS])]
    assert [s.get("ue") for s in sessions] == [{"ipv4": "192.168.100.12"}, {"ipv4": "192.168.100.13"}, None, None]
    # the SMF doesn't reserve them: without this another UE gets the same address
    automatic = ["192.168.100.10-192.168.100.11", "192.168.100.14-192.168.100.20"]
    assert smf[0]["range"] == automatic
    assert "range" not in smf[1]
    expected = [ue["dnns"][0] for ue in json.loads(files["/var/lib/snd/expected.json"])["ues"]]
    assert [d["ip"] for d in expected] == ["192.168.100.12", "192.168.100.13", None, None]
    assert expected[0]["ranges"] == automatic


def test_delay_and_loss_on_the_dnns_that_ask(scenario):
    data = scenario("s3").model_dump()
    assert DELAY_LOSS not in render(NetworkSpec.model_validate(data))
    data["dnns"][1] |= {"delay_ms": 80, "loss_percent": 0.5}
    files = render(NetworkSpec.model_validate(data))
    commands = [line for line in files[DELAY_LOSS].splitlines() if line.startswith("tc ")]

    assert commands == ["tc qdisc replace dev ogstun2 root netem limit 100000 delay 80ms loss 0.5%"]
    expected = json.loads(files["/var/lib/snd/expected.json"])["ues"][0]["dnns"]
    assert [(d["tun"], d["delay_ms"], d["loss_percent"]) for d in expected] == [("ogstun", None, None), ("ogstun2", 80, 0.5)]


def test_s3_nat_only_for_internet(scenario):
    nat = render(scenario("s3"))["/etc/nftables.d/snd-nat.nft"]

    assert 'ip saddr 192.168.100.0/24 oifname != { "ogstun", "ogstun2" } masquerade' in nat
    assert "192.168.101.0/24" not in nat  # ims stays off the internet


def test_rules_between_dnns(scenario):
    data = scenario("s3").model_dump()
    data["dnns"].append({**data["dnns"][1], "name": "cameras", "subnet": "192.168.102.0/24"})

    def rules(links):
        files = render(NetworkSpec.model_validate({**data, "dnn_links": links}))
        nat = files["/etc/nftables.d/snd-nat.nft"]
        return {line.strip() for line in nat.splitlines() if line.endswith("drop")}, json.loads(files["/var/lib/snd/expected.json"])["dnn_rules"]

    assert rules(None) == (set(), [])  # nothing said: all DNNs reach each other
    dropped, expected = rules([{"dnn_a": "cameras", "dnn_b": "internet"}])
    assert dropped == {f'iifname "{a}" oifname "{b}" drop' for a, b in (
        ("ogstun", "ogstun2"), ("ogstun2", "ogstun"), ("ogstun2", "ogstun3"), ("ogstun3", "ogstun2"))}
    assert expected == [{"dnns": ["internet", "ims"], "allowed": False}, {"dnns": ["internet", "cameras"], "allowed": True},
                        {"dnns": ["ims", "cameras"], "allowed": False}]
    assert len(rules([])[0]) == 6  # an empty list blocks every pair


def _several(scenario):
    """internet on the main programs, ims on another UPF, urllc on an AMF, SMF and UPF of its own."""
    data = scenario("s4").model_dump()
    data["slices"][1]["amf"] = "b"
    data["dnns"][1] |= {"smf": "b", "upf": "b"}
    data["dnns"].insert(1, {**data["dnns"][0], "name": "ims", "subnet": "192.168.102.0/24", "upf": "a"})
    return data


def test_several_amfs_smfs_and_upfs(scenario):
    files = render(NetworkSpec.model_validate(_several(scenario)))
    load = lambda name: yaml.safe_load(files[f"/etc/open5gs/{name}.yaml"])[name[:3]]
    amf, amf_b, smf, smf_b, upf, upf_a, upf_b = map(load, ("amf", "amf-b", "smf", "smf-b", "upf", "upf-a", "upf-b"))
    dnns = lambda config: [s["dnn"] for s in config["session"] if "dnn" in s]

    # the gNB knows both AMFs, and each AMF serves its own slice, with an identity of its own
    gnb = yaml.safe_load(files["/etc/ueransim/gnb-gnb-1.yaml"])
    assert [a["address"] for a in gnb["amfConfigs"]] == [a["ngap"]["server"][0]["address"] for a in (amf, amf_b)]
    assert [a["plmn_support"][0]["s_nssai"] for a in (amf, amf_b)] == [[{"sst": 1}], [{"sst": 2, "sd": 1}]]
    assert amf["guami"][0]["amf_id"] != amf_b["guami"][0]["amf_id"] and amf["amf_name"] != amf_b["amf_name"]
    # the AMF finds the SMF by slice and DNN, and the SMF the UPF by DNN
    assert [s["info"][0]["s_nssai"][0]["dnn"] for s in (smf, smf_b)] == [dnns(smf), dnns(smf_b)] == [["internet", "ims"], ["urllc"]]
    addresses = [u["pfcp"]["server"][0]["address"] for u in (upf, upf_a, upf_b)]
    assert smf["pfcp"]["client"]["upf"] == [{"address": addresses[0], "dnn": ["internet"]}, {"address": addresses[1], "dnn": ["ims"]}]
    assert smf_b["pfcp"]["client"]["upf"] == [{"address": addresses[2], "dnn": ["urllc"]}]
    # each UPF opens only the tuns of its DNNs; without "dev" it would open ogstun
    assert [[s.get("dev", "ogstun") for s in u["session"]] for u in (upf, upf_a, upf_b)] == [["ogstun", "ogstun"], ["ogstun2"], ["ogstun3"]]
    # no two programs on the same address
    ips = [c["sbi"]["server"][0]["address"] for c in (amf, amf_b, smf, smf_b)] + addresses
    assert len(set(ips)) == len(ips)
    expected = json.loads(files["/var/lib/snd/expected.json"])
    assert expected["nfs"][-7:] == ["upf", "upf:a", "upf:b", "smf", "smf:b", "amf", "amf:b"]
    assert expected["ues"][2]["dnns"][0]["programs"] == ["amf:b", "smf:b", "upf:b"]


def test_program_nobody_uses_does_not_run(scenario):
    data = scenario("s1").model_dump()
    data["dnns"][0]["upf"] = "only"
    files = render(NetworkSpec.model_validate(data))
    assert "/etc/open5gs/upf.yaml" not in files and "/etc/open5gs/upf-only.yaml" in files
    nfs = json.loads(files["/var/lib/snd/expected.json"])["nfs"]
    assert "upf:only" in nfs and "upf" not in nfs


def test_several_amfs_or_upfs_need_one_vm(scenario):
    several = _several(scenario)
    several["virtual_machines"] = [{**several["virtual_machines"][0], "id": vm} for vm in ("vm-1", "vm-2", "vm-3")]
    several["core"]["vm_id"], several["gnbs"][0]["vm_id"] = "vm-1", "vm-2"
    for group in several["ue_groups"]:
        group["vm_id"] = "vm-3"
    with pytest.raises(ValueError, match="Several AMFs only work with everything on one VM"):
        render(NetworkSpec.model_validate(several))
    several["slices"][1]["amf"] = None
    with pytest.raises(ValueError, match="Several UPFs only work with everything on one VM"):
        render(NetworkSpec.model_validate(several))
    for dnn in several["dnns"]:
        dnn["upf"] = None
    assert "/etc/open5gs/smf-b.yaml" in render(NetworkSpec.model_validate(several))


def test_render_layouts(scenario):
    spec = scenario("s4")
    spec.core.vm_id, spec.gnbs[0].vm_id = "vm-1", "vm-2"
    for group, vm in zip(spec.ue_groups, ["vm-3", "vm-1"], strict=True):  # UE groups split
        group.vm_id = vm

    with pytest.raises(ValueError, match="three different VMs"):
        render(spec)

    # several gNBs have no address of their own on a separate gNB VM
    spec = two_gnbs(scenario)
    spec.gnbs[0].vm_id = spec.gnbs[1].vm_id = "vm-2"
    spec.ue_groups[0].vm_id = spec.ue_groups[1].vm_id = "vm-3"
    with pytest.raises(ValueError, match="Several gNBs"):
        render(spec)


def two_gnbs(scenario):
    """s4 with one gNB per slice: embb UEs on gnb-1, urllc UEs on gnb-2."""
    data = scenario("s4").model_dump()
    gnb = data["gnbs"][0]
    data["gnbs"] = [{**gnb, "slice_ids": ["embb"]}, {**gnb, "id": "gnb-2", "slice_ids": ["urllc"]}]
    data["ue_groups"][0]["gnb_id"], data["ue_groups"][1]["gnb_id"] = "gnb-1", "gnb-2"
    return NetworkSpec.model_validate(data)


def test_each_ue_group_reaches_its_own_gnb(scenario):
    files = render(two_gnbs(scenario))
    load = lambda name: yaml.safe_load(files[f"/etc/ueransim/{name}.yaml"])
    first, second = load("gnb-gnb-1"), load("gnb-gnb-2")

    assert load("ue-ues-embb")["gnbSearchList"] == [first["linkIp"]]
    assert load("ue-ues-urllc")["gnbSearchList"] == [second["linkIp"]]
    # every nr-gnb uses the same ports and the AMF knows a gNB by its id
    assert first["linkIp"] != second["linkIp"] and first["ngapIp"] != second["ngapIp"] and first["gtpIp"] != second["gtpIp"]
    assert int(first["nci"], 16) >> 4 != int(second["nci"], 16) >> 4  # idLength 32: the last 4 bits are the cell
    assert (first["slices"], second["slices"]) == ([{"sst": 1}], [{"sst": 2, "sd": 1}])


def test_gnb_with_its_own_tac(scenario):
    spec = two_gnbs(scenario)
    spec.gnbs[1].tac = 7
    files = render(spec)
    load = lambda path: yaml.safe_load(files[path])

    assert (load("/etc/ueransim/gnb-gnb-1.yaml")["tac"], load("/etc/ueransim/gnb-gnb-2.yaml")["tac"]) == (1, 7)
    # the AMF refuses a gNB whose TAC it doesn't serve
    assert load("/etc/open5gs/amf.yaml")["amf"]["tai"][0]["tac"] == [1, 7]


def test_gnb_with_its_own_operator(scenario):
    spec = two_gnbs(scenario)
    spec.gnbs[1].tac, spec.gnbs[1].plmn = 7, PlmnSpec(mcc="268", mnc="006")
    files = render(spec)
    load = lambda path: yaml.load(files[path], yaml.BaseLoader)  # text, as Open5GS reads it: mnc 006 isn't 6
    first, second = {"mcc": "001", "mnc": "01"}, {"mcc": "268", "mnc": "006"}
    plmn = lambda config: {"mcc": config["mcc"], "mnc": config["mnc"]}

    # the gNB and its UEs are of the same operator, down to the SIMs
    for name, expected in (("gnb-gnb-1", first), ("ue-ues-embb", first), ("gnb-gnb-2", second), ("ue-ues-urllc", second)):
        assert plmn(load(f"/etc/ueransim/{name}.yaml")) == expected
    assert load("/etc/ueransim/ue-ues-urllc.yaml")["supi"] == "imsi-268006000000003"
    subscribers = [s["imsi"] for s in json.loads(files["/var/lib/snd/subscribers.json"])]
    assert subscribers == ["001010000000001", "001010000000002", "268006000000003", "268006000000004"]

    # the core serves both
    amf = load("/etc/open5gs/amf.yaml")["amf"]
    for served in (amf["guami"], amf["plmn_support"], load("/etc/open5gs/nrf.yaml")["nrf"]["serving"]):
        assert [s["plmn_id"] for s in served] == [first, second]
    assert amf["tai"] == [{"plmn_id": first, "tac": "1"}, {"plmn_id": second, "tac": "7"}]


def test_render_three_vm_addresses(scenario):
    spec = scenario("s1")
    spec.core.vm_id, spec.gnbs[0].vm_id, spec.ue_groups[0].vm_id = "vm-1", "vm-2", "vm-3"
    core, gnb = "10.255.32.91", "10.255.32.78"

    files = render(spec, {"core": core, "gnb": gnb, "ue": "10.255.32.141"})
    load = lambda path: yaml.safe_load(files[path])
    gnb_yaml = load("/etc/ueransim/gnb-gnb-1.yaml")

    assert load("/etc/open5gs/amf.yaml")["amf"]["ngap"]["server"][0]["address"] == core
    assert load("/etc/open5gs/upf.yaml")["upf"]["gtpu"]["server"][0]["address"] == core
    assert (gnb_yaml["linkIp"], gnb_yaml["ngapIp"], gnb_yaml["gtpIp"]) == (gnb, gnb, gnb)
    assert gnb_yaml["amfConfigs"][0]["address"] == core
    assert load("/etc/ueransim/ue-ues.yaml")["gnbSearchList"] == [gnb]

def test_render_rejects_bad_names(scenario):
    name = "../../x"
    spec = scenario("s1")
    spec.ue_groups[0].id = name
    with pytest.raises(ValueError, match="UE group id"):
        render(spec)

    spec = scenario("s1")
    spec.dnns[0].name = name
    with pytest.raises(ValueError, match="DNN name"):
        render(spec)


def test_dnn_name_stays_a_string(scenario):
    name = "123"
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


@pytest.mark.parametrize("name", ["s1", "s4"])
def test_values_agree_across_files(scenario, name):
    """Values that must be equal in several files, or nothing connects. Read as text (BaseLoader): 01 stays 01."""
    # Not the scenarios' 001/01 and TAC 1, so a value written by hand in a template can't pass by luck.
    spec = NetworkSpec.model_validate({**scenario(name).model_dump(), "plmn": {"mcc": "999", "mnc": "700"}, "tac": 7})
    files = render(spec)
    load = lambda path: yaml.load(files[path], Loader=yaml.BaseLoader)
    amf, nrf, gnb = load("/etc/open5gs/amf.yaml")["amf"], load("/etc/open5gs/nrf.yaml")["nrf"], load("/etc/ueransim/gnb-gnb-1.yaml")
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

    # the AMF and the gNB announce exactly the spec's slices
    slices = lambda conf: {(s["sst"], int(s["sd"], 16) if "sd" in s else None) for s in conf}
    wanted = {(str(s.sst), int(s.sd, 16) if s.sd else None) for s in spec.slices}
    assert slices(amf["plmn_support"][0]["s_nssai"]) == slices(gnb["slices"]) == wanted


def test_group_with_its_own_key(scenario):
    data = scenario("s4").model_dump()
    data["ue_groups"][0]["own_key"] = True
    files = render(NetworkSpec.model_validate(data))
    keys = [(s["security"]["k"], s["security"]["opc"]) for s in json.loads(files[SUBSCRIBERS])]
    ue = [yaml.load(files[f"/etc/ueransim/ue-{group}.yaml"], yaml.BaseLoader) for group in ("ues-embb", "ues-urllc")]

    # the SIMs and the core agree, and only that group changed
    assert keys == [(ue[0]["key"], ue[0]["op"])] * 2 + [(ue[1]["key"], ue[1]["op"])] * 2
    assert keys[2] == (DEFAULT_KEY, DEFAULT_OPC)
    assert keys[0][0] != DEFAULT_KEY and keys[0][1] != DEFAULT_OPC


def test_imei(scenario):
    data = scenario("s4").model_dump()
    data["ue_groups"][0] |= {"count": 1, "imei": "490154203237518"}
    files = render(NetworkSpec.model_validate(data))
    ue = yaml.load(files["/etc/ueransim/ue-ues-embb.yaml"], yaml.BaseLoader)

    # the core gets the 14 digits of the device plus the software version, not the check digit
    assert (ue["imei"], ue["imeiSv"]) == ("490154203237518", "4901542032375100")
    assert [u["imei_sv"] for u in json.loads(files["/var/lib/snd/expected.json"])["ues"]] == ["4901542032375100", None, None]


def test_hidden_imsi_uses_our_own_key_pair(scenario):
    data = scenario("s4").model_dump()
    data["ue_groups"][0]["hide_imsi"] = True
    files = render(NetworkSpec.model_validate(data))
    load = lambda path: yaml.load(files[path], yaml.BaseLoader)
    hidden, clear = load("/etc/ueransim/ue-ues-embb.yaml"), load("/etc/ueransim/ue-ues-urllc.yaml")
    hnet = load("/etc/open5gs/udm.yaml")["udm"]["hnet"]

    # the UEs encrypt with the public half of the only key the core has
    assert [(k["id"], k["scheme"]) for k in hnet] == [(hidden["homeNetworkPublicKeyId"], hidden["protectionScheme"])] == [("1", "1")]
    private = serialization.load_pem_private_key(files[hnet[0]["key"]].encode(), password=None)
    assert private.public_key().public_bytes_raw().hex() == hidden["homeNetworkPublicKey"]
    assert clear["protectionScheme"] == "0"
    assert [ue["hide_imsi"] for ue in json.loads(files["/var/lib/snd/expected.json"])["ues"]] == [True, True, False, False]


def test_network_behind_a_ue(scenario):
    data = scenario("s4").model_dump()
    data["dnns"][1]["nat"] = False
    for group, name, subnet in zip(data["ue_groups"], ("internet", "urllc"), ("10.99.0.0/24", "10.98.0.0/28"), strict=True):
        group |= {"count": 1, "networks_behind": [{"dnn_name": name, "subnet": subnet}]}
    files = render(NetworkSpec.model_validate(data))

    # the core sends each network to its UE, through the tun of its DNN
    sessions = [s["slice"][0]["session"][0] for s in json.loads(files[SUBSCRIBERS])]
    assert [s["ipv4_framed_routes"] for s in sessions] == [["10.99.0.0/24"], ["10.98.0.0/28"]]
    assert "Destination=10.99.0.0/24" in files["/etc/systemd/network/99-open5gs.network"]
    assert "Destination=10.98.0.0/28" in files["/etc/systemd/network/99-open5gs-ogstun2.network"]
    # it has internet only if its DNN does
    nat = files["/etc/nftables.d/snd-nat.nft"]
    assert 'ip saddr 10.99.0.0/24 oifname != { "ogstun", "ogstun2" } masquerade' in nat and "10.98.0.0" not in nat
    # the UE has the first address of its own network
    assert [line for line in files[UE_NETWORKS].splitlines() if line.startswith("add ueransim")] == [
        "add ueransim-001010000000001-internet-psi lan1 10.99.0.1/24", "add ueransim-001010000000002-urllc-psi lan1 10.98.0.1/28"]
    expected = json.loads(files["/var/lib/snd/expected.json"])["ues"]
    assert [u["dnns"][0]["networks_behind"] for u in expected] == [
        [{"subnet": "10.99.0.0/24", "address": "10.99.0.1"}], [{"subnet": "10.98.0.0/28", "address": "10.98.0.1"}]]


def test_encryption_and_integrity(scenario):
    data = scenario("s1").model_dump()
    plain = render(NetworkSpec.model_validate(data))
    data["core"] |= {"ciphering": "NEA2", "integrity": "NIA3"}
    files = render(NetworkSpec.model_validate(data))
    security = lambda f: yaml.safe_load(f["/etc/open5gs/amf.yaml"])["amf"]["security"]
    wanted = lambda f: json.loads(f["/var/lib/snd/expected.json"])["nas_security"]

    # only the chosen one: with a list, the AMF could fall back to no encryption
    assert security(files) == {"integrity_order": ["NIA3"], "ciphering_order": ["NEA2"]}
    assert wanted(files) == {"integrity": "NIA3", "ciphering": "NEA2"}
    assert security(plain)["ciphering_order"][0] == "NEA0" and wanted(plain) is None


def test_network_name_and_t3512(scenario):
    data = scenario("s1").model_dump()
    data["core"] |= {"network_name": "007", "t3512_seconds": 1800}
    files = render(NetworkSpec.model_validate(data))
    amf = yaml.safe_load(files["/etc/open5gs/amf.yaml"])["amf"]

    assert amf["network_name"] == {"full": "007", "short": "007"}  # still text, not a number
    assert amf["time"]["t3512"]["value"] == json.loads(files["/var/lib/snd/expected.json"])["t3512_seconds"] == 1800


def test_refused_operator(scenario):
    data = scenario("s4").model_dump()
    other = {"mcc": "001", "mnc": "02"}
    data["gnbs"].append(data["gnbs"][0] | {"id": "gnb-2", "plmn": other})
    for group, gnb in zip(data["ue_groups"], ("gnb-1", "gnb-2"), strict=True):
        group["gnb_id"] = gnb
    access = lambda f: yaml.load(f["/etc/open5gs/amf.yaml"], yaml.BaseLoader)["amf"].get("access_control")
    assert access(render(NetworkSpec.model_validate(data))) is None
    data["core"]["refused_operators"] = [other]
    files = render(NetworkSpec.model_validate(data))

    # the accepted one has to be listed too: the AMF refuses every operator that isn't
    assert access(files) == [{"plmn_id": {"mcc": "001", "mnc": "01"}}, {"plmn_id": other | {"reject_cause": "11"}}]
    assert [u["refused"] for u in json.loads(files["/var/lib/snd/expected.json"])["ues"]] == [False, False, True, True]


def test_tls_between_the_core_programs(scenario):
    data = scenario("s1").model_dump()
    ips = {"nrf": "127.0.0.10", "scp": "127.0.0.200", "ausf": "127.0.0.11", "udm": "127.0.0.12", "udr": "127.0.0.20", "pcf": "127.0.0.13",
           "nssf": "127.0.0.14", "bsf": "127.0.0.15", "amf": "127.0.0.5", "smf": "127.0.0.4"}
    load = lambda f: {nf: yaml.safe_load(f[f"/etc/open5gs/{nf}.yaml"])[nf] for nf in ips}
    data["core"]["tls"] = True
    files = render(NetworkSpec.model_validate(data))

    for nf, config in load(files).items():
        # everyone offers and asks for TLS: one left in clear can't talk to the others
        tls = config["default"]["tls"]
        assert (tls["server"]["scheme"], tls["client"]["scheme"]) == ("https", "https")
        assert "http://" not in files[f"/etc/open5gs/{nf}.yaml"]
        name = config["sbi"]["server"][0]["address"]
        assert f"{ips[nf]} {name}\n" in files[TLS_HOSTS]
        ca, cert = (x509.load_pem_x509_certificate(files[path].encode())
                    for path in (tls["client"]["cacert"], tls["server"]["cert"]))
        cert.verify_directly_issued_by(ca)
        key = serialization.load_pem_private_key(files[tls["server"]["private_key"]].encode(), password=None)
        assert key.public_key() == cert.public_key()
        assert name in cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value.get_values_for_type(x509.DNSName)
    # and nothing of it stays in the configs of a network without TLS
    data["core"]["tls"] = False
    plain = render(NetworkSpec.model_validate(data))
    assert {nf: config["sbi"]["server"][0]["address"] for nf, config in load(plain).items()} == ips
    assert not any("default" in config for config in load(plain).values())
    assert not any("https" in text or path.startswith("/etc/open5gs/tls/") for path, text in plain.items())
