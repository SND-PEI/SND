# Open5GS 2.8.0 — Official 5G Standalone (SA) Core & YAML Configuration Reference

## 5G SA Service-Based Architecture (SBA) and Default Loopback IP Map (`127.0.0.X`)
Open5GS 2.8.0 implements a 3GPP Release 17 compliant 5G Standalone (SA) Core using a **Service-Based Architecture (SBA)** over HTTP/2 (`port 7777`). Control-plane Network Functions (NFs) register with the NRF and communicate indirectly via the SCP:
- **NRF (NF Repository Function)** — `open5gs-nrfd` (`127.0.0.10:7777`): Service registration and NF discovery for the serving PLMN.
- **SCP (Service Communication Proxy)** — `open5gs-scpd` (`127.0.0.200:7777`): Indirect routing proxy between SBI control-plane NFs.
- **AMF (Access and Mobility Management Function)** — `open5gs-amfd` (SBI `127.0.0.5:7777`, NGAP/SCTP `127.0.0.5:38412`): Terminates N1 (NAS from UE) and N2 (NGAP over SCTP port `38412` from gNBs).
- **SMF (Session Management Function)** — `open5gs-smfd` (SBI `127.0.0.4:7777`, PFCP `127.0.0.4:8805`, GTP-C `127.0.0.4:2123`, GTP-U `127.0.0.4:2152`): Manages PDU sessions, allocates UE IPv4 addresses, and controls the UPF over N4 (PFCP UDP port `8805`).
- **UPF (User Plane Function)** — `open5gs-upfd` (PFCP `127.0.0.7:8805`, GTP-U `127.0.0.7:2152`): Terminates N3 GTP-U tunnels from gNBs (UDP port `2152`) and forwards UE packets to external Data Networks via the `ogstun` TUN interface.
- **AUSF (`127.0.0.11:7777`), UDM (`127.0.0.12:7777`), UDR (`127.0.0.20:7777`)**: Mutual 5G-AKA authentication and subscriber data management backed by MongoDB 8.0 (`127.0.0.1:27017`, database `open5gs`).
- **PCF (`127.0.0.13:7777`), NSSF (`127.0.0.14:7777`), BSF (`127.0.0.15:7777`)**: Policy and charging rules, network slice selection (`nsi`), and PDU session binding.

In an SND plan with extra AMFs, SMFs or UPFs (`amf` on a slice, `smf` and `upf` on a DNN), each one is a service `snd-amf@<name>`, `snd-smf@<name>` or `snd-upf@<name>` with its own `/etc/open5gs/<amf|smf|upf>-<name>.yaml` and address (`127.0.2.x`, `127.0.3.x`, `127.0.4.x`). The AMF finds the right SMF by the slice and DNN in `smf.info`, and the SMF picks the UPF by the `dnn` list of `smf.pfcp.client.upf`.

When the gNB runs on the same VM as the Core, `127.0.0.5` (AMF NGAP) and `127.0.0.7` (UPF GTP-U) can be used directly. When the gNB runs on a separate VM, `amf.ngap.server.address` in `/etc/open5gs/amf.yaml` and `upf.gtpu.server.address` in `/etc/open5gs/upf.yaml` (`amf-<name>.yaml` and `upf-<name>.yaml` if the plan names them) MUST bind to the Core VM's reachable IP address.

## PLMN Identity (`mcc`, `mnc`), Tracking Area Code (`tac`), and Official `amf.yaml` / `nrf.yaml`
In Open5GS, the Public Land Mobile Network (PLMN) identity consists of `mcc` (3 digits, default `"001"`) and `mnc` (2 or 3 digits, default `"01"`). The PLMN and Tracking Area Code (`tac`) configured in `/etc/open5gs/nrf.yaml` and `/etc/open5gs/amf.yaml` (`guami`, `tai`, and `plmn_support`) MUST match the gNB (`gnb.yaml`) and UE (`ue.yaml`) configurations:
- **Valid TAC range**: `tac` is a 24-bit integer in the range `1` to `16777213` (`0x000001` to `0xFFFFFD`).
- **Reserved TAC values**: Per 3GPP TS 38.413 / TS 23.003, `0` (`0x000000`) and `16777214` (`0xFFFFFE`) are reserved to indicate that no TAC is broadcast, and `16777215` (`0xFFFFFF`) is invalid. Never use `0` or `0xFFFFFE` (`16777214`).

Official `/etc/open5gs/nrf.yaml` and `/etc/open5gs/amf.yaml` structure:
```yaml
# /etc/open5gs/nrf.yaml
nrf:
  serving:
    - plmn_id:
        mcc: '001'
        mnc: '01'
  sbi:
    server:
      - address: 127.0.0.10
        port: 7777

# /etc/open5gs/amf.yaml
amf:
  sbi:
    server:
      - address: 127.0.0.5
        port: 7777
    client:
      scp:
        - uri: http://127.0.0.200:7777
  ngap:
    server:
      - address: 127.0.0.5
  guami:
    - plmn_id:
        mcc: '001'
        mnc: '01'
      amf_id:
        region: 2
        set: 1
  tai:
    - plmn_id:
        mcc: '001'
        mnc: '01'
      tac: 1
  plmn_support:
    - plmn_id:
        mcc: '001'
        mnc: '01'
      s_nssai:
        - sst: 1
  security:
    integrity_order : [ NIA2, NIA1, NIA0 ]
    ciphering_order : [ NEA0, NEA1, NEA2 ]
  network_name:
    full: Open5GS
    short: Next
  amf_name: open5gs-amf0
```

## Network Slicing (`S-NSSAI`), `SmfInfo`, and Official `smf.yaml` / `nssf.yaml`
In Open5GS 2.8.0, network slices are configured under `plmn_support.s_nssai` in `amf.yaml`, `nsi` in `nssf.yaml`, and `info` in `smf.yaml`. Each slice is identified by an `S-NSSAI` consisting of:
- **`sst` (Slice/Service Type)**: 8-bit integer (`1` to `255`). Standardized 3GPP values are:
  - `sst: 1` — **eMBB** (Enhanced Mobile Broadband, default for general internet and high-throughput video).
  - `sst: 2` — **URLLC** (Ultra-Reliable Low-Latency Communications, for industrial control and low latency).
  - `sst: 3` — **mIoT / MIoT** (Massive IoT, for high-density sensor telemetry).
- **`sd` (Slice Differentiator)**: Optional 6-digit hexadecimal string (`000001` to `FFFFFE`) used to distinguish multiple slices sharing the same `sst`.

In a 5G SA Core, SMF selection uses `SmfInfo`: the SMF sends its supported `(s_nssai, dnn, tai)` list to the NRF, and the AMF selects the SMF matching the UE's requested slice and DNN:
```yaml
# /etc/open5gs/smf.yaml (Multi-Slice & Multi-DNN Official Structure)
smf:
  sbi:
    server:
      - address: 127.0.0.4
        port: 7777
    client:
      scp:
        - uri: http://127.0.0.200:7777
  pfcp:
    server:
      - address: 127.0.0.4
    client:
      upf:
        - address: 127.0.0.7
  gtpc:
    server:
      - address: 127.0.0.4
  gtpu:
    server:
      - address: 127.0.0.4
  session:
    - subnet: 10.45.0.0/16
      gateway: 10.45.0.1
      dnn: internet
  dns:
    - 8.8.8.8
    - 8.8.4.4
  mtu: 1400
  info:
    - s_nssai:
        - sst: 1
          dnn:
            - internet
        - sst: 3
          sd: 000001
          dnn:
            - iot
      tai:
        - plmn_id:
            mcc: '001'
            mnc: '01'
          tac: 1
```

## Data Network Names (`dnn`), UPF Subnets (`upf.yaml`), `ogstun`, and NAT (`MASQUERADE`)
Each Data Network (`dnn`, e.g., `"internet"`, `"iot"`, `"ims"`) maps to an IPv4 CIDR `subnet` (default `10.45.0.0/16` with gateway `10.45.0.1`) and DNS servers (`8.8.8.8`, `1.1.1.1`). The `session` subnets and gateways configured in `/etc/open5gs/upf.yaml` MUST match `/etc/open5gs/smf.yaml` and must not overlap across different DNNs:
```yaml
# /etc/open5gs/upf.yaml
upf:
  pfcp:
    server:
      - address: 127.0.0.7
  gtpu:
    server:
      - address: 127.0.0.7
  session:
    - subnet: 10.45.0.0/16
      gateway: 10.45.0.1
      dnn: internet
      dev: ogstun
```
To bridge UE traffic from the UPF (`ogstun`) to the external WAN (Internet) when `nat_enabled: true`:
1. Configure the gateway IP on `ogstun` (`sudo ip addr add 10.45.0.1/16 dev ogstun && sudo ip link set ogstun up`).
2. Enable kernel IPv4 forwarding: `sudo sysctl -w net.ipv4.ip_forward=1`.
3. Add the `iptables` NAT `MASQUERADE` rule:
   `sudo iptables -t nat -A POSTROUTING -s 10.45.0.0/16 ! -o ogstun -j MASQUERADE`
   `sudo iptables -I INPUT -i ogstun -j ACCEPT`

## Subscriber Provisioning in MongoDB 8.0 (`open5gs.subscribers`)
5G NR employs mutual authentication between the UE and UDM/AUSF/UDR using subscriber records stored in MongoDB (`mongodb://localhost/open5gs`, collection `subscribers`). Each subscriber document requires:
- **`imsi`**: 15-digit string starting with `<MCC><MNC>` (e.g., `"001010000000001"`), matching `supi: "imsi-001010000000001"` in UERANSIM `ue.yaml`.
- **`security`**: Permanent subscriber key `k` (default `"465B5CE8B199B49FAA5F0A2EE238A6BC"`), operator key `opc` (default `"E8ED289DEBA952E4283B54E88E6183CA"`), and authentication management field `amf: "8000"`.
- **`slice`**: Array of authorized `s_nssai` objects (`sst` and optional `sd`), each listing its authorized `session` Data Network Names (`name: "internet"`, `type: 3` for IPv4, QoS `5qi: 9`, ARP).
