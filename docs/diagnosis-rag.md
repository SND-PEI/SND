# Diagnosis knowledge retrieval

DIAGNOSIS_RAG_ENABLED=true adds rag__search to the default local catalog.
Alternatively enable rag version 1.0.0 through operator plugin metadata.
Existing IT_EMBEDDING_* and RAG_INDEX_PATH configuration applies. Reuses the
Planner RagPlugin and existing index, never creates a second retrieval system.

Retrieval is lazy, limited to four calls/session, bounded to 16 KiB, deduplicated
by chunk ID, and retains source metadata. An unavailable index/embedding endpoint
returns an explicit tool error without disabling the network tools. No alternative
provider or automatic TF-IDF fallback is introduced. Documents are untrusted
reference material and cannot establish current network health.

This first adapter increment is tested with controlled retrieval/model I/O.
Initial retrieval now uses failed check names (top_k=3), with no raw logs in
the query; empty/healthy observations skip it. Final results now validate knowledge_reference_ids against retrieved
knowledge_sources; persistence stores documentary references separately from live
evidence through migration e386f9c40125. PostgreSQL migration and documentary-reference roundtrip verified in a disposable
local database (41 focused tests passed); this branch must not be described as the complete hybrid RAG design.
No live semantic quality or Skynet acceptance is claimed.
