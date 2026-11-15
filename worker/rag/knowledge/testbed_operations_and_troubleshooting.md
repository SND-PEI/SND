# Testbed Operations, Runtime Verification, and Troubleshooting

## Pinned Testbed Software and VM Requirements
The SND testbed runs on KVM virtual machines (Proxmox VE) with the following pinned software versions:
- **Operating System**: Ubuntu 24.04 LTS (`noble`), CPU type `host` (required because MongoDB 8.0 requires AVX instructions).
- **Recommended Single-VM Resources**: 2 vCPU, 4096 MB RAM, 30 GB disk.
- **Subscriber Database**: MongoDB 8.0 (`mongodb-org`).
- **5G SA Core**: Open5GS 2.8.0 (`ppa:open5gs/latest` + `open5gs-dbctl` from tag `v2.8.0`).
- **RAN & UE Simulator**: UERANSIM `v3.3.0`.

## Open5GS Tunnel Interfaces, Forwarding, and Service Order
When configuring user-plane connectivity on the VM:
1. `systemd-networkd` configures the UPF TUN interfaces: the first DNN uses `ogstun` (`/etc/systemd/network/99-open5gs.network`), and additional DNNs create `ogstun2`, `ogstun3`, etc. (`99-open5gs-ogstun2.netdev` and `.network`).
2. Each DNN subnet assigns its first usable IP address (e.g., `192.168.100.1/24` for `192.168.100.0/24`) as the gateway on the corresponding `ogstun` interface.
3. For DNNs with `nat: true`, Linux IPv4 forwarding (`net.ipv4.ip_forward=1`) and an `iptables` `MASQUERADE` rule (`iptables -t nat -A POSTROUTING -s <subnet> ! -o <tun> -j MASQUERADE`) are required.
4. Service restart order: always start or restart `open5gs-nrfd` first, followed by `open5gs-upfd`, `open5gs-smfd`, and `open5gs-amfd`.

## Runtime Verification Checks
A deployed 5G SA network is verified at runtime using four protocol checks:
- **gNB NGAP Setup (`gnb.log`)**: must log `NG Setup procedure is successful`.
- **UE NAS Registration and PDU Session (`ue.log`)**: must log `Initial Registration is successful`, `PDU Session establishment is successful PSI[1]`, and `TUN interface[uesimtun0, <ip>] is up in namespace[ueransim-<imsi>-<dnn>-psi1]`.
- **SMF Session Allocation (`/var/log/open5gs/smf.log`)**: must log `UE SUPI[imsi-<imsi>] DNN[<dnn>] IPv4[<ip>]`.
- **End-to-End Data Plane Connectivity**: executing `sudo ip netns exec ueransim-<imsi>-<dnn>-psi1 ping -I uesimtun0 -c 3 8.8.8.8` must succeed for NAT-enabled DNNs (and pinging the DNN gateway IP must succeed for internal DNNs without NAT).

## Known Operational Issues and Diagnosis Rules
- **Missing `open5gs-dbctl` binary**: the Ubuntu PPA package does not include `open5gs-dbctl`; download it directly from the official Open5GS `v2.8.0` tag.
- **Local routing loop on single-VM deployments**: when `nr-ue` and `open5gs-upfd` run on the same VM, pinging via `uesimtun0` without network namespaces fails because the UE IP is local to the host and loops back into `uesimtun0`. Setting `useNamespace: true` in `ue.yaml` and running `ping` inside `ip netns exec` fixes this.
- **gNB does not reconnect after AMF restart**: if `open5gs-amfd` restarts, `nr-gnb` logs `Association terminated for AMF` and never reconnects (`AMF selection ... failed`, causing UE registration timeout). Always restart `nr-gnb` after any `open5gs-amfd` restart.
- **Initial PLMN selection delay**: when `nr-ue` starts shortly after `nr-gnb`, it may log `PLMN selection failure, no cells in coverage` a few times before registering (~8 seconds). Wait for registration with a timeout instead of a fixed short sleep.
