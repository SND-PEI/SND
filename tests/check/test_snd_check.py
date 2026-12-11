import json
import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).parents[2] / "infrastructure/ansible/roles/check/files/snd_check.py"
spec = importlib.util.spec_from_file_location("snd_check", SCRIPT)
snd_check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(snd_check)

# Real lines from the AMF journal (Open5GS 2.8.0), colours included.
AMF_LOG = (
    "\x1b[32m11/16 16:32:09.411\x1b[0m: [gmm] INFO: UE SUPI[imsi-001010000000004] DNN[urllc] LBO[0] "
    "S_NSSAI[SST:2 SD:0x1] smContextRef[NULL] smContextResourceURI[NULL] (../src/amf/gmm-handler.c:1430)\n"
    "11/16 16:32:10.320: [gmm] INFO: UE SUPI[imsi-001010000000001] DNN[internet] LBO[0] "
    "S_NSSAI[SST:1 SD:0xffffff] smContextRef[NULL] smContextResourceURI[NULL] (../src/amf/gmm-handler.c:1430)\n"
)


def test_slice_per_imsi_from_amf_log():
    slices = snd_check.parse_slices(snd_check.ANSI.sub("", AMF_LOG))

    assert slices == {
        "001010000000004": (2, 0x1),
        "001010000000001": (1, snd_check.NO_SD),
    }


def test_nat_subnets_from_nft():
    # `nft list table ip snd_nat` on the VM for S3 (internet has NAT, ims does not)
    ruleset = (
        "table ip snd_nat {\n"
        "\tchain postrouting {\n"
        "\t\ttype nat hook postrouting priority srcnat; policy accept;\n"
        '\t\tip saddr 192.168.100.0/24 oifname != "ogstun" masquerade\n'
        "\t}\n"
        "}\n"
    )
    assert snd_check.nat_subnets(ruleset) == {"192.168.100.0/24"}
    assert snd_check.nat_subnets("") == set()


def test_check(monkeypatch):
    # phones: 2 UEs (log lines tagged with the IMSI), the second got an IP outside its pool.
    # voice: 1 UE (untagged lines), ims without NAT, but the internet answers = not isolated.
    # MongoDB has one subscriber too many.
    internet = {"name": "internet", "subnet": "192.168.100.0/24", "gateway": "192.168.100.1", "nat": True}
    ims = {"name": "ims", "subnet": "192.168.101.0/24", "gateway": "192.168.101.1", "nat": False}
    ues = [{"imsi": imsi, "group": group, "sst": 1, "sd": None, "dnns": [dnn]} for imsi, group, dnn in [
        ("001010000000001", "phones", internet), ("001010000000002", "phones", internet),
        ("001010000000003", "voice", ims)]]
    ips = {"001010000000001": "192.168.100.2", "001010000000002": "10.45.0.2", "001010000000003": "192.168.101.2"}
    logs = {
        "snd-gnb": "NG Setup procedure is successful",
        "snd-ue@phones": "[001010000000001|nas] Initial Registration is successful\n"
                         "[001010000000002|nas] Initial Registration is successful",
        "snd-ue@voice": "[nas] Initial Registration is successful",
    }
    events = []

    class FakePing:  # every ping gets replies
        def __init__(self, ns, host):
            events.append("start")

        returncode = 0
        def poll(self): return self.returncode
        def communicate(self, **kw):
            events.append("wait")
            return "3 packets transmitted, 3 received, 0% packet loss", ""

    def run(*cmd):
        if cmd[:3] == ("ip", "netns", "list"):
            return 0, "\n".join(f"ueransim-{ue['imsi']}-{ue['dnns'][0]['name']}-psi1" for ue in ues)
        if "addr" in cmd:
            return 0, f"5: uesimtun0    inet {ips[cmd[3].split('-')[1]]}/24 scope global uesimtun0"
        if cmd[0] == "mongosh":
            return 0, json.dumps([*ips, "001010000000099"])
        return 0, ""

    monkeypatch.setattr(snd_check, "start_ping", FakePing)
    monkeypatch.setattr(snd_check, "run", run)
    monkeypatch.setattr(snd_check, "journal", lambda unit: logs.get(unit, ""))

    peer_calls = []
    monkeypatch.setattr(snd_check, "check_peers", lambda expected: peer_calls.append(expected) or [])

    results = {(c["name"], c["target"]): c["passed"] for c in snd_check.check({"nfs": [], "gnbs": ["gnb1"], "ues": ues}, timeout=1)}

    assert results[("subscribers", None)] is False  # 001010000000099 is not in the spec
    assert results[("gnb_connected", "gnb1")] is True
    assert all(results[("ue_registered", imsi)] for imsi in ips)  # tagged and untagged lines
    assert results[("pdu_session", "001010000000001/internet")] is True
    assert results[("pdu_session", "001010000000002/internet")] is False  # IP outside the pool
    assert results[("ping", "001010000000001/internet")] is True
    assert results[("isolated", "001010000000003/ims")] is False  # internet reachable without NAT
    # all pings start before the first one is waited for (one by one would time out get_checks)
    assert events == ["start"] * 4 + ["wait"] * 4
    assert len(peer_calls) == 1

    # on 3 VMs each VM runs only its own part
    names = lambda roles: {c["name"] for c in snd_check.check({"nfs": [], "gnbs": ["gnb1"], "ues": ues}, 0, roles)}
    assert names(["core"]) == {"subscribers", "forwarding", "nat", "vm_internet", "slice"}
    assert names(["gnb"]) == {"gnb_connected"}
    assert names(["ue"]) == {"ue_registered", "pdu_session", "ping", "isolated"}


def test_peer_probes_use_live_addresses_and_namespaces(monkeypatch):
    dnn = dict(name='internet', subnet='192.168.100.0/24')
    expected = dict(ues=[dict(imsi=f'ue{i}', dnns=[dnn]) for i in range(3)])
    monkeypatch.setattr(snd_check, 'namespace_for', lambda imsi, dnn, **kw: f'ns-{imsi}')
    monkeypatch.setattr(snd_check, 'tun_ip', lambda ns, **kw: {'ns-ue0': '192.168.100.17', 'ns-ue1': '192.168.100.42',
                                                      'ns-ue2': '192.168.100.99'}[ns])
    sent = []
    class Ping:
        def __init__(self, namespace, address):
            sent.append((namespace, address))
        returncode = 0
        def communicate(self, **kw): return "3 packets transmitted, 3 received, 0% packet loss", ""
        def poll(self): return 0
    monkeypatch.setattr(snd_check, 'start_ping', Ping)
    results = snd_check.check_peers(expected)
    assert sent == [('ns-ue0', '192.168.100.42'), ('ns-ue1', '192.168.100.99'), ('ns-ue2', '192.168.100.17')]
    assert all(c['passed'] for c in results)
    assert len([c for c in results if c['name'] == 'ue_peer_ping']) == 3


def test_peer_missing_duplicate_and_budget_coverage_fail(monkeypatch):
    dnn = dict(name='ims', subnet='192.168.100.0/24')
    expected = dict(ues=[dict(imsi=f'ue{i}', dnns=[dnn]) for i in range(3)])
    monkeypatch.setattr(snd_check, 'namespace_for', lambda imsi, dnn, **kw: imsi)
    monkeypatch.setattr(snd_check, 'tun_ip', lambda ns, **kw: None if ns == 'ue2' else '192.168.100.17')
    results = snd_check.check_peers(expected)
    assert any(c['name'] == 'ue_address_unique' and not c['passed'] for c in results)
    assert any(c['name'] == 'ue_peer_session' and not c['passed'] for c in results)
    assert not next(c for c in results if c['name'] == 'ue_peer_coverage')['passed']
    assert all(not c['passed'] for c in results if c['name'] == 'ue_peer_ping')


def test_peer_single_ue_is_not_a_fake_ping(monkeypatch):
    expected = dict(ues=[dict(imsi='ue1', dnns=[dict(name='ims', subnet='192.168.100.0/24')])])
    monkeypatch.setattr(snd_check, 'namespace_for', lambda *args, **kw: 'ns1')
    monkeypatch.setattr(snd_check, 'tun_ip', lambda *args, **kw: '192.168.100.23')
    results = snd_check.check_peers(expected)
    assert len(results) == 1 and results[0]['passed']
    assert results[0]['detail'].startswith('not applicable: one expected UE;')
    assert results[0]['coverage']['expected_probes'] == 0



def test_peer_limits_and_failed_ping_are_explicit(monkeypatch):
    expected = dict(ues=[dict(imsi=f'ue{i}', dnns=[dict(name='internet', subnet='192.168.100.0/24')]) for i in range(3)])
    monkeypatch.setattr(snd_check, 'namespace_for', lambda imsi, dnn, **kw: imsi)
    monkeypatch.setattr(snd_check, 'tun_ip', lambda ns, **kw: f'192.168.100.{int(ns[-1])+10}')
    class Ping:
        returncode = 1
        def communicate(self, **kw): return "3 packets transmitted, 0 received, 100% packet loss", ""
        def poll(self): return 1
    monkeypatch.setattr(snd_check, 'start_ping', lambda *args, **kw: Ping())
    results = snd_check.check_peers(expected, max_probes=2)
    assert next(c for c in results if c['name'] == 'ue_peer_coverage')['passed']
    assert all(not c['passed'] for c in results if c['name'] == 'ue_peer_ping')
    assert len([c for c in results if c['name'] == 'ue_peer_ping']) == 2
