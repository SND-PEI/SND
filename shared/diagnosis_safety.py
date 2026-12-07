"""Pure evidence redaction shared by runtime collection and persistence boundaries."""
import json
import re

MAX_OUTPUT_BYTES = 16_384
SECRET_KEY = re.compile(r'password|passwd|secret|token|api[_-]?key|authorization|private.?key|(^|_)(ki|opc|op)($|_)', re.I)
SECRET_VALUE = re.compile(
    r"(?i)\b(password|passwd|secret|token|api[_-]?key|ki|opc)\b[\"']?\s*[:=]\s*"
    r"(?:\"[^\"]*\"|'[^']*'|[^\s,;\"'}]+)")
BEARER = re.compile(r'(?i)\bBearer\s+[^\s,;"\x27]+')
PEM = re.compile(r'-----BEGIN [^-]*PRIVATE KEY-----.*?-----END [^-]*PRIVATE KEY-----', re.S)


def scrub(value):
    if isinstance(value, dict):
        return {key: '[REDACTED]' if SECRET_KEY.search(key) else scrub(item) for key, item in value.items()}
    if isinstance(value, list):
        return [scrub(item) for item in value]
    if isinstance(value, str):
        return BEARER.sub('Bearer [REDACTED]', SECRET_VALUE.sub(r'\1=[REDACTED]', PEM.sub('[REDACTED]', value)))
    return value


def bounded(value):
    """Never return truncated JSON that might look like complete observations."""
    try:
        raw = json.dumps(value, ensure_ascii=False, allow_nan=False)
        if len(raw.encode()) > MAX_OUTPUT_BYTES:
            return {'error': 'output_limit_exceeded'}
        result = scrub(value)
        if len(json.dumps(result, ensure_ascii=False, allow_nan=False).encode()) > MAX_OUTPUT_BYTES:
            return {'error': 'output_limit_exceeded'}
        return result
    except (TypeError, ValueError, RecursionError):
        return {'error': 'invalid_tool_output'}
