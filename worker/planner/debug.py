"""Opt-in local diagnosis: only invalid final content, no context/tools."""
import os
import re
import tempfile
from pathlib import Path


DEFAULT_DEBUG_DIR = Path(__file__).resolve().parents[2] / '.planner-debug'
MIN_SHORT_SECRET = 4   # below this, values like "1" or "on" would corrupt the content
MIN_LONG_SECRET = 8    # from here on, replaced in any position


def save_invalid_response(content: str, directory: Path) -> Path:
    # Remove known secrets from the environment, in case the model repeated them.
    secrets = [value for name, value in os.environ.items()
               if len(value) >= MIN_SHORT_SECRET and any(word in name.upper() for word in
                                ('KEY', 'TOKEN', 'PASSWORD', 'SECRET', 'DATABASE_URL'))]
    for value in sorted(secrets, key=len, reverse=True):
        if len(value) >= MIN_LONG_SECRET:
            content = content.replace(value, '[REDACTED]')
        else:
            # Short secrets only as whole words, not to corrupt numbers like "1".
            content = re.sub(rf'(?<!\w){re.escape(value)}(?!\w)', '[REDACTED]', content)
    content = re.sub(r"-----BEGIN ([A-Z ]*PRIVATE KEY)-----.*?(?:-----END \1-----|$)",
                     "[REDACTED PRIVATE KEY]", content, flags=re.DOTALL)
    # Accepts "PVEAPIToken=user@realm!id=SECRET" and "Authorization: PVEAPIToken user@realm!id=SECRET".
    content = re.sub(r'(?i)PVEAPIToken(\s*[=:]\s*|\s+)[^\s"\']+', r'PVEAPIToken\1[REDACTED]', content)
    content = re.sub(r'(?i)\bBearer\s+[^\s"\']+', 'Bearer [REDACTED]', content)
    content = re.sub(
        r'(?i)(["\']?(?:password|api_key|token|token_value|private_key|ticket|CSRFPreventionToken|PVEAuthCookie)["\']?\s*[:=]\s*)'
        r'("[^"\n]*"|\'[^\'\n]*\'|[^\s,;}]+)',
        r'\1"[REDACTED]"', content)
    if directory.is_symlink():
        raise ValueError("Debug directory must not be a symlink.")
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    directory.chmod(0o700)
    fd, filename = tempfile.mkstemp(prefix='invalid-response-', suffix='.txt', dir=directory)
    with os.fdopen(fd, 'w', encoding='utf-8') as output:
        output.write(content[:100_000])
        if len(content) > 100_000:
            output.write('\n[DEBUG TRUNCATED AT 100000 CHARACTERS]\n')
    return Path(filename)
