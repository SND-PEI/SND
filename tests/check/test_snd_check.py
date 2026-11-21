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
