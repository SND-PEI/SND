# SND — Self Network Deployer

Describe a 5G laboratory network in plain language and SND plans it, deploys it on
Proxmox and checks that it works:

1. **Chat:** the Planner agent (Skynet LLM, Proxmox resources and RAG) turns the
   request into a validated `NetworkSpec` proposal.
2. **Deploy:** after the user approves it, the worker clones the VMs on Proxmox and
   configures Open5GS 2.8 and UERANSIM 3.3 with Ansible.
3. **Checks:** `snd-check` validates the network (NFs, registration, PDU sessions,
   slices, ping and optional iperf3).
4. **Diagnostic:** on demand, the Diagnosis agent explains failures from the
   recorded checks and logs.
5. **Stop:** deletes the deployment's VMs.

Two layouts are supported: **one VM** with everything (the default), or **three VMs**
with the core, the gNB and the UEs each on their own VM.

## Run the whole stack

Requirements: Docker with Compose, access to the Proxmox cluster (VPN) and to the
university Skynet/embedding APIs, and an SSH key pair for the SND VMs.

```bash
cp .env.example .env      # fill in Proxmox, Skynet, embeddings and SND_SSH_KEY; never commit it
docker compose up -d --build
```

| Service | What it does | Address |
|---|---|---|
| `frontend` | React app served by Nginx; `/api/` goes to the backend | http://127.0.0.1:5173 |
| `backend` | FastAPI; runs `alembic upgrade head` before starting | http://127.0.0.1:8000/docs |
| `worker` | builds the RAG index, then runs planning, deployment, stop and diagnosis jobs | — |
| `db` | PostgreSQL (users, conversations, jobs, specs, deployments, diagnoses) | internal only |

Open the frontend, create an account, describe the network in the chat
(for example *"Create a 5G lab network with 10 UEs"*), then **Deploy**, follow the
steps and checks, run **Diagnostic** if needed and **Stop** to delete the VMs.

After pulling new code, rebuild with `docker compose up -d --build`. The RAG index is
rebuilt automatically when the documents in `worker/rag/knowledge/` change; to force
it: `docker compose exec worker python -m worker.rag.index --force`.

Proxmox settings: [docs/proxmox.md](docs/proxmox.md).

## Documentation

| Topic | Where |
|---|---|
| REST API | [docs/api-contract.md](docs/api-contract.md) and Swagger at `/docs` |
| NetworkSpec v3 contract | [shared/models/README.md](shared/models/README.md), [shared/schemas/README.md](shared/schemas/README.md) |
| Planner agent | [worker/planner/README.md](worker/planner/README.md) |
| Plugins | [worker/planner/plugins/README.md](worker/planner/plugins/README.md) |
| RAG | [worker/rag/README.md](worker/rag/README.md) |
| Diagnosis | [docs/diagnosis.md](docs/diagnosis.md) |
| Proxmox | [docs/proxmox.md](docs/proxmox.md), [infrastructure/proxmox/README.md](infrastructure/proxmox/README.md) |
| Manual Open5GS/UERANSIM setup (reference) | [docs/runbook.md](docs/runbook.md) |
| Frontend development | [frontend/README.md](frontend/README.md) |

## Development without Docker

Python 3.12 or later, from the repository root. Fill in `.env` as above,
including the embedding settings, and use a PostgreSQL database reachable from the host:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
export DATABASE_URL='postgresql+psycopg://USER:PASSWORD@HOST:5432/DATABASE'
alembic upgrade head
python -m worker.rag.index                               # required before planning; rebuild after knowledge changes
python -m uvicorn app.main:app --app-dir backend --reload   # API
```

In another terminal, from the repository root, activate the same environment and
set the same database URL before starting the worker:

```bash
source .venv/bin/activate
export DATABASE_URL='postgresql+psycopg://USER:PASSWORD@HOST:5432/DATABASE'
PYTHONPATH=.:backend python -m worker.jobs
```

Tests, from the repository root:

```bash
python -m pytest -q tests backend/tests
(cd frontend && npm ci && npm run lint && node --test tests/*.test.js && npm run build)
```

## Planner from the command line

Useful to test the Planner without the web app. Run from the repository root with the
virtual environment active and `.env` filled in, as described in the
[Planner README](worker/planner/README.md). `--demo-proxmox` uses an in-memory plugin
catalog (no database), but the Proxmox and model calls are real.

```bash
# Ask about the current CPU, RAM and storage
python -m worker.planner --demo-proxmox "Consulta os recursos atuais de CPU, RAM e armazenamento."

# Chat with session-only history (/sair to quit), optionally with RAG
python -m worker.planner --demo-proxmox --with-rag --chat

# Generate validated NetworkSpec proposals (or clarification requests)
python -m worker.planner --demo-proxmox --with-rag --plan --chat

# Same, saving invalid model answers to .planner-debug/
python -m worker.planner --demo-proxmox --with-rag --plan --chat --debug

# One request, no chat
python -m worker.planner --demo-proxmox --with-rag --plan "Quero uma rede 5G de laboratório com 10 UEs. Escolhe os restantes parâmetros."

# All options
python -m worker.planner --help
```
