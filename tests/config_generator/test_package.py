import io
import zipfile

from worker.config_generator.package import config_zip


def _open(spec):
    return zipfile.ZipFile(io.BytesIO(config_zip(spec)))


def test_s3_zip_has_configs_and_readme_not_expected(scenario):
    names = _open(scenario("s3")).namelist()
    assert "README.md" in names
    assert "etc/open5gs/amf.yaml" in names
    assert "etc/systemd/network/99-open5gs-ogstun2.netdev" in names
    assert "var/lib/snd/subscribers.json" in names
    assert "var/lib/snd/expected.json" not in names


def test_three_vm_readme_lists_the_placeholders(scenario):
    one_vm = scenario("s4")
    spec = one_vm.model_copy(deep=True)
    spec.gnbs[0].vm_id = "vm-2"
    for group in spec.ue_groups:
        group.vm_id = "vm-3"

    readme = _open(spec).read("README.md").decode()

    assert "PLACEHOLDERS" in readme
    for row in ("| `etc/open5gs/amf.yaml` | `amf.ngap.server` address | 127.0.0.5 | core VM IP |",
                "| `etc/open5gs/upf.yaml` | `upf.gtpu.server` address | 127.0.0.7 | core VM IP |",
                "| `etc/ueransim/gnb-gnb-1.yaml` | `linkIp`, `ngapIp`, `gtpIp` | 127.0.0.1 | gNB VM IP |",
                "| `etc/ueransim/gnb-gnb-1.yaml` | `amfConfigs` address | 127.0.0.5 | core VM IP |",
                "| `etc/ueransim/ue-ues-embb.yaml` | `gnbSearchList` | 127.0.0.1 | gNB VM IP |",
                "| `etc/ueransim/ue-ues-urllc.yaml` | `gnbSearchList` | 127.0.0.1 | gNB VM IP |"):
        assert row in readme
    assert "PLACEHOLDERS" not in _open(one_vm).read("README.md").decode()
