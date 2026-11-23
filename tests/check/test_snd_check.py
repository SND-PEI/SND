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


def test_pings_run_at_the_same_time(monkeypatch):
    # Two UEs (one internet session, one ims session without NAT), everything else up.
    ues = [
        {"imsi": "001010000000001", "group": "phones", "sst": 1, "sd": None,
         "dnns": [{"name": "internet", "subnet": "192.168.100.0/24", "gateway": "192.168.100.1", "nat": True}]},
        {"imsi": "001010000000002", "group": "voice", "sst": 1, "sd": None,
         "dnns": [{"name": "ims", "subnet": "192.168.101.0/24", "gateway": "192.168.101.1", "nat": False}]},
    ]
    expected = {"nfs": [], "gnbs": ["gnb1"], "ues": ues}
    events = []

    class FakePing:
        def __init__(self, ns, host):
            self.ns, self.host = ns, host
            events.append("start")

        def wait(self):
            events.append("wait")
            reachable = self.host != "8.8.8.8" or "internet" in self.ns  # only the NAT DNN reaches the internet
            return 0 if reachable else 1

    def run(*cmd):
        if cmd[:3] == ("ip", "netns", "list"):
            return 0, "ueransim-001010000000001-internet-psi1\nueransim-001010000000002-ims-psi1\n"
        if "addr" in cmd:
            ip = "192.168.100.2" if "internet" in cmd[3] else "192.168.101.2"
            return 0, f"5: uesimtun0    inet {ip}/24 scope global uesimtun0"
        if cmd[0] == "mongosh":
            return 0, '["001010000000001", "001010000000002"]'
        return 0, ""

    monkeypatch.setattr(snd_check, "start_ping", FakePing)
    monkeypatch.setattr(snd_check, "run", run)
    monkeypatch.setattr(snd_check, "journal", lambda unit, since=None:
                        "NG Setup procedure is successful\n[nas] Initial Registration is successful")
    monkeypatch.setattr(snd_check, "started_at", lambda unit: None)

    results = {(c["name"], c["target"]): c["passed"] for c in snd_check.check(expected, timeout=1)}

    # every ping started before the first one is waited for
    assert events == ["start"] * 3 + ["wait"] * 3
    assert results[("ping", "001010000000001/internet")] is True
    assert results[("isolated", "001010000000002/ims")] is True  # gateway answers, internet does not
