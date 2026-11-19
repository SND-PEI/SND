# Docker local: PostgreSQL, FastAPI e frontend

Implementação do Issue #36, incluindo o frontend a pedido da equipa. Executar
os comandos a partir da raiz do repositório, com Docker Engine e Compose v2+
(ou v5) instalados. Não inicia Proxmox, Open5GS, UERANSIM ou workers.

## Primeira execução

```bash
cp -n .env.example .env.docker
openssl rand -hex 32
```

Guardar o valor gerado em `POSTGRES_PASSWORD` no `.env.docker`. Não substituir
um `.env.docker` já configurado. O `.env` existente do projeto fica intacto.
O exemplo tem a password vazia de propósito; Compose recusa iniciar sem ela.
Usar nomes de base/utilizador simples (letras, números, underscore) e password
URL-safe (letras, números, hífen, underscore); a URL é construída por interpolação,
sem escape automático de caracteres como `@`, `/`, `%` ou `:`.

```bash
docker compose --env-file .env.docker -f infrastructure/docker/compose.yaml config --quiet
docker compose --env-file .env.docker -f infrastructure/docker/compose.yaml up -d --build --wait
```

`config --quiet` valida sem imprimir as variáveis sensíveis. Não publicar a saída
de `config` sem essa opção. Apenas variáveis explicitamente enumeradas no Compose
são enviadas aos containers; não se envia todo o ficheiro de ambiente.

| Serviço | Endereço |
| --- | --- |
| Frontend (build estático servido por Nginx) | http://localhost:5173 |
| FastAPI | http://localhost:8000 |
| Swagger | http://localhost:8000/docs |
| Health da API | http://localhost:8000/health |
| PostgreSQL | `db:5432`, apenas na rede Docker |

BACKEND_PORT e FRONTEND_PORT permitem mudar as portas locais. As portas publicadas
estão limitadas a 127.0.0.1. A rede `database` é interna; só db e backend participam.
A rede `web` liga backend e frontend. O frontend não tem acesso direto à rede da BD.

O frontend atual continua a usar os mocks/localStorage existentes. Servi-lo no
Docker não implementa autenticação nem persistência. Nginx está preparado para
encaminhar `/api/...` para a API (removendo `/api`) sem CORS; por exemplo,
http://localhost:5173/api/health. O fallback de rotas suporta React Router.
Não foi alterada a lógica do frontend nem os endpoints.

## Configuração das imagens

- Backend: `python:3.11-slim-bookworm`, utilizador sem privilégios, `/app` como
  WORKDIR e `PYTHONPATH=/app/backend:/app`, para imports `app.*` e `shared.*`.
- O build parte da raiz e inclui backend, shared, requirements.txt e alembic.ini
  quando existir. `.dockerignore` usa uma lista positiva e exclui ambientes,
  caches, `.env`, chaves e outros segredos. Não são passados segredos como build args.
- PostgreSQL: `postgres:17-alpine`; volume nomeado `snd-local_postgres_data`.
  O nome de projeto `snd-local` isola esta stack de configurações anteriores.
- Frontend: Node 22 para `npm ci` e `npm run build`; Nginx 1.28 para servir dist.
- Mantiveram-se os intervalos do requirements.txt, acrescentando apenas as três
  dependências de BD com os mesmos intervalos do PR #46. O package-lock.json é
  respeitado por npm ci. As imagens têm versões explícitas, mas as tags e os
  intervalos Python recebem atualizações: o build não é um lock byte-a-byte.

## Operação

```bash
docker compose --env-file .env.docker -f infrastructure/docker/compose.yaml ps
docker compose --env-file .env.docker -f infrastructure/docker/compose.yaml logs --tail=100
docker compose --env-file .env.docker -f infrastructure/docker/compose.yaml stop
docker compose --env-file .env.docker -f infrastructure/docker/compose.yaml start
# Remover containers e rede, preservando o volume:
docker compose --env-file .env.docker -f infrastructure/docker/compose.yaml down
```

Após alterar código ou dependências, voltar a executar `up -d --build --wait`.
Não há bind mounts nem reload automático. Para entrar na base:

```bash
docker compose --env-file .env.docker -f infrastructure/docker/compose.yaml exec db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"'
```

## Verificar a ligação real à BD

O healthcheck PostgreSQL usa pg_isready; o backend espera por `service_healthy`.
O healthcheck do backend consulta /health, que só comprova que a API responde,
não a ligação à BD. O depends_on ordena o arranque, não recupera transações nem
reinicia automaticamente o backend quando a BD falha posteriormente.

```bash
curl --fail http://localhost:8000/health
curl --fail -o /dev/null http://localhost:8000/docs
curl --fail http://localhost:5173/api/health

docker compose --env-file .env.docker -f infrastructure/docker/compose.yaml exec -T backend python - <<'PY'
import asyncio
import os
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

async def check():
    engine = create_async_engine(os.environ['DATABASE_URL'])
    try:
        async with engine.connect() as connection:
            assert await connection.scalar(text('SELECT 1')) == 1
        print('PostgreSQL: SELECT 1 OK (async psycopg)')
    finally:
        await engine.dispose()

asyncio.run(check())
PY
```

A ligação usa a DATABASE_URL injetada, com driver postgresql+psycopg e hostname db.
Não imprime credenciais. Testa o acesso real mesmo antes da integração ORM.

Para testar persistência, criar um registo de teste numa tabela separada, reiniciar
com `restart`, consultar esse registo e remover apenas a tabela de teste. Não usar
`down -v` nesse teste. Parar/remover containers sem `-v` também preserva o volume.
Alterar POSTGRES_PASSWORD no ficheiro não altera a password de uma BD já inicializada.

## Alembic e dependência do PR #46

Na implementação deste Docker, PR #46 está aberto/draft, não integrado nesta
branch, e a migração inicial ainda está pendente. Não foram copiados modelos,
repositories ou interfaces do PR, nem geradas migrações.

Quando o trabalho for integrado e houver migrações revistas, reconstruir a imagem.
O contexto já inclui `alembic.ini` e `backend/alembic/` quando existirem. Executar
explicitamente, com os serviços a correr:

```bash
docker compose --env-file .env.docker -f infrastructure/docker/compose.yaml exec backend python -m alembic -c /app/alembic.ini upgrade head
docker compose --env-file .env.docker -f infrastructure/docker/compose.yaml exec backend python -m alembic -c /app/alembic.ini current
```

Sem alembic.ini estes comandos falham; sem revisões, upgrade head não cria o esquema
da aplicação. A criação/revisão da migração inicial continua a pertencer ao Samuel.
Não existe execução automática de revision --autogenerate ou upgrade no arranque.
A integração dos endpoints com a persistência também permanece fora desta tarefa.

## Reset explícito do ambiente de desenvolvimento

**Apaga todos os dados desta stack. Usar apenas quando se pretende esse reset:**

```bash
docker compose --env-file .env.docker -f infrastructure/docker/compose.yaml down -v
```

Referências: [Issue #36](https://github.com/SND-PEI/SND/issues/36),
[PR #46](https://github.com/SND-PEI/SND/pull/46) e
[ordem de arranque do Compose](https://docs.docker.com/compose/how-tos/startup-order/).

## Validação realizada nesta implementação

- Compose config --quiet e build: sucesso.
- up -d --wait: db, backend e frontend saudáveis, também após restart.
- HTTP 200: /health e /docs da API; raiz e rota /login do frontend; /api/health
  através do proxy Nginx.
- SELECT 1 via SQLAlchemy assíncrono/psycopg, executado no backend: sucesso.
- Registo numa tabela exclusiva de teste preservado após restart dos containers.
  A tabela foi removida depois da verificação; nenhum volume foi eliminado.
- Imports app e shared na imagem: sucesso. .env, .git e .venv ausentes de /app.
- 287 testes existentes passaram na imagem Python 3.11. Houve avisos de
  depreciação do TestClient e cache pytest sem permissão de escrita, sem falhas.
- Alembic instalado e executável; upgrade/current da aplicação não executados,
  porque alembic.ini e as revisões ainda não existem nesta branch.

Para repetir a suite existente sem copiar os testes para a imagem:

```bash
docker compose --env-file .env.docker -f infrastructure/docker/compose.yaml run --rm --no-deps \
  -v "$PWD/tests:/app/tests:ro" -v "$PWD/backend/tests:/app/backend/tests:ro" \
  backend python -m pytest tests backend/tests -q -p no:cacheprovider
```
