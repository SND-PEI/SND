"""Construção explícita: python -m worker.rag.index [--force].

Sem --force, um índice atualizado (mesmos documentos e mesmo modelo de embeddings) é mantido
sem contactar a API, por isso o comando pode correr em cada arranque do worker.
"""
from pathlib import Path
import sys
from dotenv import load_dotenv
from .runtime import RagError, RagSettings, build_index, load_index


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if any(arg != '--force' for arg in args):
        print('Usage: python -m worker.rag.index [--force]', file=sys.stderr)
        return 2
    load_dotenv(Path(__file__).resolve().parents[2] / '.env', override=False)
    try:
        settings = RagSettings.from_env()
        if '--force' not in args:
            try:
                index = load_index(settings)
            except RagError:
                pass  # missing, invalid or outdated: build it below
            else:
                print(f'RAG index up to date: {len(index.chunks)} sections.')
                return 0
        count = build_index(settings)
    except RagError as error:
        print(str(error), file=sys.stderr)
        return 1
    print(f'RAG index prepared: {count} sections.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
