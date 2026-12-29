# SND NetworkSpec v3.0 — Contract Schema and Validation Reference

## Role of NetworkSpec v3.0 in SND
`NetworkSpec` (`schema_version: "3.0"`) is the canonical JSON contract between the Planner, Validators, Config Generator, and Deployment engine.
Every unknown field is rejected (`extra="forbid"`). Legacy v1 fields (`network_functions`, `ues`, `dnn_ids`, `slice_id` inside `ue_groups`, or `id` inside `dnns`) are forbidden.

## Global Fields and Infrastructure (`plmn`, `tac`, `virtual_machines`, `core`)
At the root of `NetworkSpec`:
- `schema_version`: literal `"3.0"`.
- `revision`: positive integer (`>= 1`, default `1`).
- `name`: non-empty string identifying the network plan.
- `plmn` (`PlmnSpec`):
  - `mcc`: 3-digit string (`^[0-9]{3}$`, default `"001"`).
  - `mnc`: 2-digit or 3-digit string (`^[0-9]{2,3}$`, default `"01"`).
- `tac`: valid TAC values in `NetworkSpec` v3.0 are 24-bit integers between `1` and `16777215` (`0xFFFFFF`), excluding the reserved TAC value `0xFFFFFE` (`16777214`) in Open5GS AMF. Default is `1`.
- `virtual_machines` (list of `1` to `3` `VirtualMachineSpec` objects in the schema; the deployment accepts exactly two layouts: one VM running everything (the default), or three VMs with the core, the gNB and all UE groups each on their own VM. Use three VMs only when the user asks for them or asks to separate the core, the gNB and the UEs. Two VMs, more than three, UE groups split across VMs or a VM with nothing on it are refused):
  - Fields: `id` (unique string), `name` (non-empty string), `vcpu_count` (`int > 0`), `memory_mib` (`int > 0`), `disk_mib` (`int > 0`).
  - Fixed MVP template 136 (snd-template-v2), binary MiB units: `vcpu_count: 2`, `memory_mib: 4096`, `disk_mib: 41472`.
- `core` (`CoreSpec`):
  - `profile`: literal `"open5gs-5g-sa"`.
  - `vm_id`: must match an existing `virtual_machines[i].id`.

## Slices and Data Networks (`slices`, `dnns`)
- `slices` (non-empty list of `SliceSpec` objects):
  - `id`: unique slice identifier string (for example, `"embb"`, `"urllc"`, `"mmtc"`).
  - `name`: human-readable name (for example, `"eMBB"`).
  - `sst`: integer between `1` and `255` (`1` for eMBB, `2` for URLLC, `3` for mMTC).
  - `sd`: optional 6-character hexadecimal string (`^[0-9A-Fa-f]{6}$`) or omitted (`null`).
- `dnns` (list of `1` to `15` `DnnSpec` objects):
  - `name`: unique DNN name across the entire plan (for example, `"internet"`, `"ims"`, `"private"`).
  - `subnet`: private RFC1918 IPv4 CIDR network address (prefix <=30) with no host bits set (for example, `"192.168.100.0/24"` or `"10.45.0.0/16"`). Subnets must never overlap across DNNs, even across different slices. They must also not overlap the VM networks `10.255.0.0/16` (ATNoG) and `192.168.122.0/24` (libvirt default), including larger ranges that contain them, because that silently breaks routing on the VM.
  - `nat`: strict boolean (`true` if external internet access via NAT is required; `false` for isolated internal networks).
  - `slice_id`: must reference an existing `slices[i].id`.

## Radio Access and User Equipment (`gnbs`, `ue_groups`)
- `gnbs` (list of `1` to `12` `GnbSpec` objects; more than one only when everything runs on one VM):
  - `id`: unique gNB identifier string (for example, `"gnb-1"`).
  - `implementation`: literal `"ueransim"`.
  - `vm_id`: must reference an existing `virtual_machines[i].id`.
  - `slice_ids`: non-empty list of unique slice IDs referencing existing `slices[i].id`.
  - `tac`: optional TAC of this gNB, same rules as the global `tac`; `null` uses the global one.
  - `plmn`: optional operator of this gNB (`mcc`, `mnc`), same rules as the global `plmn`; `null` uses the global one. The UEs of the groups connected to this gNB get IMSIs of that operator.
- `ue_groups` (non-empty list of `UeGroupSpec` objects):
  - `id`: unique UE group identifier string (for example, `"ue-group-1"` or `"ues"`).
  - `implementation`: literal `"ueransim"`.
  - `count`: strict positive integer (`1..1024`) representing the number of UEs in the group.
  - `vm_id`: must reference an existing `virtual_machines[i].id`.
  - `gnb_id`: ID of the gNB the group connects to. Required when there are several gNBs; optional (`null`) with one. That gNB must serve the group's slice.
  - `dnn_names`: list of `1` to `4` unique DNN names referencing existing `dnns[i].name`. Slice membership is derived through each referenced DNN's `slice_id`.

MVP planning limits: one VM (default) or three VMs (core / gNB / UEs), and up to 12 gNBs on one VM (one gNB on three VMs). All IDs and DNN names match
`^[a-z0-9][a-z0-9-]*$`. DNN names have at most 63 characters, UE group ids
and gNB ids at most 32. Each UE group and the sum of all groups are limited to 1024 UEs.
Each DNN must fit every UE assigned to it: subnet.num_addresses minus three
(network, gateway and broadcast). A /30 fits one UE, a /29 fits five.
Open5GS allows at most 4 DNNs per UE (with 5 the UDR crashes) and 15 DNNs in the
whole network (with 16 the SMF does not start).
