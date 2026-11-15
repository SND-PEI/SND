"""Primeiro protótipo do Planner, ainda sem ferramentas de infraestrutura."""

import argparse
import os
from pathlib import Path

from dotenv import load_dotenv
from openai import APIError, OpenAI


PROJECT_ROOT = Path(__file__).resolve().parents[2]
INSTRUCTIONS = """
És o assistente de planeamento do Self Network Deployer (SND).
Responde em português de Portugal e ajuda a esclarecer pedidos de redes 5G.
Nesta versão não tens acesso ao NuExtract, ao Proxmox, ao Resource Manager
ou ao Plugin Registry. Não afirmes ter consultado esses serviços.
Não inventes recursos disponíveis, plugins instalados ou resultados de execução.
Se faltar informação essencial, faz perguntas curtas. Distingue os dados
fornecidos pelo utilizador das tuas sugestões e suposições.
As respostas são rascunhos para discussão, não planos validados ou aprovados.
Não executes nem afirmes ter executado deployments.
""".strip()


def ask_planner(client: OpenAI, model: str, request: str) -> str:
    """Efetuar uma única chamada, sem ferramentas nem tentativas de correção."""
    if not request.strip():
        raise ValueError("O pedido não pode estar vazio.")

    response = client.responses.create(
        model=model,
        instructions=INSTRUCTIONS,
        input=request,
        max_output_tokens=1500,
        store=False,
    )
    if response.status != "completed":
        raise RuntimeError("A resposta não foi concluída. Não a uses como plano.")
    if not response.output_text.strip():
        raise RuntimeError("O modelo não devolveu uma resposta de texto.")
    return response.output_text


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("request", nargs="?", help="Pedido a enviar ao Planner")
    parser.add_argument("--model", help="Modelo da API; alternativa a OPENAI_MODEL")
    args = parser.parse_args()

    # Não depende da pasta atual e não substitui variáveis já exportadas.
    load_dotenv(PROJECT_ROOT / ".env", override=False)
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    model = (args.model or os.getenv("OPENAI_MODEL", "")).strip()
    if not api_key:
        parser.error("Preenche OPENAI_API_KEY no .env da raiz do projeto.")
    if not model:
        parser.error("Define OPENAI_MODEL no .env ou indica --model ID_DO_MODELO.")

    try:
        request = args.request if args.request is not None else input("Pedido: ")
        if not request.strip():
            raise ValueError("O pedido não pode estar vazio.")
        print(f"A consultar o modelo {model} (uma chamada à API)...")
        with OpenAI(api_key=api_key, timeout=60.0, max_retries=0) as client:
            print(ask_planner(client, model, request))
    except APIError:
        # Não imprimir a exceção completa: pode incluir detalhes do pedido.
        print("Falha na API. Verifica ligação, chave, saldo e acesso ao modelo.")
        return 1
    except (ValueError, RuntimeError) as error:
        print(str(error))
        return 1
    except (EOFError, KeyboardInterrupt):
        print("\nExecução interrompida.")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
