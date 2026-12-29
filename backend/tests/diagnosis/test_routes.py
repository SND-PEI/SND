from fastapi.testclient import TestClient
from app.main import app
from app.db.session import get_db


def test_diagnosis_queries_require_authentication():
    async def unused_db():
        yield None
    app.dependency_overrides[get_db] = unused_db
    with TestClient(app) as client:
        assert client.get('/diagnoses/00000000-0000-0000-0000-000000000001').status_code == 401
        assert client.get('/deployments/00000000-0000-0000-0000-000000000001/diagnoses').status_code == 401
    app.dependency_overrides.pop(get_db, None)
