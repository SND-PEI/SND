"""Guard destructive integration-test setup before connecting or resetting data."""
import os
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url


def reset_test_database(url):
    database = make_url(url).database or ""
    if not (database.startswith("test_") or database.endswith("_test")):
        raise RuntimeError("Test database name must start with test_ or end with _test")
    if os.environ.get("SND_ALLOW_TEST_DATABASE_RESET") != "1":
        raise RuntimeError("Set SND_ALLOW_TEST_DATABASE_RESET=1 only for a disposable test database")
    engine = create_engine(url)
    try:
        with engine.begin() as connection:
            if connection.scalar(text("SELECT current_database()")) != database:
                raise RuntimeError("Connected database differs from the selected test database")
            connection.execute(text("TRUNCATE users CASCADE"))
    finally:
        engine.dispose()
