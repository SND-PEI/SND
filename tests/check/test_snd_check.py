import json
import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).parents[2] / "infrastructure/ansible/roles/check/files/snd_check.py"
spec = importlib.util.spec_from_file_location("snd_check", SCRIPT)
snd_check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(snd_check)


def test_check(monkeypatch):
    # phones: 2 UEs (log lines tagged with the IMSI), the second was rejected and has an IP outside its pool.
    # voice: 1 UE (untagged lines), ims without NAT, but the internet answers = not isolated.
    # MongoDB has one subscriber too many. gnb2 did not connect.
    internet = {"name": "internet", "subnet": "192.168.100.0/24", "gateway": "192.168.100.1", "nat": True, "sst": 1, "sd": None}
    ims = {"name": "ims", "subnet": "192.168.101.0/24", "gateway": "192.168.101.1", "nat": False, "sst": 2, "sd": "000001"}
    ues = [{"imsi": imsi, "group": group, "dnns": dnns} for imsi, group, dnns in [
        ("001010000000001", "phones", [internet]), ("001010000000002", "phones", [internet]),
        ("001010000000003", "voice", [ims])]]
    ips = {"001010000000001": "192.168.100.2", "001010000000002": "10.45.0.2", "001010000000003": "192.168.101.2"}
    logs = {
        "snd-gnb@gnb1": "NG Setup procedure is successful",
        "snd-gnb@gnb2": "NG Setup procedure has failed",
        "snd-ue@phones": "[001010000000001|nas] Initial Registration is successful\n"
                         "[001010000000002|nas] Initial Registration failed",
        "snd-ue@voice": "[nas] Initial Registration is successful",
        "open5gs-amfd": "SUPI[imsi-001010000000001] DNN[internet] LBO[0] S_NSSAI[SST:1 SD:0xffffff]\n"
                        "SUPI[imsi-001010000000002] DNN[internet] LBO[0] S_NSSAI[SST:2 SD:0x1]\n"
                        "SUPI[imsi-001010000000003] DNN[ims] LBO[0] S_NSSAI[SST:2 SD:0x1]",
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

    results = {(c["name"], c["target"]): c["passed"] for c in snd_check.check({"nfs": ["amf"], "gnbs": ["gnb1", "gnb2"], "ues": ues}, timeout=1)}

    assert results[("subscribers", None)] is False  # 001010000000099 is not in the spec
    assert results[("gnb_connected", "gnb1")] is True
    assert results[("gnb_connected", "gnb2")] is False
    assert results[("ue_registered", "001010000000001")] is True  # tagged line
    assert results[("ue_registered", "001010000000002")] is False  # the other UE's success is not its own
    assert results[("ue_registered", "001010000000003")] is True  # untagged line
    assert results[("pdu_session", "001010000000001/internet")] is True
    assert results[("pdu_session", "001010000000002/internet")] is False  # IP outside the pool
    assert results[("ping", "001010000000001/internet")] is True
    assert results[("isolated", "001010000000003/ims")] is False  # internet reachable without NAT
    assert results[("slice", "001010000000001/internet")] is True
    assert results[("slice", "001010000000002/internet")] is False  # connected on another slice
    assert results[("slice", "001010000000003/ims")] is True
    # all pings start before the first one is waited for (one by one would time out get_checks)
    assert events == ["start"] * 4 + ["wait"] * 4
    assert len(peer_calls) == 1

    # on 3 VMs each VM runs only its own part
    names = lambda roles: {c["name"] for c in snd_check.check({"nfs": ["amf"], "gnbs": ["gnb1"], "ues": ues}, 0, roles)}
    assert names(["core"]) == {"nf_running", "subscribers", "forwarding", "nat", "vm_internet", "slice"}
    assert names(["gnb"]) == {"gnb_connected"}
    assert names(["ue"]) == {"ue_registered", "pdu_session", "ping", "isolated"}


def test_ue_address():
    dnn = {"subnet": "192.168.100.0/24", "ranges": ["192.168.100.9-192.168.100.11", "192.168.100.20-192.168.100.20"]}
    good = {last for last in range(1, 30) if not snd_check.wrong_address(f"192.168.100.{last}", {**dnn, "ip": None})}
    assert good == {9, 10, 11, 20}
    fixed = {**dnn, "ip": "192.168.100.5"}
    assert not snd_check.wrong_address("192.168.100.5", fixed)
    assert snd_check.wrong_address("192.168.100.9", fixed)


def test_delay_and_loss(monkeypatch):
    # as printed by `tc -j qdisc show` on the VM; b kept the values of an earlier deploy, c lost its own
    netem = json.dumps([{"kind": "netem", "options": {"limit": 100000, "delay": {"delay": 0.08}, "loss-random": {"loss": 0.005}}}])
    qdiscs = {"tun-a": netem, "tun-b": netem, "tun-c": '[{"kind":"fq_codel","options":{}}]', "tun-d": "[]"}
    wanted = {"a": (80, 0.5), "b": (None, None), "c": (None, 5), "d": (None, None)}
    dnns = [{"name": n, "nat": False, "sst": 1, "sd": None, "tun": f"tun-{n}", "delay_ms": delay, "loss_percent": loss}
            for n, (delay, loss) in wanted.items()]
    monkeypatch.setattr(snd_check, "run", lambda *cmd: (0, qdiscs[cmd[-1]] if cmd[0] == "tc" else ""))
    monkeypatch.setattr(snd_check, "journal", lambda unit: "")
    results = snd_check.check({"nfs": ["amf"], "ues": [{"imsi": "1", "group": "g", "dnns": dnns}]}, 0, ["core"])
    assert {c["target"]: c["passed"] for c in results if c["name"] == "delay_loss"} == {"a": True, "b": False, "c": False}


def test_speed_limit(monkeypatch):
    # UE a stays under both limits (a bit over is normal), b's uplink is not limited, c can't be measured
    ue = {"downlink_mbps": 10, "uplink_mbps": 2}
    speeds = {("a", True): 12.0, ("a", False): 1.9, ("b", True): 9.0, ("b", False): 4.0, ("c", True): 9.0, ("c", False): None}
    monkeypatch.setattr(snd_check, "run", lambda *cmd: (0, "8.8.8.8 via 10.0.0.1 dev eth0 src 10.0.0.2 uid 0"))
    monkeypatch.setattr(snd_check, "measure_speed", lambda ns, host, port, downlink, mbps: speeds[ns, downlink])
    results = snd_check.check_speed([(ns, ns, ue) for ns in "abc"])
    assert {target: passed for target, passed, _ in results} == {"a": True, "b": False, "c": False}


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


def test_journal_reads_only_the_current_run(monkeypatch):
    runs = {"old": "NG Setup procedure is successful", "now": "NG Setup procedure has failed"}

    def run(*cmd):
        if cmd[0] == "systemctl":
            return 0, "now\n"
        return 0, "\n".join(line for inv, line in runs.items() if f"_SYSTEMD_INVOCATION_ID={inv}" in cmd or "-u" in cmd)
    monkeypatch.setattr(snd_check, "run", run)

    assert snd_check.journal("snd-gnb@gnb1") == runs["now"]


def test_slice_is_checked_per_connection(monkeypatch):
    # one UE on two slices, with an AMF that isn't the main one; the core put its last connection on the wrong slice
    dnn = lambda name, sst, sd: {"name": name, "nat": False, "sst": sst, "sd": sd}
    dnns = [dnn("a", 1, None), dnn("b", 2, "00000A"), dnn("c", 2, "00000A")]
    log = "".join(f"SUPI[imsi-1] DNN[{name}] LBO[0] S_NSSAI[{s}]\n"
                  for name, s in (("a", "SST:1 SD:0xffffff"), ("b", "SST:2 SD:0xa"), ("c", "SST:1 SD:0xffffff")))
    monkeypatch.setattr(snd_check, "run", lambda *cmd: (0, ""))
    monkeypatch.setattr(snd_check, "journal", lambda unit: log if unit == "snd-amf@b" else "")
    results = snd_check.check({"nfs": ["amf:b"], "ues": [{"imsi": "1", "group": "g", "dnns": dnns}]}, 0, ["core"])
    assert {c["target"]: c["passed"] for c in results if c["name"] == "slice"} == {"1/a": True, "1/b": True, "1/c": False}


def test_encryption_of_each_ue(monkeypatch):
    # UE 1 registered twice (the last one counts), UE 2 ended up without encryption, UE 3 never got that far
    log = ("[1|nas] Selected integrity[2] ciphering[0]\n[1|nas] Selected integrity[3] ciphering[2]\n"
           "[2|nas] Selected integrity[3] ciphering[0]\n")
    monkeypatch.setattr(snd_check, "journal", lambda unit: log)
    monkeypatch.setattr(snd_check, "check_peers", lambda expected: [])
    ues = [{"imsi": imsi, "group": "g", "dnns": []} for imsi in "123"]
    results = snd_check.check({"nas_security": {"integrity": "NIA3", "ciphering": "NEA2"}, "ues": ues}, 0, ["ue"])
    assert {c["target"]: c["passed"] for c in results if c["name"] == "nas_security"} == {"1": True, "2": False, "3": False}


def test_refused_ues(monkeypatch):
    # 1 was refused, 2 was refused and then got in, 3 never got an answer
    log = ("[1|nas] Initial Registration failed [PLMN_NOT_ALLOWED]\n[2|nas] Initial Registration failed [PLMN_NOT_ALLOWED]\n[2|nas] Initial Registration is successful\n")
    monkeypatch.setattr(snd_check, "journal", lambda unit: log)
    monkeypatch.setattr(snd_check, "check_peers", lambda expected: [])
    ues = [{"imsi": imsi, "group": "g", "refused": True, "dnns": []} for imsi in "123"]
    results = snd_check.check({"ues": ues}, 0, ["ue"])
    assert [(c["name"], c["target"], c["passed"]) for c in results] == [
        ("ue_refused", "1", True), ("ue_refused", "2", False), ("ue_refused", "3", False)]


def test_t3512_is_only_checked_while_it_runs(monkeypatch):
    # as printed by nr-cli: the UE's timer runs once; checks run again hours later must not call it a fault
    def passed(timers, minutes_up):
        monkeypatch.setattr(snd_check, "run", lambda *cmd: (0, timers))
        monkeypatch.setattr(snd_check, "running_for", lambda unit: minutes_up * 60)
        monkeypatch.setattr(snd_check, "journal", lambda unit: "")
        monkeypatch.setattr(snd_check, "check_peers", lambda expected: [])
        results = snd_check.check({"t3512_seconds": 600, "ues": [{"imsi": "1", "group": "g", "dnns": []}]}, 0, ["ue"])
        return [c["passed"] for c in results if c["name"] == "t3512"]
    assert passed("T3511: .\nT3512: rem[526] int[600]\n", 1) == [True]
    assert passed("T3511: .\nT3512: rem[526] int[540]\n", 1) == [False]
    assert passed("T3511: .\nT3512: .\n", 1) == [False]
    assert passed("T3511: .\nT3512: .\n", 11) == []


def test_rules_between_dnns(monkeypatch):
    answers = {("ns-a", "ip-b"): (True, [1], "loss 0%"), ("ns-b", "ip-a"): (False, [1], "loss 100%")}
    monkeypatch.setattr(snd_check, "tun_ip", lambda ns: ns.replace("ns", "ip"))
    monkeypatch.setattr(snd_check, "start_ping", lambda ns, host, **_: (ns, host))
    monkeypatch.setattr(snd_check, "finish_ping", lambda probe: answers[probe])
    sessions = [("1/a", {"name": "a"}, "ns-a"), ("2/b", {"name": "b"}, "ns-b")]

    def passed(allowed):
        return {r["target"]: r["passed"] for r in snd_check.check_dnn_rules([{"dnns": ["a", "b"], "allowed": allowed}], sessions)}
    assert passed(True) == {"a->b": True, "b->a": False}
    assert passed(False) == {"a->b": False, "b->a": True}
    answers["ns-b", "ip-a"] = (False, [], "unavailable")  # a ping that couldn't run proves nothing
    assert passed(False)["b->a"] is False


def test_connections_on_the_right_program(monkeypatch):
    # two UEs; ims should be on the UPF "a", but the second UE's connection landed on the main one
    smf = "".join(f"UE SUPI[imsi-{i}] DNN[{d}] IPv4[10.{n}.0.{i}] IPv6[]\n" for i in (1, 2) for n, d in ((1, "internet"), (2, "ims")))
    upf = lambda *sessions: "".join(f"UE F-SEID[UP:0x1 CP:0x1] APN[{d}] PDN-Type[1] IPv4[{ip}] IPv6[]\n" for d, ip in sessions)
    logs = {"open5gs-smfd": smf, "open5gs-upfd": upf(("internet", "10.1.0.1"), ("internet", "10.1.0.2"), ("ims", "10.2.0.2")),
            "snd-upf@a": upf(("ims", "10.2.0.1"))}
    monkeypatch.setattr(snd_check, "journal", lambda unit: logs[unit])
    dnns = [{"name": "internet", "programs": ["amf", "smf", "upf"]}, {"name": "ims", "programs": ["amf", "smf", "upf:a"]}]
    expected = {"nfs": ["upf", "upf:a", "smf", "amf"], "ues": [{"imsi": i, "dnns": dnns} for i in ("1", "2")]}

    results = snd_check.check_programs(expected, snd_check.Waiter(0))
    # nothing about the AMF and the SMF: there is only one of each
    assert [(r["name"], r["target"], r["passed"]) for r in results] == [
        ("upf", "1/internet", True), ("upf", "1/ims", True), ("upf", "2/internet", True), ("upf", "2/ims", False)]
    assert results[3]["detail"] == "upf instead of upf:a"
