# Testbed Operations, Runtime Verification, and Official Troubleshooting Guide

## Pinned Testbed Environment and Open5GS systemd Services
All SND deployments target the pinned testbed software versions:
- **OS**: Ubuntu 24.04 LTS (`noble`)
- **Database**: MongoDB 8.0 (`mongod.service`, database `open5gs`)
- **5G SA Core**: Open5GS 2.8.0 (`profile: "open5gs-5g-sa"`) managed via `systemd` services: `open5gs-nrfd`, `open5gs-scpd`, `open5gs-amfd`, `open5gs-smfd`, `open5gs-upfd`, `open5gs-ausfd`, `open5gs-udmd`, `open5gs-udrd`, `open5gs-pcfd`, `open5gs-nssfd`, `open5gs-bsfd`.
- **5G RAN & UE Simulator**: UERANSIM v3.3.0 (`type: "ueransim"`, binaries `nr-gnb`, `nr-ue`, `nr-cli`, `nr-binder`).
- **Generated Configuration Paths on the VM**:
  - Open5GS Core configs: `/etc/open5gs/amf.yaml`, `/etc/open5gs/nrf.yaml`, `/etc/open5gs/nssf.yaml`, `/etc/open5gs/smf.yaml`, `/etc/open5gs/upf.yaml`.
  - TUN interfaces (`systemd-networkd`): `/etc/systemd/network/99-open5gs.netdev` and `.network` (for `ogstun`), and `/etc/systemd/network/99-open5gs-ogstun2.netdev` and `.network` (for `ogstun2`).
  - UERANSIM configs: `/etc/ueransim/gnb.yaml` and `/etc/ueransim/ue-<group_id>.yaml` (one file per `ue_group`).

Confirm all Open5GS 5G SA services are active and inspect logs in `/var/log/open5gs/*.log` or via `journalctl`:
```bash
systemctl is-active open5gs-nrfd open5gs-scpd open5gs-amfd open5gs-smfd open5gs-upfd open5gs-ausfd open5gs-udmd open5gs-udrd open5gs-pcfd open5gs-nssfd open5gs-bsfd
journalctl -u open5gs-amfd.service --since today -f
```

## Runtime Verification Checks
A deployed 5G SA network is verified at runtime using four protocol checks:
- **gNB NGAP Setup Check**: Inspect `/var/log/open5gs/amf.log` and `nr-cli <gnb-node> --exec "amf-list"` to confirm SCTP/NGAP association (`NG Setup Response`) between each gNB and the AMF on port `38412`.
- **UE Registration and Slice Check**: Inspect `nr-cli imsi-<supi> --exec "status"` and `/var/log/open5gs/amf.log` to confirm `RM-REGISTERED` and `CM-CONNECTED` state after 5G-AKA authentication. In `amf.log`, a slice without `sd` (`null`) is logged as `S_NSSAI[SST:1 SD:0xffffff]`, while a slice with `sd: "000001"` is logged as `S_NSSAI[SST:2 SD:0x1]`.
- **PDU Session Establishment Check**: Inspect `nr-cli imsi-<supi> --exec "ps-list"`, `/var/log/open5gs/smf.log`, and `ip addr show uesimtun0` to verify `PS-ACTIVE` state and IPv4 address allocation from the DNN subnet.
- **End-to-End Data Plane Connectivity Check (`ping`)**: Execute ping inside the UE network namespace (`sudo ip netns exec ueransim-<imsi>-<dnn>-psi1 ping -c 3 8.8.8.8`) to verify GTP-U encapsulation over N3, decapsulation on `ogstun`, and NAT forwarding. When multiple `nr-ue` processes (`ue_groups`) run simultaneously on the same VM, the second group's tunnel interface is named `uesimtun1` instead of `uesimtun0`, so run `ping` inside the namespace without forcing `-I uesimtun0`.

## gNB Connection Issues (`NGAP` / `SCTP` Port 38412) and UE Authentication Failures
- **No NGAP/SCTP Connection**: 3GPP defines SCTP (`port 38412`) as the transport protocol for N2 (NGAP) traffic. Verify `amfConfigs.address` in `gnb.yaml` matches `amf.ngap.server.address` in `/etc/open5gs/amf.yaml`, and no firewall blocks SCTP port `38412`.
- **gNB Disconnects After AMF Restart (`Association terminated for AMF`)**: Whenever `open5gs-amfd` is restarted, `nr-gnb` logs `Association terminated for AMF` and never reconnects automatically (`AMF selection ... failed`, causing UE registration timeouts). Always restart `nr-gnb` after any `open5gs-amfd` restart.
- **NGAP Connection Rejected by AMF**: Caused by a mismatch between `gnb.yaml` and `/etc/open5gs/amf.yaml`:
  1. `mcc` / `mnc` in `gnb.yaml` does not match `guami`, `tai`, and `plmn_support` in `amf.yaml`.
  2. `tac` in `gnb.yaml` does not match `amf.tai.tac` in `amf.yaml`.
  3. Supported `slices` (`sst` / `sd`) in `gnb.yaml` do not match `amf.plmn_support.s_nssai` in `amf.yaml`. Note that in `NetworkSpec` v2.0, `amf.yaml`, and `nssf.yaml`, `sd` is written as a 6-digit hex string without prefix (`"000001"`), whereas UERANSIM `gnb.yaml` and `ue.yaml` require the `0x` prefix (`sd: 0x000001`).
- **UE Registration / Authentication Failure (`Cannot find IMSI in DB` or `MAC failure`)**:
  1. If `supi` (`imsi-<15 digits>`) in `ue.yaml` is missing from MongoDB (`open5gs.subscribers`), UDM/AUSF rejects registration. Note: Ubuntu PPA packages do not install `open5gs-dbctl` in `/usr/bin`; provision subscribers via `mongosh open5gs`.
  2. If `key` (`K`), `op` (`OPc`), or `opType` (`OPC`) in `ue.yaml` does not match the subscriber's `security.k` and `security.opc` in MongoDB, authentication fails with `MAC failure`.
  3. If the UE requests a `slice` (`sst`/`sd`) or `apn` (DNN) not provisioned in MongoDB or missing from `smf.yaml` / `upf.yaml`, PDU session establishment is rejected.

## Single-VM Data Plane Failure (Martian Packet on `ogstun` vs. `uesimtun0`) and Official Fix
If the UE registers and establishes a PDU session (`uesimtun0` gets an IP such as `10.45.0.2`), but `ping -I uesimtun0 8.8.8.8` fails on a single-VM deployment:
1. **Verify IPv4 Forwarding and NAT on the UPF Host**:
   Confirm `sysctl net.ipv4.ip_forward=1` and `iptables -t nat -A POSTROUTING -s 10.45.0.0/16 ! -o ogstun -j MASQUERADE` are active.
2. **Martian Packet Drop When `nr-ue` and UPF (`ogstun`) Share the Same Host**:
   When UERANSIM (`nr-ue`) runs on the same VM as the Open5GS UPF (`ogstun`) in the default root network namespace, the UE IP (`10.45.0.2`) is assigned locally to `uesimtun0`. When the UPF decapsulates uplink GTP-U packets onto `ogstun`, the Linux kernel sees a packet arriving on `ogstun` whose source IP (`10.45.0.2`) belongs to a local interface (`uesimtun0`) on the host itself and drops it as a **martian packet** (`IPv4: martian source 8.8.8.8 from 10.45.0.2, on dev ogstun`).
   **Official Fix in SND**:
   - **Enable `useNamespace: true` in UERANSIM v3.3.0 `ue.yaml`**: The SND Config Generator automatically sets `useNamespace: true` in `/etc/ueransim/ue-<group>.yaml` (note: `use_namespace` is not a field in `UeGroupSpec`), placing each UE's `uesimtun0` inside an isolated Linux network namespace (`ueransim-<imsi>-<dnn>-psi*`). Because `useNamespace: true` is always enabled, the Open5GS Core, the gNB, and all UEs run together on a single VM (`vm-1`) without colliding with the host routing table.
