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
Initial symptom-based retrieval and final persisted source citations remain
pending; this branch must not be described as the complete hybrid RAG design.
No live semantic quality or Skynet acceptance is claimed.

The knowledge-base branch adds snd_diagnosis_observations.md with semantics
traced to repository code. Index rebuilding is an explicit operator action:
python -m worker.rag.index. It requires the configured embedding service; while
unavailable, test chunking/retrieval through existing offline tests. Do not reuse
an index after changing documents without rebuilding it with the same model.
