# Shared models

`network_spec.py` defines the Pydantic v2 contracts exchanged between the Planner,
Backend, Config Generator and Deployment. They are not ORM entities.

## Models

| Model | Responsibility |
| --- | --- |
| `ContractModel` | Rejects unknown fields with `extra="forbid"`. |
| `PlmnSpec` | Operator: three-digit MCC and two or three-digit MNC, as strings to keep zeros. |
| `VirtualMachineSpec` | ID, name, vCPUs, memory and disk in MiB of the planned VM. The sizes stay explicit in the plan. |
| `CoreSpec` | Complete core profile `open5gs-5g-sa` and a reference to the VM that hosts it. |
| `SliceSpec` | ID, name, SST between 1 and 255 and an optional SD of six hexadecimal characters, except `FFFFFF`. |
| `DnnSpec` | Name unique in the plan (lowercase letters, digits and dashes), private IPv4 subnet, required NAT boolean and a reference to a slice. Optional: address range, simulated delay and loss. |
| `GnbSpec` | ID, UERANSIM implementation, VM and references to the slices it supports. Optional: its own TAC and PLMN. |
| `UeGroupSpec` | ID, UERANSIM implementation, positive quantity (`count`), VM and list of DNN names. Optional: gNB, speed limits and fixed IPs. |
| `NetworkSpec` | Joins PLMN, TAC, core, 1–3 VMs and non-empty lists of slices, DNNs, gNBs and UE groups. |

`Identifier` requires lowercase letters, digits and dashes; it does not imply uniqueness by itself.
`PositiveInteger` requires positive integers and rejects text, floats and booleans.

## Global settings and core profile

The global `plmn` and `tac` apply to every gNB that does not give its own, even
when spread over three VMs. The Config Generator must reuse those
values in the relevant configurations and use the PLMN to generate the IMSIs.

The TAC is a 24-bit integer. The reserved values `0x000000` and `0xFFFFFE`
are rejected. Reference: section 28.6 of
[3GPP TS 23.003 / ETSI](https://www.etsi.org/deliver/etsi_ts/123000_123099/123003/16.06.00_60/ts_123003v160600p.pdf).
The format of the PLMN is validated, not its official assignment or the right to use it.

`core.profile = "open5gs-5g-sa"` identifies the complete 5G SA core profile
chosen for this contract. In this MVP the core stays on a single VM; gNBs and
UEs can share that VM or use the others. The Planner does not choose function
names or subsets, which avoids plans with only an AMF or with arbitrary
functions. The Config Generator/Deployment must implement the complete profile,
including the functions and dependencies it needs, and reject profiles that are not
implemented. The profile identifier does not install or configure software.
The deployment recipe and the software versions are still defined
by the infrastructure team; the contract does not invent them.

## DNNs and UE groups

Each DNN has a name unique in the whole plan and belongs to one slice. Each UE
group references a list of DNN names. The slice comes from the
DNN, which avoids a second association that could contradict it.
A group can use DNNs of several slices (up to 8 per UE, with up to 4 DNNs on each); the group's
gNB (`gnb_id`, required with several gNBs) must serve them all. Slices no group uses need no coverage in this rule.
`nat` is required and accepts only `true` or `false`, not strings or numbers.

A subnet must be a valid network in CIDR notation, without host bits
(for example `10.45.0.0/16`, not `10.45.0.1/16`). DNN subnets cannot overlap, even on different slices.
Only IPv4 networks entirely inside `10.0.0.0/8`,
`172.16.0.0/12` or `192.168.0.0/16` are accepted, with a prefix up to `/30`. So `/24`
is allowed and `/31` and `/32` are rejected. IPv6, loopback, link-local and
other special ranges are not accepted.

The SST + SD combination must be unique among slices, even with different IDs.
The SD is compared without distinguishing upper and lower case; two slices with the same
SST and no SD are also duplicates. For no SD, leave the field out or
use `null`, never `FFFFFF` (in any capitalization).

A group with `count: 10` represents ten UEs that share the VM and the DNNs.
The total number of UEs is `sum(group.count for group in spec.ue_groups)`.
The Config Generator generates unique IMSIs and credentials for
each UE and uses them consistently in the UERANSIM files and in the core's
subscribers. The Planner does not fill in these credentials: `own_key`,
`hide_imsi` and the core's `tls` only ask for generated ones.
The `count` values are not a list of subscribers already provisioned.

## Validation and errors

```python
from shared.models.network_spec import NetworkSpec

spec = NetworkSpec.model_validate(data)          # Python dictionary
spec = NetworkSpec.model_validate_json(text)    # JSON text
```

Once the fields pass structural validation, the plan validator checks:

- Unique IDs within each list and unique DNN names in the plan.
- References from the core, gNBs and UE groups to existing VMs.
- References from gNBs and DNNs to existing slices.
- References from groups to existing DNNs.
- Repeated references in the slice lists of gNBs or the DNNs of groups.
- Overlapping DNN subnets.
- Pairs in `dnn_links` made of two different existing DNNs, without repetitions.
- Unique SST + SD combination.
- Up to 8 slices per UE and 4 DNNs per slice, and those slices served by the group's gNB.
- Address ranges and fixed IPs inside the subnet, without overlaps and with room for every UE.
- Refused operators that are the operator of some gNB, without repetitions, leaving at least one UE group accepted.
- An IMEI or a network behind a UE only in groups of 1 UE; no repeated IMEI, and no overlap between those networks and the DNNs.

Consistency problems are collected and returned in a single
`ValidationError`, with one location per field. For example:

```python
from pydantic import ValidationError

try:
    spec = NetworkSpec.model_validate(data)
except ValidationError as error:
    print(error.json())  # JSON list of the problems, for the Planner to fix.
```

`error.errors()` returns the Python list; the context may contain
`ValueError` objects. To send JSON, use `error.json()` or build an error
contract with the fields you want. Do not pass the list directly to
`json.dumps` without handling that context.

The validator uses `mode="after"`: if the fields have structural errors,
Pydantic reports those first and the consistency validator does not
run. This implementation does not promise to collect, in the same run, reference
errors of objects that were never built.

## Versions and migration

`schema_version` is `"3.0"`: this revision changes the format in an incompatible way.
`revision` still stands for the revision of a plan, starting at 1.
Neither is incremented automatically.

To migrate a v1 plan:

1. Set `schema_version: "3.0"`, `plmn` and `tac`.
2. Replace `network_functions` with `core`, with the profile and the VM.
3. Define the DNNs with subnet, NAT and slice.
4. Replace `ues` with `ue_groups`, grouping equal configurations and
   giving the DNN names. UEs with different configurations go in different groups.
5. Validate the plan again before using or approving it.

The old fields are rejected; there is no silent migration.

## Limits and JSON Schema

The contract does not yet prove that resources are available, that the
plugins are compatible, or connectivity, interface addresses or a network that runs.
The approval state stays outside this contract. The real configuration of the
profile, addresses and credentials needs the Config Generator and Deployment.

The JSON Schema is generated with `python -m shared.generate_schemas` from the
root. Do not edit it by hand. Python rules between objects, the
exclusion of the reserved TAC/SD and the private range/prefix limits of the subnets are
not exported automatically. A consumer
must also respect the limitations described in
[shared/schemas/README.md](../schemas/README.md).

### Units of the VM sizes — v3 contract

`memory_mib` and `disk_mib` are integers in MiB (1 MiB = 1,048,576 bytes).
The Python properties `memory_bytes` and `disk_bytes` add no fields to the JSON.
The MVP Planner proposes one VM (or three, core / gNB / UEs, when asked) from
template 136 (`snd-template-v2`), each with 2 vCPUs, 4096 MiB of RAM and
41472 MiB of disk. It does not resize the clone.

Version 3 replaces `memory_mb`/`disk_gb`; v2 payloads are rejected, not
reinterpreted. For old data, confirm the real units first:
decimal MB/GB must be converted to MiB with an explicit rounding
policy. Renaming the fields is not enough. Existing JSONB is not migrated automatically.
