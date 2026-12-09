# Diagnosis review corrections

The agent responds in English. The PR #96 integration passes complete initial evidence to the model as well, so it can select authorized measurements and explain them. Model failure preserves observed health and yields an inconclusive outcome. Health covers executed observations only.

Log queries accept `since="deploy"` (the default) or a string of minutes, validated by snd-logs. The model receives valid sources from the deployed spec. Reading logs is an observation (`not_run`), not a passed health test. Large log results retain complete entries and explicit omission counts.

Calls beyond the tool/collector budget are refused without discarding evidence. The model receives the specific rejection and can finish from existing evidence, within the original time and round limits. Invalid final answers receive their concrete validation error.

The earlier diagnosis-plan document is retained solely because the immutable PR #94 updates it. Its removal is deferred to avoid a modify/delete conflict with that PR.
