# Current plugin policies

`checks__get_checks` and `logs__read_logs` are observations, available with default authorization. Other active probes still require explicit authorization; mutations cannot be enabled.

The existing plugins table stores the owning agent. Each repository query and registry load filters by agent; unknown enabled plugins still fail within their owner. The migration preserves legacy records, assigning checks/logs to Diagnosis and other legacy plugins to Planner. New plugins should explicitly declare their owner. No second persistence system is introduced.

Registry extraction and Planner compatibility exports are retained. The agent corrections are documented in [Diagnosis review](../../../docs/diagnosis-review.md).
