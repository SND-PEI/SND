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
./nr-ue -c ../config/open5gs-ue.yaml -n 10 -i imsi-001010000000001
```
Inspect live gNB and UE state using `nr-cli`:
```bash
./nr-cli --dump
./nr-cli UERANSIM-gnb-001-01-1 --exec "status"
./nr-cli UERANSIM-gnb-001-01-1 --exec "amf-list"
./nr-cli imsi-001010000000001 --exec "status"
./nr-cli imsi-001010000000001 --exec "ps-list"
```

## gNodeB (`gnbs` / `gnb.yaml`) Official Configuration and Template
To create a 5G SA network with 1 gNB (`gnbs`), each simulated base station (`GnbSpec` in `NetworkSpec` v2.0, rendered to `gnb-<id>.yaml`, one file and one `nr-gnb` process per gNB) connects to the Open5GS AMF over NGAP (`127.0.0.5:38412` on single-VM or the Core VM IP on multi-VM) and requires the following official UERANSIM parameters:
- **`mcc` / `mnc`**: Mobile Country Code (`'001'` or `'001'`) and Mobile Network Code (`'01'` or `'01'`). Must match `/etc/open5gs/amf.yaml`.
- **`nci`**: 36-bit NR Cell Identity in hexadecimal (e.g., `'0x000000010'` for the first gNB, `'0x000000020'` for the second; it must be unique). **`idLength`** specifies the gNB ID bit length (`22` to `32`, default `32`).
- **`tac`**: Tracking Area Code integer (default `1`). Must match `amf.tai.tac` in `/etc/open5gs/amf.yaml`.
- **`linkIp` / `ngapIp` / `gtpIp`**: Local IP addresses for Radio Link Simulation (`4997`), N2 NGAP (`38412`), and N3 GTP-U (`2152`). Use `127.0.0.1` on a single VM (each extra gNB needs its own loopback address, e.g. `127.0.1.2`), or the RAN VM IP on multi-VM deployments.
- **`amfConfigs`**: List of AMF `{ address, port }` endpoints (port `38412`).
- **`slices`**: List of supported `S-NSSAI` entries (`sst: 1` for eMBB slice, optional `sd`). Must match `amf.plmn_support.s_nssai`.

Official `open5gs-gnb.yaml` template:
```yaml
mcc: '001'
mnc: '01'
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
Instead of listing individual subscribers, `NetworkSpec` v2.0 groups UEs (`1 UE` or `N` UEs) that share a slice and DNN under `ue_groups` (`UeGroupSpec` with `id`, `count`, `vm_id`, and `dnn_names`). Each UE configuration file (`open5gs-ue.yaml`) contains:
- **`supi`**: Subscriber Permanent Identifier in the format `'imsi-<15 digits>'` (e.g., `'imsi-001010000000001'`). Must start with `<mcc><mnc>` and exist in Open5GS MongoDB.
- **`mcc` / `mnc`**: Home PLMN (`'001'` / `'01'`), consistent with `supi`.
- **`key` / `op` / `opType` / `amf`**: Permanent key `key` (`'465B5CE8B199B49FAA5F0A2EE238A6BC'`), operator code `op` (`'E8ED289DEBA952E4283B54E88E6183CA'`), `opType: 'OPC'`, and `amf: '8000'`. Must match the subscriber record in MongoDB.
- **`gnbSearchList`**: List of gNB `linkIp` addresses (e.g., `['127.0.0.1']`).
- **`sessions`**: Initial PDU sessions requested upon registration (`type: 'IPv4'`, `apn: 'internet'`, and `slice: { sst: 1 }`).
- **`configured-nssai` and `default-nssai`**: S-NSSAI list configured for the UE.
- **`tunNetmask` and `useNamespace`**: Netmask for `uesimtun0` (`'255.255.255.0'`) and namespace isolation (`useNamespace: true`).

Official `open5gs-ue.yaml` template:
```yaml
supi: 'imsi-001010000000001'
mcc: '001'
mnc: '01'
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
In UERANSIM v3.3.0, setting `useNamespace: true` in `ue.yaml` (`use_namespace: true` in `UeGroupSpec`) isolates each UE's `uesimtun0` inside a dedicated Linux network namespace (`nsNamePrefix: 'ueransim'`), resolving the single-VM routing conflict cleanly.
To test data-plane connectivity:
- With `useNamespace: false` (separate RAN VM): `ping -I uesimtun0 -c 4 8.8.8.8` or `./nr-binder 10.45.0.2 curl https://example.com`
- With `useNamespace: true` (single VM): `sudo ip netns exec <ue-namespace> ping -I uesimtun0 -c 4 8.8.8.8`
