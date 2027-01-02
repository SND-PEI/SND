# RAG in the Planner

## Origin

Joins the work of the RAG branches (chunking, embeddings, storage in a file
and pgvector), adapted to the Planner and Diagnosis.

Components: Markdown chunking, documents, ItEmbedder, KnowledgeIndex, index
serialization, retrieve_for_agent and PgVectorIndex. Characteristics: the IT
model is required, with no fallback; vectors are validated; the identity of the
index includes the endpoint/model; writes are atomic; preparation and search are
separate. TF-IDF stays as an explicit implementation used by the tests; it is
never selected automatically, in production or after a failure.

## Configure after choosing the embedding model

Add to the `.env` at the root, without committing credentials:

```dotenv
IT_EMBEDDING_URL=https://skynet.av.it.pt/api/embeddings
IT_EMBEDDING_MODEL=IDENTIFIER_TO_CONFIRM
# Optional if SKYNET_API_KEY is already set:
# IT_EMBEDDING_API_KEY="service-key"
IT_EMBEDDING_TIMEOUT_SECONDS=60
```

The identifier is that of the EMBEDDING model, not of `PLANNER_MODEL`, which
writes the answers. There is no default embedding model. The example is a
placeholder: replace it before running. Some models need query/document prefixes;
that setting will be confirmed with the chosen model before the real test.

## Prepare the index (explicit operation)

```bash
source .venv/bin/activate
python -m worker.rag.index
```

With docker compose, the `worker` service runs this command when it starts; an
up-to-date index (same documents and same model) is kept, so after changing
`knowledge/` it is enough to run `docker compose up -d --build`. To force it:
`docker compose exec worker python -m worker.rag.index --force`.

This command calls the model to index the documents in `knowledge/` and writes
`.rag_index.json`. It is the only operation of the integrated flow that writes the
index. Git ignores the file. Another path can be chosen with `RAG_INDEX_PATH`.
Settings and secrets are not saved in the index. Credentials are used only in the
embedding request.

After changing documents, model or endpoint, run the command again. The Planner
refuses an incompatible index; it does not rebuild it automatically. If the
service changes the vector dimension, the search fails explicitly. IT vectors are
never mixed with TF-IDF. A loaded index is a snapshot: after indexing again,
reload the Registry/restart the process to use it.

## Search from the agent

```bash
python -m worker.planner --demo-proxmox --with-rag --chat
```

The demo catalog offers `proxmox__get_resources` and `rag__search`. The calls to
the models and to Proxmox are REAL. The search takes `query` (1–4000 characters,
not blank) and `top_k` (1–10, default 6). It returns query, context and sections,
with id, source, document_title, section_title, content and score. The score is a
similarity, not a probability that the answer is right.

The model decides when to search; the prompt guides it to look up documentation
for technical requirements. The Registry runs the synchronous search in a thread.
The tool loads an existing index and only asks for embeddings of the questions: it
creates no tables, does not change the DB and does not index during the
conversation. Failures reach the model as a tool error, without switching models or
inventing excerpts. Retrieved text is treated as reference, not as system
instructions.

## PostgreSQL catalog

`create_registry` already knows the `rag` → `RagPlugin` implementation. After
preparing the index, an administrator can create the record in the `plugins` table:

```json
{
  "plugin_id": "rag",
  "name": "SND Technical Knowledge",
  "description": "Search technical documentation for network planning",
  "version": "1.0.0",
  "enabled": true,
  "config": {}
}
```

It was not inserted/enabled automatically: the model is still to be configured.
In DB mode, the catalog uses the enabled records; `--with-rag` is not used.
The Planner process needs access to the same `RAG_INDEX_PATH` artifact.
An enabled plugin with a bad configuration makes the Registry fail to load, instead
of hiding a tool the administrator meant to offer.

## pgvector

The `pgvector_store.py` module is included to keep the work of the branch, but the
integrated plugin does not use it at this stage. The ensure_schema and
sync_knowledge_dir methods write, and are not Planner tools. Enabling it later
needs the pgvector extension, migrations and aligning rag_chunks/rag_index_state
with the backend's knowledge_documents. No schema or container was changed here.

## Tests

```bash
python -m pytest tests/rag -q
```

These are offline tests with simulated embeddings/responses. They do not validate
the semantic quality of the model still to be chosen. They cover an outdated index,
failures without fallback, invalid arguments, reading without indexing and
agent → tool → sources.
