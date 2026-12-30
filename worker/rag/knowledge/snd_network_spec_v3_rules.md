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
  - `mcc`: 3-digit string from `"001"` to `"999"` (default `"001"`).
  - `mnc`: 2-digit or 3-digit string (`^[0-9]{2,3}$`, default `"01"`).
- `tac`: valid TAC values in `NetworkSpec` v3.0 are 24-bit integers between `1` and `16777215` (`0xFFFFFF`), excluding the reserved TAC value `0xFFFFFE` (`16777214`) in Open5GS AMF. Default is `1`.
- `virtual_machines` (list of `1` to `3` `VirtualMachineSpec` objects in the schema; the deployment accepts exactly two layouts: one VM running everything (the default), or three VMs with the core, the gNB and all UE groups each on their own VM. Use three VMs only when the user asks for them or asks to separate the core, the gNB and the UEs. Two VMs, more than three, UE groups split across VMs or a VM with nothing on it are refused):
  - Fields: `id` (unique string), `name` (non-empty string), `vcpu_count` (`int > 0`), `memory_mib` (`int > 0`), `disk_mib` (`int > 0`).
  - Fixed MVP template 136 (snd-template-v2), binary MiB units: `vcpu_count: 2`, `memory_mib: 4096`, `disk_mib: 41472`.
- `core` (`CoreSpec`):
  - `profile`: literal `"open5gs-5g-sa"`.
  - `vm_id`: must match an existing `virtual_machines[i].id`.
  - `ciphering`: optional `"NEA0"`, `"NEA1"`, `"NEA2"` or `"NEA3"`, the encryption of the NAS messages between the UEs and the core (NEA0 = none, NEA1 = SNOW 3G, NEA2 = AES, NEA3 = ZUC); `null` = none. It does not cover the users' data.
  - `integrity`: optional `"NIA1"`, `"NIA2"` or `"NIA3"`, the protection of those messages against changes; `null` = NIA2. NIA0 (none) is not accepted: UEs refuse it outside emergency calls.
  - `tls`: optional boolean (default `false`). `true` makes the network functions talk to each other over TLS (HTTPS on the SBI; the SMF-UPF link is PFCP and stays in clear, like gNB-core), with a CA and a certificate SND generates on each deploy; they are never part of the plan.
  - `network_name`: optional name the core sends to the UEs, the one a phone shows; up to 64 characters, starting with a letter or digit. Allowed: `A-Z`, `a-z`, `0-9`, space, `.`, `_` and `-`; accents are not. `null` = Open5GS.
  - `t3512_seconds`: optional periodic registration timer (T3512) in seconds: `30` to `930` in steps of 30, up to `1860` in steps of 60, up to `18600` in steps of 600, up to `111600` in steps of 3600; `null` = 540. SND accepts only these values. UERANSIM UEs receive it but never go idle, so they don't send the periodic update.
  - `refused_operators`: optional list of `{mcc, mnc}`. The AMF rejects the registration of the UEs of these operators with cause 11 (PLMN not allowed). Each must be the operator of a gNB of the plan, without repetitions, and at least one UE group must be on an accepted operator.

## Slices and Data Networks (`slices`, `dnns`)
- `slices` (non-empty list of `SliceSpec` objects):
  - `id`: unique slice identifier string (for example, `"embb"`, `"urllc"`, `"mmtc"`).
  - `name`: human-readable name (for example, `"eMBB"`).
  - `sst`: integer between `1` and `255` (`1` for eMBB, `2` for URLLC, `3` for mMTC).
  - `sd`: optional 6-character hexadecimal string (`^[0-9A-Fa-f]{6}$`) or omitted (`null`).
  - `amf`: optional name of the extra AMF that serves the slice; `null` = the main AMF. Slices with the same `sst` must have the same AMF, because the UERANSIM gNB picks the AMF by the SST only.
- `dnns` (list of `1` to `15` `DnnSpec` objects):
  - `name`: unique DNN name across the entire plan (for example, `"internet"`, `"ims"`, `"private"`).
  - `subnet`: private RFC1918 IPv4 CIDR network address (prefix <=30) with no host bits set (for example, `"192.168.100.0/24"` or `"10.45.0.0/16"`). Subnets must never overlap across DNNs, even across different slices. They must also not overlap the VM networks `10.255.0.0/16` (ATNoG) and `192.168.122.0/24` (libvirt default), including larger ranges that contain them, because that silently breaks routing on the VM.
  - `nat`: strict boolean (`true` if external internet access via NAT is required; `false` for isolated internal networks).
  - `slice_id`: must reference an existing `slices[i].id`.
  - `ip_range`: optional `{first_ip, last_ip}`, the part of the subnet that automatic UE addresses come from; `null` uses the whole subnet. Both ends must lie between the second address of the subnet (the first is the gateway) and the one before the broadcast.
  - `delay_ms` (`1` to `1000`) and `loss_percent` (`0.1` to `20`, one decimal): optional simulated delay and packet loss on the traffic the DNN sends to its UEs, to test applications on a bad network. They apply to every UE of the DNN, not to traffic between two UEs of the same DNN. `null` = none.
  - `smf`, `upf`: optional names of the extra SMF that manages the DNN's connections and of the extra UPF that carries its traffic; `null` = the main ones. The same name on several DNNs is the same program.
  - Extra AMFs, SMFs and UPFs split the network by slice or DNN; they are not backups and do not share the load of one DNN. At most 8 AMFs and 8 SMFs, counting the main ones (with 15 of each, some do not fit in the NRF and the SCP), and one UPF per DNN. Names have at most 32 characters. A program that no DNN or slice uses does not run. Several AMFs or UPFs only when everything runs on one VM.

- `dnn_links`: optional list of `{dnn_a, dnn_b}` at the top level of the plan: the pairs of DNNs whose UEs may talk to each other, in both directions.
  - `null` (default): no rules, the UEs of all DNNs reach each other. A list: only those pairs, every other pair is blocked. `[]`: all pairs blocked.
  - Each pair names two different existing DNNs, without repetitions. UEs of the same DNN always reach each other: the UPF forwards that traffic itself, so it can't be blocked. To separate two groups of UEs, give each its own DNN.
  - It does not change internet access, which depends on the `nat` of each DNN. The networks behind the UEs follow the rules of their DNN.

## Radio Access and User Equipment (`gnbs`, `ue_groups`)
- `gnbs` (list of `1` to `11` `GnbSpec` objects; more than one only when everything runs on one VM):
  - `id`: unique gNB identifier string (for example, `"gnb-1"`).
  - `implementation`: literal `"ueransim"`.
  - `vm_id`: must reference an existing `virtual_machines[i].id`.
  - `slice_ids`: non-empty list of unique slice IDs referencing existing `slices[i].id`.
  - `tac`: optional TAC of this gNB, same rules as the global `tac`; `null` uses the global one.
  - `plmn`: optional operator of this gNB (`mcc`, `mnc`), same rules as the global `plmn`; `null` uses the global one. The UEs of the groups connected to this gNB get IMSIs of that operator.
- `ue_groups` (non-empty list of `UeGroupSpec` objects):
  - `id`: unique UE group identifier string (for example, `"ue-group-1"` or `"ues"`).
  - `implementation`: literal `"ueransim"`.
  - `count`: strict positive integer (`1..512`) representing the number of UEs in the group.
  - `vm_id`: must reference an existing `virtual_machines[i].id`.
  - `gnb_id`: ID of the gNB the group connects to. Required when there are several gNBs; optional (`null`) with one. That gNB must serve every slice the group uses.
  - `dnn_names`: list of unique DNN names referencing existing `dnns[i].name`, one connection (PDU session) each. The slice of each connection is its DNN's `slice_id`, so one UE can use several slices: at most `8` slices per group and `4` DNNs of the same slice. All of them must have the same AMF, because a UE registers with only one.
  - `downlink_mbps`, `uplink_mbps`: optional speed limit in Mbit/s (integer `1` to `1000`) of each connection of each UE in the group, towards and from the UE; `null` = no limit. The limit is the same on all the DNNs of a UE; UEs with different limits need different groups.
  - `fixed_ips`: optional list of `{dnn_name, first_ip}`. On that DNN the first UE of the group gets `first_ip` and the others the next addresses in order. Blocks of different groups must not overlap, may lie outside `ip_range`, and at least one automatic address of the DNN must stay free (otherwise Open5GS refuses the fixed ones too). The fixed blocks can leave the automatic addresses in at most 16 separate pieces (a range that crosses a /24 border can count as 2 or more); put them next to each other. DNNs not listed give automatic addresses.
  - `own_key`: optional boolean (default `false`). `true` gives the SIMs of the group a secret key (Ki and OPc) of their own, the same for the whole group; `false` uses the shared UERANSIM test key. SND generates the key on each deploy; it is never part of the plan.
  - `hide_imsi`: optional boolean (default `false`). `true` makes the UEs encrypt their IMSI when they register (SUCI, protection scheme A), with a key pair SND generates for the network.
  - `imei`: optional 15-digit string, the identity of the device; only in a group with `count` 1, never repeated. The core stores it as IMEISV: its first 14 digits plus `00`.
  - `networks_behind`: optional list of `{dnn_name, subnet}` (framed routes): networks of devices behind the UE, which works as their router; only in a group with `count` 1, at most 8 per DNN. Each subnet follows the DNN subnet rules and must not overlap any DNN or other network behind a UE. It has internet only if its DNN has `nat`.

MVP planning limits: one VM (default) or three VMs (core / gNB / UEs), and up to 11 gNBs on one VM (one gNB on three VMs). All IDs and DNN names match
`^[a-z0-9][a-z0-9-]*$`. DNN names have at most 63 characters, UE group ids
and gNB ids at most 32. Each UE group is limited to 512 UEs (UERANSIM's limit) and the sum of all groups to 1024,
with at most 4096 connections (UEs times their DNNs; with more the AMF stops).
Each DNN must fit every UE assigned to it: subnet.num_addresses minus three
(network, gateway and broadcast). With an `ip_range`, the UEs without fixed IPs must fit in it; those with fixed IPs do not count. A /30 fits one UE, a /29 fits five.
Open5GS allows at most 4 DNNs per slice of a UE and 8 slices per UE (with 5 or 9 the UDR
crashes), and 15 DNNs in the whole network (with 16 the SMF does not start).
