# Open5GS 2.8.0 — 5G Standalone (SA) Core Reference

## Core Profile and Architecture in SND
In SND, the 5G Standalone (5G SA) core network is deployed using **Open5GS 2.8.0** on **Ubuntu 24.04 LTS** with **MongoDB 8.0** for subscriber storage.
In the `NetworkSpec` (`schema_version: "2.0"`), the core is represented as a single complete profile:
- `core.profile`: must always be `"open5gs-5g-sa"`.
- `core.vm_id`: ID of the virtual machine hosting the Open5GS core functions (NRF, SCP, AMF, SMF, UPF, AUSF, UDM, UDR, PCF, NSSF, BSF).
The Planner must never select individual core Network Functions (such as only an AMF or SMF); selecting `"open5gs-5g-sa"` provisions the complete 5G SA core on the target VM.

## PLMN and Tracking Area Code (TAC) in AMF
Open5GS `amf.yaml` requires a global Public Land Mobile Network (`plmn`) identifier and Tracking Area Code (`tac`) across `guami`, `tai`, and `plmn_support`:
- `mcc` (Mobile Country Code): 3-digit string preserving leading zeroes (default testbed value: `"001"`).
- `mnc` (Mobile Network Code): 2-digit or 3-digit string preserving leading zeroes (default testbed value: `"01"`).
- `tac` (Tracking Area Code): 24-bit positive integer between `1` and `16777215` (`0xFFFFFF`). The values `0` and `16777214` (`0xFFFFFE`) are reserved by 3GPP TS 23.003 and rejected. Default testbed value is `1`.
All gNBs and UEs in the network share the same `plmn` and `tac` as the AMF.

## Network Slicing (S-NSSAI) in Open5GS
In Open5GS 2.8.0, network slices are configured under `plmn_support.s_nssai` in `amf.yaml` and matched with `slices` in the gNB and UE session configurations:
- `sst` (Slice/Service Type): integer from `0` to `255`.
  - Standard 3GPP values: `1` for **eMBB** (enhanced Mobile Broadband, default for general data/internet), `2` for **URLLC** (ultra-reliable low-latency communications), `3` for **mMTC** (massive IoT).
- `sd` (Slice Differentiator): optional 6-character hexadecimal string (e.g., `"000001"`).
  - For a standard single-slice eMBB network, `sst` is `1` and `sd` is omitted (`null`).

## Data Network Names (DNN), Subnets, TUN Interfaces, and NAT
In Open5GS 2.8.0, each Data Network Name (`dnn`) defines a user-plane IP pool managed by `smf.yaml` and `upf.yaml`:
- `name`: unique DNN identifier across the plan (for example, `"internet"` for general connectivity or `"ims"` for voice/signaling).
- `subnet`: IPv4 or IPv6 CIDR network address without host bits (for example, `"192.168.100.0/24"` or `"10.45.0.0/16"`). The first usable host address in the subnet (for example, `192.168.100.1`) is automatically derived by the Config Generator as the UPF tunnel gateway.
- `tun` interface mapping: the Config Generator maps the first DNN to `ogstun`, the second DNN to `ogstun2`, the third to `ogstun3`, and so on.
- `nat`: boolean (`true` or `false`).
  - Set `nat: true` for external internet connectivity (such as an `"internet"` DNN), which enables IPv4 forwarding (`net.ipv4.ip_forward=1`) and an `iptables` `MASQUERADE` rule on the DNN subnet.
  - Set `nat: false` for isolated internal networks (such as `"ims"`).
- `slice_id`: every DNN belongs to exactly one slice declared in `slices`.

## Subscriber Provisioning and Credentials
Subscribers are stored in MongoDB and provisioned via `open5gs-dbctl` (from Open5GS tag `v2.8.0`):
- **IMSI format**: 15 digits formed by concatenating `mcc` (3 digits) + `mnc` (2 digits) + sequential 10-digit MSIN starting at `0000000001` (for example, `"001010000000001"` for PLMN `001-01`).
- **Default UERANSIM SIM credentials**:
  - `key` (`K`): `465B5CE8B199B49FAA5F0A2EE238A6BC`
  - `opc` (`OPc`): `E8ED289DEBA952E4283B54E88E6183CA`
- In SND, the Planner does not generate IMSIs or cryptographic keys; it only specifies `ue_groups` with `count` and `dnn_names`, and `worker/config_generator/derive.py` derives the IMSIs and keys deterministically.
