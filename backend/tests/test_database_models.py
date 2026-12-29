"""Database model and Alembic smoke tests that do not require PostgreSQL."""
import os
from pathlib import Path
import subprocess
import sys




def test_alembic_loads_from_project_root():
    root = Path(__file__).resolve().parents[2]
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    env["DATABASE_URL"] = "postgresql+psycopg://test:test@localhost/test"
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head", "--sql"],
        cwd=root, env=env, capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr
