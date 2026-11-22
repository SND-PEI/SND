# SND NetworkSpec v2.0 — Contract Schema and Validation Reference

## Role of NetworkSpec v2.0 in SND
`NetworkSpec` (`schema_version: "2.0"`) is the canonical JSON contract between the Planner, Validators, Config Generator, and Deployment engine.
Every unknown field is rejected (`extra="forbid"`). Legacy v1 fields (`network_functions`, `ues`, `dnn_ids`, `slice_id` inside `ue_groups`, or `id` inside `dnns`) are forbidden.

## Global Fields and Infrastructure (`plmn`, `tac`, `virtual_machines`, `core`)
At the root of `NetworkSpec`:
- `schema_version`: literal `"2.0"`.
- `revision`: positive integer (`>= 1`, default `1`).
- `name`: non-empty string identifying the network plan.
- `plmn` (`PlmnSpec`):
  - `mcc`: 3-digit string (`^[0-9]{3}$`, default `"001"`).
  - `mnc`: 2-digit or 3-digit string (`^[0-9]{2,3}$`, default `"01"`).
- `tac`: valid TAC values in `NetworkSpec` v2.0 are 24-bit integers between `1` and `16777215` (`0xFFFFFF`), excluding the reserved TAC value `0xFFFFFE` (`16777214`) in Open5GS AMF. Default is `1`.
- `virtual_machines` (list of `VirtualMachineSpec` objects):
  - Fields: `id` (unique string), `name` (non-empty string), `vcpu_count` (`int > 0`), `memory_mb` (`int > 0`), `disk_gb` (`int > 0`).
  - Standard SND deployment uses a **single VM** (`id: "vm-1"`, `name: "snd-vm"`, `vcpu_count: 2`, `memory_mb: 4096`, `disk_gb: 30`) hosting the Core, the gNB, and all UE groups together.
- `core` (`CoreSpec`):
  - `profile`: literal `"open5gs-5g-sa"`.
  - `vm_id`: must match an existing `virtual_machines[i].id` (`"vm-1"`).

## Slices and Data Networks (`slices`, `dnns`)
- `slices` (non-empty list of `SliceSpec` objects):
  - `id`: unique slice identifier string (for example, `"embb"`, `"urllc"`, `"iot"`).
  - `name`: human-readable name (for example, `"eMBB"`).
  - `sst`: strict integer between `1` and `255` (`0` is invalid; `1` for eMBB, `2` for URLLC, `3` for mIoT/mMTC).
  - `sd`: optional 6-character hexadecimal string (`^[0-9A-Fa-f]{6}$`, e.g., `"000001"`) or omitted (`null`). The value `"FFFFFF"` is reserved and forbidden (use `null` instead). Every `(sst, sd)` combination must be unique across all slices.
- `dnns` (non-empty list of `DnnSpec` objects):
  - `name`: unique lowercase DNN name matching `^[a-z0-9-]+$` across the entire plan (only lowercase letters, digits, and hyphens; e.g., `"internet"`, `"ims"`, `"iot"`).
  - `subnet`: valid private RFC 1918 IPv4 CIDR network address within `10.0.0.0/8`, `172.16.0.0/12`, or `192.168.0.0/16`, with prefix length `<= 30` (`/30` or larger, e.g., `"192.168.100.0/24"`, `"192.168.101.0/24"`, or `"10.45.0.0/16"`) and no host bits set. IPv6 is not supported. Subnets must never overlap across DNNs, even across different slices.
  - `nat`: strict boolean (`true` if external internet access via NAT is required; `false` for isolated internal networks).
  - `slice_id`: must reference an existing `slices[i].id`.

## Radio Access and User Equipment (`gnbs`, `ue_groups`)
- `gnbs` (list containing **1** `GnbSpec` object — the SND Config Generator supports a single gNB serving all slices):
  - `id`: unique gNB identifier string (`"gnb-1"`).
  - `implementation`: literal `"ueransim"`.
  - `vm_id`: must reference an existing `virtual_machines[i].id` (`"vm-1"`).
  - `slice_ids`: non-empty list of unique slice IDs referencing existing `slices[i].id`. Every slice used by any `ue_group`'s DNNs must be included in `slice_ids`.
- `ue_groups` (non-empty list of `UeGroupSpec` objects):
  - `id`: unique UE group identifier string (for example, `"ue-group-1"` or `"ues"`).
  - `implementation`: literal `"ueransim"`.
  - `count`: strict positive integer (`> 0`) representing the number of UEs in the group.
  - `vm_id`: must reference an existing `virtual_machines[i].id`.
  - `dnn_names`: non-empty list of unique DNN names referencing existing `dnns[i].name`. All DNNs in a single `ue_group` MUST belong to the exact same `slice_id` (for example, a group can use `["internet", "ims"]` if both DNNs belong to slice `"embb"`). When a network has multiple slices (for example, `"embb"` and `"urllc"` or `"iot"`), you MUST create a separate `ue_group` for each slice.
