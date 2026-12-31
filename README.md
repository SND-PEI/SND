<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/snd-logo-light.png">
    <img src="docs/images/snd-logo.png" alt="SND" height="130">
  </picture>
</p>

<h1 align="center">SND: Self Network Deployer</h1>

<p align="center">Describe a 5G network in plain language. SND plans it, deploys it and checks that it works.</p>

<p align="center">
  <img src="docs/images/atnog.png" alt="ATNoG" height="42">
  &nbsp;&nbsp;
  <img src="docs/images/it.png" alt="Instituto de Telecomunicações" height="42">
  &nbsp;&nbsp;
  <img src="docs/images/ua.png" alt="Universidade de Aveiro" height="42">
</p>

## Overview

Setting up a 5G lab network by hand means writing many configuration files that must all agree with each other.
SND does it from a request in a chat, such as:

> *Create a 5G network with 10 phones and two slices, one for video and one for sensors.*

1. **Plan:** an AI agent turns the request into a network plan, and code validates it.
2. **Approve:** you see the plan and decide. Nothing is deployed before that.
3. **Deploy:** SND creates the virtual machines on Proxmox and configures the network on them.
4. **Check:** it tests the running network: phones registered, data connections, slices and ping.
5. **Diagnose:** if something fails, a second agent reads the checks and logs and explains why.
6. **Stop:** one click deletes the virtual machines.

The network is real 5G software: [Open5GS](https://open5gs.org) is the core, and
[UERANSIM](https://github.com/aligungr/UERANSIM) simulates the antennas (gNBs) and the phones (UEs).

More about the project on our [website](https://mariosantoslp.github.io/SND-microsite/).

## What you can ask for

| Part | Options |
|---|---|
| **Radio** | Up to 11 gNBs, each with its own area (TAC) and operator (PLMN) |
| **UEs** | Up to 1024, in groups with their own slices, speed limit, fixed IPs, SIM key, IMEI or hidden IMSI |
| **Data networks** | Up to 15 DNNs, with or without internet, with simulated delay and loss, and rules for which ones can talk |
| **Core** | Several AMFs, SMFs and UPFs, encryption and integrity algorithms, TLS between the core programs |
| **Machines** | One VM with everything, or three: core, gNB and UEs. Several gNBs, AMFs or UPFs need the single VM |

## Architecture

```mermaid
flowchart LR
    user([User]) --> frontend

    subgraph docker [Docker Compose]
        frontend[Frontend<br/>React + Nginx] --> backend[Backend<br/>FastAPI]
        backend <--> db[(PostgreSQL)]
        db <--> worker
        subgraph worker [Worker]
            planner[Planner agent]
            deployment[Deployment<br/>Jinja2 + Ansible]
            diagnosis[Diagnosis agent]
        end
    end

    planner & diagnosis <--> llm[Skynet<br/>language model]
    deployment -->|creates VMs| proxmox[Proxmox]
    deployment -->|configures and checks| vms[Network VMs<br/>Open5GS + UERANSIM]
    diagnosis -->|reads logs| vms
    proxmox --> vms
```

The agents never write configuration files or change the network. The Planner only proposes a plan
(the [NetworkSpec](shared/models/README.md)), and the deployment code turns the approved plan into the configurations.

## Quick start

### Prerequisites

- Docker with Compose
- Access to the Proxmox cluster (through the VPN) and to the Skynet API
- An SSH key pair for the network VMs

### Configure

```bash
git clone https://github.com/SND-PEI/SND.git
cd SND
cp .env.example .env
```

Fill in these values in `.env` and never commit it. The others already have defaults.

| Variable | Value |
|---|---|
| `PROXMOX_HOST` | Address of the Proxmox server, with `https://` and the port |
| `PROXMOX_USERNAME`, `PROXMOX_PASSWORD` | Proxmox account ([an API token](docs/proxmox.md) also works) |
| `SKYNET_API_KEY` | Key of the Skynet API |
| `SND_SSH_KEY` | Full path to the private SSH key, with its `.pub` next to it |

### Run

```bash
docker compose up -d --build
```

Open http://127.0.0.1:5173, create an account and describe your network.
The API documentation is at http://127.0.0.1:8000/docs.

| To | Run |
|---|---|
| Update after pulling new code | `docker compose up -d --build` |
| See what the worker is doing | `docker compose logs -f worker` |
| Stop SND (it does not delete the network VMs) | `docker compose down` |

## Repository

| Folder | What it has |
|---|---|
| [`frontend/`](frontend/README.md) | Web app |
| `backend/` | REST API and database migrations |
| `worker/` | Agents, document search (RAG), configuration generator and deployment |
| `shared/` | NetworkSpec and the other models used by both the backend and the worker |
| `infrastructure/` | Ansible roles, Docker Compose and the reader of the free Proxmox resources |
| `docs/` | Guides |
| `tests/` | Tests, one folder per component |

## Documentation

| Topic | Guide |
|---|---|
| NetworkSpec, the network plan | [Models](shared/models/README.md), [JSON schema](shared/schemas/README.md) |
| Planner agent | [Planner](worker/planner/README.md), [plugins](worker/planner/plugins/README.md), [RAG](worker/rag/README.md) |
| Diagnosis agent | [Diagnosis](docs/diagnosis.md) |
| REST API | [API contract](docs/api-contract.md) |
| Proxmox | [Settings](docs/proxmox.md), [resource reader](infrastructure/proxmox/README.md) |
| Open5GS and UERANSIM by hand | [Runbook](docs/runbook.md) |

## Tests

The tests run outside Docker and need Python 3.12 and Node 22:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m pytest -q

cd frontend
npm ci
npm run lint
node --test tests/*.test.js
```

## Team

| Name | GitHub |
|---|---|
| Filipe Nogueira | [@FilipeNogue1ra](https://github.com/FilipeNogue1ra) |
| Francisco Santos | [@Kikokikolas](https://github.com/Kikokikolas) |
| João Morais | [@Bruhlin](https://github.com/Bruhlin) |
| Mario Santos | [@MarioSantosLP](https://github.com/MarioSantosLP) |
| Samuel Ramos | [@samuelmarcosramos](https://github.com/samuelmarcosramos) |

Supervisor: [Daniel Corujo](https://www.it.pt/Members/Index/1953)

Developed in the PEI course (Informatics Engineering Project) at the University of Aveiro, with ATNoG.
