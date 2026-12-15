"""Offline lexical retrieval checks; these do not measure real embedding/model quality."""
from worker.rag.chunker import load_knowledge_chunks
from worker.rag.embedder import TfidfEmbedder
from worker.rag.retriever import KnowledgeIndex
from worker.planner.plugins.rag import RagPlugin
from shared.models.plugin import PluginMetadata
import pytest

CASES = [
    ('AMF core service stopped nf_running failure', 'snd_diagnosis_core_sessions.md'),
    ('UE not registered subscriber authentication rejection', 'snd_diagnosis_core_sessions.md'),
    ('PDU session missing DNN slice tunnel', 'snd_diagnosis_core_sessions.md'),
    ('UE-to-UE peer connectivity ring coverage', 'snd_diagnosis_connectivity.md'),
    ('TCP retransmissions received bitrate', 'snd_diagnosis_throughput.md'),
    ('UDP receiver packet loss jitter', 'snd_diagnosis_throughput.md'),
    ('iPerf unavailable binary session busy lock', 'snd_diagnosis_throughput.md'),
    ('Contradictory results TCP passes ICMP fails', 'snd_diagnosis_connectivity.md'),
]


def index():
    chunks = load_knowledge_chunks()
    return KnowledgeIndex(chunks, TfidfEmbedder([c.content for c in chunks]))


@pytest.mark.parametrize('query,expected', CASES)
def test_representative_document_retrieval(query, expected):
    results = index().retrieve(query, top_k=3)
    assert expected in {r.chunk.source for r in results}


def test_planner_excludes_diagnostic_documents_without_embedding_calls():
    current = index()
    metadata = PluginMetadata(plugin_id='rag', name='RAG', description='Knowledge', version='1.0.0', enabled=True)
    planner = RagPlugin(metadata, index=current)
    assert not any(c.source.startswith('snd_diagnosis_') for c in planner._index.chunks)
    diagnosis = RagPlugin(metadata, index=current, include_diagnosis=True)
    assert any(c.source.startswith('snd_diagnosis_') for c in diagnosis._index.chunks)
    assert planner._index.embedder is current.embedder


def test_chunk_identity_content_limits_and_isolated_index(tmp_path):
    from worker.rag.store import save_stored_index, load_stored_index, compute_knowledge_hash
    current = index()
    assert len({c.id for c in current.chunks}) == len(current.chunks)
    assert all(len(c.content) <= 8000 for c in current.chunks if c.source.startswith('snd_diagnosis_'))
    path = tmp_path / 'isolated-index.json'
    digest = compute_knowledge_hash(embedder_id='test-only-tfidf')
    save_stored_index(path, digest, current.chunks, current.vectors)
    stored = load_stored_index(path)
    assert stored.chunks == current.chunks and stored.content_hash == digest


def test_planner_filters_diagnosis_sources_from_persisted_runtime_index(tmp_path, monkeypatch):
    import io
    import json
    from worker.rag.runtime import RagSettings, build_index, load_index

    monkeypatch.setenv('IT_EMBEDDING_MODEL', 'test-persisted-corpus')
    monkeypatch.setenv('IT_EMBEDDING_API_KEY', 'test-only')
    monkeypatch.setenv('RAG_INDEX_PATH', str(tmp_path / 'runtime-index.json'))
    settings = RagSettings.from_env()
    calls = []

    def embed(request, timeout):
        payload = json.loads(request.data)
        calls.append(payload)
        return io.BytesIO(json.dumps({'data': [
            {'embedding': [1.0, 0.5]} for _ in payload['input']
        ]}).encode())

    monkeypatch.setattr('worker.rag.embedder.request.urlopen', embed)
    build_index(settings)  # Actual corpus, production builder and on-disk format.
    saved = settings.index_path.read_bytes()
    current = load_index(settings)
    assert any(chunk.source.startswith('snd_diagnosis_') for chunk in current.chunks)
    build_calls = len(calls)
    metadata = PluginMetadata(plugin_id='rag', name='RAG', description='Knowledge',
                              version='1.0.0', enabled=True)
    planner = RagPlugin(metadata)  # Exercise the default environment-backed loader.
    assert len(calls) == build_calls  # Loading/filtering must reuse stored vectors.
    expected = [(chunk, vector) for chunk, vector in zip(current.chunks, current.vectors)
                if not chunk.source.startswith('snd_diagnosis_')]
    assert list(zip(planner._index.chunks, planner._index.vectors)) == expected

    from worker.planner.plugins.rag import SearchArguments
    for query, _ in CASES:
        result = planner.search(SearchArguments(query=query, top_k=10))
        assert result['sections']
        assert all(not section['source'].startswith('snd_diagnosis_')
                   for section in result['sections'])
    assert settings.index_path.read_bytes() == saved
