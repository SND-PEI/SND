# SND

## Run the API

Requires Python 3.11 or newer. Run these commands from the repository root:

```sh
python3 -m venv backend/.venv
source backend/.venv/bin/activate
python -m pip install -r requirements.txt
python -m uvicorn app.main:app --app-dir backend --reload
```

Keep the working directory at the repository root so both `app` and the shared
`shared.models` package are importable. On Windows, activate the environment
with `backend\.venv\Scripts\activate`.

Open http://127.0.0.1:8000/docs for Swagger or
http://127.0.0.1:8000/openapi.json for the OpenAPI contract.

The API currently declares 36 operations: 35 placeholders returning 501 for
valid inputs, plus `GET /health`, which returns 200. Invalid request bodies
return 422. No services, persistence or Worker communication are implemented.
Automated API contract tests are included in `backend/tests/test_api_contract.py`.

In Swagger, use **Try it out**, enter the request body or path parameters,
and select **Execute**. For example, configuration generation requires a
`spec_id` in the URL and `{"version": 1}` in the body. Canonical endpoint paths
have no trailing slash.

See [the API contract](docs/api-contract.md) for schemas and pending decisions.

## Run the automated tests

With the virtual environment activated, run from the repository root:

```sh
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

To run only the API tests: `python -m pytest backend/tests -q`.
The tests start the application in-process with FastAPI TestClient; no running
server, database, credentials or Worker is required. They verify the exact route
inventory, Swagger/OpenAPI schemas, 501 placeholders, 422 input validation,
partial updates, shared NetworkSpec integration, and the health response.
They do not verify future business logic or deployment behavior.
