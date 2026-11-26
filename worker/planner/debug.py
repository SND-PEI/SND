"""Diagnóstico local opt-in: apenas conteúdo final inválido, sem contexto/tools."""
import os
import re
import tempfile
from pathlib import Path


DEFAULT_DEBUG_DIR = Path(__file__).resolve().parents[2] / '.planner-debug'


def save_invalid_response(content: str, directory: Path) -> Path:
    # Remover segredos conhecidos do ambiente, caso tenham sido repetidos pelo modelo.
    secrets = [value for name, value in os.environ.items()
               if value and any(word in name.upper() for word in
                                ('KEY', 'TOKEN', 'PASSWORD', 'SECRET', 'DATABASE_URL'))]
    for value in sorted(secrets, key=len, reverse=True):
        content = content.replace(value, '[REDACTED]')
    content = re.sub(r'(?i)\bBearer\s+[^\s"\']+', 'Bearer [REDACTED]', content)
    content = re.sub(
        r'(?i)(["\']?(?:password|api_key|ticket|CSRFPreventionToken|PVEAuthCookie)["\']?\s*[:=]\s*)'
        r'("[^"\n]*"|\'[^\'\n]*\'|[^\s,;}]+)',
        r'\1"[REDACTED]"', content)
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, filename = tempfile.mkstemp(prefix='invalid-response-', suffix='.txt', dir=directory)
    with os.fdopen(fd, 'w', encoding='utf-8') as output:
        output.write(content[:100_000])
        if len(content) > 100_000:
            output.write('\n[DEBUG TRUNCATED AT 100000 CHARACTERS]\n')
    return Path(filename)
