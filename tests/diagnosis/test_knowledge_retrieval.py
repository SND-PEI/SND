"""Offline lexical retrieval checks; these do not measure real embedding/model quality."""
from worker.rag.chunker import load_knowledge_chunks
from worker.rag.embedder import TfidfEmbedder
from worker.rag.retriever import KnowledgeIndex
from worker.planner.plugins.rag import RagPlugin
from shared.models.plugin import PluginMetadata

def index():
    chunks = load_knowledge_chunks()
    return KnowledgeIndex(chunks, TfidfEmbedder([c.content for c in chunks]))


def test_planner_excludes_diagnostic_documents_without_embedding_calls():
    current = index()
    metadata = PluginMetadata(plugin_id='rag', name='RAG', description='Knowledge', version='1.0.0', enabled=True)
    planner = RagPlugin(metadata, index=current)
    assert not any(c.source.startswith('snd_diagnosis_') for c in planner._index.chunks)
    diagnosis = RagPlugin(metadata, index=current, include_diagnosis=True)
    assert any(c.source.startswith('snd_diagnosis_') for c in diagnosis._index.chunks)
    assert planner._index.embedder is current.embedder
