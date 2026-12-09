# Diagnosis plugin adapters

The shared registry implementation lives in `worker/plugins/`; Planner compatibility exports remain in `worker/planner/plugins/`.

`checks__get_checks` and `logs__read_logs` bind the existing SSH collectors to one trusted deployment snapshot. Both are observations and available with the default policy. Active probe authorization remains separate.

Each registry loads only metadata belonging to its agent. The existing plugins table stores the owner; migration preserves existing records, assigning checks/logs to Diagnosis and other legacy plugins to Planner. Unknown enabled plugins still fail within their owning agent. New plugins should explicitly declare their agent.

The collector budget is shared, execution/reload is serialized, and cancellation retires the session. Metadata never selects hosts, commands or credentials. See `docs/diagnosis.md` for agent usage.
