# UERANSIM v3.3.0 — 5G RAN (gNB) and UE Simulation Reference

## UERANSIM Role in SND
SND uses **UERANSIM v3.3.0** to emulate the 5G New Radio access network (`nr-gnb`) and 5G User Equipment (`nr-ue`).
In `NetworkSpec` (`schema_version: "2.0"`):
- Every item in `gnbs` must use `implementation: "ueransim"`.
- Every item in `ue_groups` must use `implementation: "ueransim"`.

## gNodeB (`gnbs`) Configuration
Each simulated base station (`GnbSpec`) connects to the Open5GS AMF over NGAP (`127.0.0.5` when co-located on the same VM) and broadcasts one or more network slices:
- `id`: unique identifier for the gNB (e.g., `"gnb-1"`).
- `implementation`: `"ueransim"`.
- `vm_id`: ID of the VM running `nr-gnb` (e.g., `"vm-1"` in a single-VM layout or `"vm-ran"` in a multi-VM layout).
- `slice_ids`: non-empty list of slice IDs supported by this gNB (e.g., `["embb"]`). Every referenced slice ID must exist in `slices` without duplicates.
In `gnb.yaml`, UERANSIM uses the global `plmn.mcc`, `plmn.mnc`, `tac`, and the `sst`/`sd` values of each slice in `slice_ids`.

## UE Groups (`ue_groups`) Configuration
Instead of listing individual subscribers, `NetworkSpec` v2.0 groups UEs that share the same VM and DNN connections into `UeGroupSpec` objects:
- `id`: unique identifier for the group (e.g., `"ue-group-1"` or `"ues"`).
- `implementation`: `"ueransim"`.
- `count`: strict positive integer (`>= 1`) indicating how many UEs to launch in this group.
  - For a single UE, `count` is `1`.
  - When `count > 1` (e.g., `count: 10`), UERANSIM `nr-ue -c ue.yaml -n <count>` increments the IMSI sequentially from `001010000000001` up to `001010000000010`.
- `vm_id`: ID of the VM running `nr-ue`.
- `dnn_names`: non-empty list of DNN names (`DnnSpec.name`) that UEs in this group establish PDU sessions to (e.g., `["internet"]`).
  - Note: in `schema_version: "2.0"`, `UeGroupSpec` does **not** have a `slice_id` field because each DNN in `dnns` already specifies its `slice_id`.

## Network Namespaces (`useNamespace: true`)
When `nr-ue` runs on the same Linux host/VM as the Open5GS UPF (`ogstun`), UERANSIM must set `useNamespace: true` in `ue.yaml`:
- Each PDU session creates an isolated network namespace named `ueransim-<imsi>-<dnn>-psi<id>` (for example, `ueransim-001010000000001-internet-psi1`) containing interface `uesimtun0`.
- Without `useNamespace: true`, packets sent from `uesimtun0` loop locally on the host instead of traversing `ogstun` and the UPF GTP-U tunnel.
