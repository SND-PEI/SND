# Protótipo do Planner

`agent.py` é a base inicial do agente: carrega o `.env` da raiz e faz uma
chamada à Responses API. Ainda não tem ferramentas, memória entre execuções,
integração NuExtract, saída NetworkSpec ou validação técnica. O resultado é
texto para discussão, não um plano pronto a executar.

## Executar

Na raiz do repositório, com Python 3.11 ou superior:

```bash
source .venv/bin/activate
python -m pip install -r worker/planner/requirements.txt
```

No `.env`, mantém `OPENAI_API_KEY` e acrescenta `OPENAI_MODEL` com o ID de um
modelo disponível na tua conta e compatível com a Responses API. Nunca
copies a chave para `.env.example`.

```bash
python -m worker.planner.agent "Quero uma rede 5G com dois UEs."
```

Sem o argumento de texto, o programa pede o pedido no terminal. Podes
substituir o modelo configurado usando `--model ID_DO_MODELO`.
`python -m worker.planner.agent --help` mostra a ajuda sem chamadas à API.

Cada execução com um pedido faz uma chamada paga, com limite de 1500 tokens
de saída, timeout de 60 segundos e sem retries automáticos. O custo depende
do modelo e dos tokens usados; o limite não é um orçamento monetário.
O texto é enviado à OpenAI. Não são enviados ficheiros do repositório ou
conteúdos do `.env` como contexto; a chave é usada apenas para autenticação.

## Testes sem chamadas pagas

```bash
python -m pytest tests/test_planner_agent.py -q
```

Os testes usam um cliente simulado e não leem a chave real.
