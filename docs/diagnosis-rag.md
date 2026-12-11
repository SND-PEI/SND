# Diagnosis documentary retrieval

The maintained operator guide is [diagnosis.md](diagnosis.md#optional-documentary-retrieval).
RAG is optional, authorized explicitly, and searched selectively by the agent.
It reuses the Planner infrastructure; it does not run an initial search or require
an additional database column. Documentary references persist inside the validated
JSON result, separately from actual network evidence. Real embedding/model quality
has not been evaluated by the controlled automated tests.
