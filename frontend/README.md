# frontend

React (Vite) web app of SND: sign up / log in, chat with the Planner, deploy a
proposal, follow steps and checks, run Diagnostic and stop the network. All data
comes from the backend API under `/api/`.

In docker compose (see the main README) it is built and served by Nginx on
http://127.0.0.1:5173, which forwards `/api/` to the backend.

## develop

Needs the backend running on http://127.0.0.1:8000 (for example
`docker compose up -d db backend worker`).

```bash
cd frontend
npm install
npm run dev
```

## lint and tests

```bash
cd frontend
npm run lint
node --test tests/*.test.js
```

## test production build

```bash
cd frontend
npm run build
npm run preview
```
