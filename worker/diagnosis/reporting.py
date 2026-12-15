"""Private JSON export shared by Diagnosis operator interfaces."""
import json
import os

from .evidence import _scrub


def save_report(path, report):
    payload = json.dumps(_scrub(report), ensure_ascii=False, indent=2, allow_nan=False) + '\n'
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    # Never overwrite observations or follow a pre-existing output symlink.
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as stream:
        stream.write(payload)
