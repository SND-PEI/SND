# UERANSIM v3.3.0 — Official 5G RAN (gNB) and UE Configuration & Usage Reference

## UERANSIM Architecture and Command Line Syntax (`nr-gnb`, `nr-ue`, `nr-cli`)
UERANSIM v3.3.0 simulates 5G NR base stations (`nr-gnb`) and 5G User Equipment (`nr-ue`):
- **`nr-gnb`** connects to the Open5GS AMF over the **N2 (NGAP/SCTP, port `38412`)** interface and to the Open5GS UPF over the **N3 (GTP-U/UDP, port `2152`)** interface.
- **`nr-ue`** connects to `nr-gnb` over the simulated **RLS (Radio Link Simulation, UDP port `4997`)** interface, executes NAS registration with the AMF/AUSF/UDM, and establishes IPv4 PDU sessions through the SMF/UPF.

Command syntax to launch gNB and UEs:
```bash
# Start a gNB with its configuration file
./nr-gnb -c ../config/open5gs-gnb.yaml

# Start 1 UE or N sequential UEs (-n increments the IMSI by 1 for each UE)
./nr-ue -c ../config/open5gs-ue.yaml
./nr-ue -c ../config/open5gs-ue.yaml -n 10 -i imsi-999700000000001
```
Inspect live gNB and UE state using `nr-cli`:
```bash
./nr-cli --dump
./nr-cli UERANSIM-gnb-999-70-1 --exec "status"
./nr-cli UERANSIM-gnb-999-70-1 --exec "amf-list"
./nr-cli imsi-999700000000001 --exec "status"
./nr-cli imsi-999700000000001 --exec "ps-list"
```

## gNodeB (`gnbs` / `gnb.yaml`) Official Configuration and Template
To create a 5G SA network with 1 gNB (`gnbs`), the simulated base station (`GnbSpec` in `NetworkSpec` v2.0, rendered to `/etc/ueransim/gnb.yaml`) runs on the single VM (`vm-1`) alongside the Open5GS Core, connects to the AMF over local NGAP (`127.0.0.5:38412`), and requires the following official UERANSIM parameters:
- **`mcc` / `mnc`**: Mobile Country Code (`'999'` or `'001'`) and Mobile Network Code (`'70'` or `'01'`). Must match `/etc/open5gs/amf.yaml`.
- **`nci`**: 36-bit NR Cell Identity in hexadecimal (e.g., `'0x000000010'` for `gnb-1`). **`idLength`** specifies the gNB ID bit length (`22` to `32`, default `32`).
- **`tac`**: Tracking Area Code integer (default `1`). Must match `amf.tai.tac` in `/etc/open5gs/amf.yaml`.
- **`linkIp` / `ngapIp` / `gtpIp`**: Local loopback IP address (`127.0.0.1`) for Radio Link Simulation (`4997`), N2 NGAP (`38412`), and N3 GTP-U (`2152`) on the single VM.
- **`amfConfigs`**: List of AMF `{ address, port }` endpoints (`127.0.0.5`, port `38412`).
- **`slices`**: List of supported `S-NSSAI` entries (`sst: 1` for eMBB slice, optional `sd`). Must match `amf.plmn_support.s_nssai`.

Official `open5gs-gnb.yaml` template:
```yaml
mcc: '999'
mnc: '70'
nci: '0x000000010'
idLength: 32
tac: 1
linkIp: 127.0.0.1
ngapIp: 127.0.0.1
gtpIp: 127.0.0.1
amfConfigs:
  - address: 127.0.0.5
    port: 38412
slices:
  - sst: 1
ignoreStreamIds: true
```

## UE Groups (`ue_groups` / `ue.yaml`) Official Configuration and Template
Instead of listing individual subscribers, `NetworkSpec` v2.0 groups UEs (`1 UE` or `N` UEs) that share the same slice under `ue_groups` (`UeGroupSpec` with `id`, `count`, `vm_id`, and `dnn_names`). All `dnn_names` in one `ue_group` must belong to the same slice; for multi-slice networks, define one `ue_group` per slice. Each UE configuration file (`open5gs-ue.yaml`) contains:
- **`supi`**: Subscriber Permanent Identifier in the format `'imsi-<15 digits>'` (e.g., `'imsi-999700000000001'`). Must start with `<mcc><mnc>` and exist in Open5GS MongoDB.
- **`mcc` / `mnc`**: Home PLMN (`'999'` / `'70'`), consistent with `supi`.
- **`key` / `op` / `opType` / `amf`**: Permanent key `key` (`'465B5CE8B199B49FAA5F0A2EE238A6BC'`), operator code `op` (`'E8ED289DEBA952E4283B54E88E6183CA'`), `opType: 'OPC'`, and `amf: '8000'`. Must match the subscriber record in MongoDB.
- **`gnbSearchList`**: List of gNB `linkIp` addresses (e.g., `['127.0.0.1']`).
- **`sessions`**: Initial PDU sessions requested upon registration (`type: 'IPv4'`, `apn: 'internet'`, and `slice: { sst: 1 }`).
- **`configured-nssai` and `default-nssai`**: S-NSSAI list configured for the UE.
- **`tunNetmask` and `useNamespace`**: Netmask for `uesimtun0` (`'255.255.255.0'`) and namespace isolation (`useNamespace: true`).

Official `open5gs-ue.yaml` template:
```yaml
supi: 'imsi-999700000000001'
mcc: '999'
mnc: '70'
key: '465B5CE8B199B49FAA5F0A2EE238A6BC'
op: 'E8ED289DEBA952E4283B54E88E6183CA'
opType: 'OPC'
amf: '8000'
imei: '356938035643803'
imeiSv: '4370816125816151'
tunNetmask: '255.255.255.0'
useNamespace: true
nsNamePrefix: 'ueransim'
gnbSearchList:
  - 127.0.0.1
sessions:
  - type: 'IPv4'
    apn: 'internet'
    slice:
      sst: 1
configured-nssai:
  - sst: 1
default-nssai:
  - sst: 1
```

## Network Namespaces (`useNamespace: true`) and Data Plane (`uesimtun0` / `nr-binder`)
When `nr-ue` runs on the same Linux host/VM as the Open5GS UPF (`ogstun`), sharing the root network namespace causes a local routing conflict (the kernel sees uplink packets on `ogstun` with a source IP belonging to local interface `uesimtun0` and drops them as martian packets, causing `ping -I uesimtun0 8.8.8.8` to fail).
In UERANSIM v3.3.0, setting `useNamespace: true` in `ue.yaml` (which the SND Config Generator automatically enables in `/etc/ueransim/ue-<group>.yaml`; `UeGroupSpec` in `NetworkSpec` v2.0 only has `id`, `implementation`, `count`, `vm_id`, and `dnn_names`) isolates each UE's `uesimtun0` inside a dedicated Linux network namespace (`nsNamePrefix: 'ueransim'`), allowing the Core, the single gNB, and all UE groups to run together on a single VM (`vm-1`).
To test data-plane connectivity on the single VM:
- Execute ping inside each UE's isolated namespace: `sudo ip netns exec <ue-namespace> ping -I uesimtun0 -c 3 8.8.8.8`
