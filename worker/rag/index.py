"""Construção explícita: python -m worker.rag.index."""
from pathlib import Path
import sys
from dotenv import load_dotenv
from .runtime import RagError, RagSettings, build_index


def main() -> int:
    load_dotenv(Path(__file__).resolve().parents[2] / '.env', override=False)
    try:
        count = build_index(RagSettings.from_env())
    except RagError as error:
        print(str(error), file=sys.stderr)
        return 1
    print(f'RAG index prepared: {count} sections.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
