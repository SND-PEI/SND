# JSON Schemas

`network_spec.schema.json` describes the structure of the data `NetworkSpec`
accepts: required fields, types, limits and helper models.
It is a JSON Schema Draft 2020-12, not a network plan or a program that
validates anything by itself.

## Generate or update

From the repository root, with the Python dependencies installed:

```bash
source .venv/bin/activate
python -m shared.generate_schemas
```

The `shared/generate_schemas.py` script imports the Pydantic model and writes the
schema to this folder. Run it again whenever you change the models.
Do not edit the JSON Schema by hand; include the regenerated file in the same
commit that changes the contract. Generating it needs no network access.

The tests check that the saved file matches the current model:

```bash
python -m pytest -q
```

## Use and limits

Tools outside Python can use this file with a validator compatible with
Draft 2020-12. The example data is in `shared/examples/network_spec.json`.

The schema does not include the Python checks for unique IDs within each
list, references to VMs/slices/DNNs, overlapping subnets, unique SST + SD,
fixed IPs and address ranges, slice and DNN limits per UE or coverage by the gNB.
It also does not export the exclusion of the reserved TAC `0xFFFFFE` and SD `FFFFFF`,
or the restriction of subnets to the three private ranges with a prefix up to `/30`.
The IPv4 format, the SST limits and the DNN name pattern do appear in the
schema. The extra Python rules still require validating with `NetworkSpec`. The schema
also does not necessarily reproduce Pydantic's type conversions or strict behavior.

Generating this file does not connect it to the Frontend or the Planner;
the component that uses it must do that.

The current contract is version `3.0`. The migration of the `network_functions`
and `ues` fields is described in [models/README.md](../models/README.md).

In v3, memory_mib and disk_mib replace memory_mb and disk_gb.
v2 payloads are rejected; see the unit migration in the models README.
