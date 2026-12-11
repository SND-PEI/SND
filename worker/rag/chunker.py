"""Divide os ficheiros Markdown da base de conhecimento em chunks estruturados."""

from dataclasses import dataclass
from pathlib import Path
import re

# Pasta por omissão onde estão guardados os ficheiros .md do RAG:
# Path(__file__).parent aponta para "worker/rag/", logo / "knowledge" -> "worker/rag/knowledge/"
DEFAULT_KNOWLEDGE_DIR = Path(__file__).resolve().parent / "knowledge"


@dataclass(frozen=True)
class Chunk:
    """Representa um bloco de conhecimento pronto para gerar embedding e enviar ao Planner."""

    id: str               # Identificador único do chunk (ex: "open5gs_5g_sa_core.md#0")
    source: str           # Nome do ficheiro de origem (ex: "open5gs_5g_sa_core.md")
    document_title: str   # Título principal do documento (# ...)
    section_title: str    # Título da secção específica (## ...)
    content: str          # Texto completo do chunk (inclui títulos + corpo para dar contexto ao embedding)


def chunk_markdown(text: str, source: str) -> list[Chunk]:
    """Divide o texto de um ficheiro Markdown em chunks usando os cabeçalhos '## '."""
    # Limpa espaços em branco no início e no fim do ficheiro
    cleaned = text.strip()
    if not cleaned:
        return []

    # Procura o título principal do documento (primeira linha que começa por "# ")
    doc_title_match = re.search(r"^#\s+(.+)$", cleaned, flags=re.MULTILINE)
    document_title = doc_title_match.group(1).strip() if doc_title_match else source

    # Divide o texto sempre que encontra um cabeçalho de nível 2 ("## ") no início de uma linha.
    # O lookahead (?=^##\s+) mantém o "## Título" no início de cada secção dividida.
    raw_sections = re.split(r"(?=^##\s+)", cleaned, flags=re.MULTILINE)

    chunks: list[Chunk] = []
    for section in raw_sections:
        section = section.strip()
        # Ignora o cabeçalho inicial "# ..." se não tiver conteúdo além do título principal
        if not section.startswith("## "):
            continue

        # Separa a primeira linha ("## Título da Secção") do resto do corpo da secção
        lines = section.splitlines()
        section_title = lines[0].removeprefix("## ").strip()
        body = "\n".join(lines[1:]).strip()

        if not body:
            continue

        # Construímos o texto final do chunk juntando o título do documento e o título da secção.
        # Assim, tanto o modelo de embeddings como o LLM sabem sempre a que documento pertence o excerto.
        full_content = f"# {document_title}\n## {section_title}\n{body}"

        chunk_id = f"{source}#{len(chunks)}"
        chunks.append(
            Chunk(
                id=chunk_id,
                source=source,
                document_title=document_title,
                section_title=section_title,
                content=full_content,
            )
        )

    return chunks


def load_knowledge_chunks(knowledge_dir: Path = DEFAULT_KNOWLEDGE_DIR) -> list[Chunk]:
    """Lê todos os ficheiros .md da pasta knowledge/ por ordem alfabética e devolve todos os chunks."""
    all_chunks: list[Chunk] = []

    # sorted(...) garante uma ordem determinística sempre que indexamos a pasta
    for md_path in sorted(knowledge_dir.glob("*.md")):
        text = md_path.read_text(encoding="utf-8")
        file_chunks = chunk_markdown(text=text, source=md_path.name)
        all_chunks.extend(file_chunks)

    return all_chunks


if __name__ == "__main__":
    # Permite testar diretamente no terminal com: python -m worker.rag.chunker
    chunks = load_knowledge_chunks()
    print(f"Total de chunks carregados: {len(chunks)}\n")
    for c in chunks:
        print(f"[{c.id}] ({len(c.content)} chars) -> {c.document_title} | {c.section_title}")
