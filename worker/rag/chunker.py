"""Splits the knowledge base Markdown files into structured chunks."""

from dataclasses import dataclass
from pathlib import Path
import re

# Default folder of the RAG .md files:
# Path(__file__).parent is "worker/rag/", so / "knowledge" -> "worker/rag/knowledge/"
DEFAULT_KNOWLEDGE_DIR = Path(__file__).resolve().parent / "knowledge"


@dataclass(frozen=True)
class Chunk:
    """A block of knowledge ready to be embedded and sent to the Planner."""

    id: str               # Unique id of the chunk (e.g. "open5gs_5g_sa_core.md#0")
    source: str           # Name of the source file (e.g. "open5gs_5g_sa_core.md")
    document_title: str   # Main title of the document (# ...)
    section_title: str    # Title of this section (## ...)
    content: str          # Full text of the chunk (titles + body, to give the embedding context)


def chunk_markdown(text: str, source: str) -> list[Chunk]:
    """Splits the text of a Markdown file into chunks at its '## ' headings."""
    # Strip whitespace at the start and end of the file
    cleaned = text.strip()
    if not cleaned:
        return []

    # Find the main title of the document (first line starting with "# ")
    doc_title_match = re.search(r"^#\s+(.+)$", cleaned, flags=re.MULTILINE)
    document_title = doc_title_match.group(1).strip() if doc_title_match else source

    # Split the text at every level 2 heading ("## ") at the start of a line.
    # The lookahead (?=^##\s+) keeps the "## Title" at the start of each section.
    raw_sections = re.split(r"(?=^##\s+)", cleaned, flags=re.MULTILINE)

    chunks: list[Chunk] = []
    for section in raw_sections:
        section = section.strip()
        # Skip the initial "# ..." heading when it has nothing but the main title
        if not section.startswith("## "):
            continue

        # Separate the first line ("## Section Title") from the body of the section
        lines = section.splitlines()
        section_title = lines[0].removeprefix("## ").strip()
        body = "\n".join(lines[1:]).strip()

        if not body:
            continue

        # The final text of the chunk joins the document title and the section title,
        # so the embedding model and the LLM always know which document the excerpt belongs to.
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
    """Reads every .md file in knowledge/ in alphabetical order and returns all the chunks."""
    all_chunks: list[Chunk] = []

    # sorted(...) keeps the order the same every time the folder is indexed
    for md_path in sorted(knowledge_dir.glob("*.md")):
        text = md_path.read_text(encoding="utf-8")
        file_chunks = chunk_markdown(text=text, source=md_path.name)
        all_chunks.extend(file_chunks)

    return all_chunks


if __name__ == "__main__":
    # Try it in the terminal with: python -m worker.rag.chunker
    chunks = load_knowledge_chunks()
    print(f"Chunks loaded: {len(chunks)}\n")
    for c in chunks:
        print(f"[{c.id}] ({len(c.content)} chars) -> {c.document_title} | {c.section_title}")
