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
- `virtual_machines` (list of `1` to `3` `VirtualMachineSpec` objects):
  - Fields: `id` (unique string), `name` (non-empty string), `vcpu_count` (`int > 0`), `memory_mb` (`int > 0`), `disk_gb` (`int > 0`).
  - Baseline sizing for a single VM running Open5GS and UERANSIM: `vcpu_count: 2`, `memory_mb: 4096`, `disk_gb: 30`.
- `core` (`CoreSpec`):
  - `profile`: literal `"open5gs-5g-sa"`.
  - `vm_id`: must match an existing `virtual_machines[i].id`.

## Slices and Data Networks (`slices`, `dnns`)
- `slices` (non-empty list of `SliceSpec` objects):
  - `id`: unique slice identifier string (for example, `"embb"`, `"urllc"`, `"mmtc"`).
  - `name`: human-readable name (for example, `"eMBB"`).
  - `sst`: integer between `0` and `255` (`1` for eMBB, `2` for URLLC, `3` for mMTC).
  - `sd`: optional 6-character hexadecimal string (`^[0-9A-Fa-f]{6}$`) or omitted (`null`).
- `dnns` (non-empty list of `DnnSpec` objects):
  - `name`: unique DNN name across the entire plan (for example, `"internet"`, `"ims"`, `"private"`).
  - `subnet`: valid IPv4 or IPv6 CIDR network address with no host bits set (for example, `"192.168.100.0/24"` or `"10.45.0.0/16"`). Subnets of the same IP family must never overlap across DNNs, even across different slices.
  - `nat`: strict boolean (`true` if external internet access via NAT is required; `false` for isolated internal networks).
  - `slice_id`: must reference an existing `slices[i].id`.

## Radio Access and User Equipment (`gnbs`, `ue_groups`)
- `gnbs` (non-empty list of `GnbSpec` objects):
  - `id`: unique gNB identifier string (for example, `"gnb-1"`).
  - `implementation`: literal `"ueransim"`.
  - `vm_id`: must reference an existing `virtual_machines[i].id`.
  - `slice_ids`: non-empty list of unique slice IDs referencing existing `slices[i].id`.
- `ue_groups` (non-empty list of `UeGroupSpec` objects):
  - `id`: unique UE group identifier string (for example, `"ue-group-1"` or `"ues"`).
  - `implementation`: literal `"ueransim"`.
  - `count`: strict positive integer (`> 0`) representing the number of UEs in the group.
  - `vm_id`: must reference an existing `virtual_machines[i].id`.
  - `dnn_names`: non-empty list of unique DNN names referencing existing `dnns[i].name`. Slice membership is derived through each referenced DNN's `slice_id`.
