"""CLI de consulta e conversa do Planner."""
import argparse
import asyncio
import sys
from pathlib import Path
from uuid import UUID

from dotenv import load_dotenv
from sqlalchemy.exc import SQLAlchemyError

from shared.interfaces.conversation_repository import ConversationAccessError
from shared.models.planner_history import HistoryMessage
from shared.models.plugin import PluginMetadata
from .agent import PlannerAgent
from .debug import DEFAULT_DEBUG_DIR
from .client import PlannerError, SkynetClient, SkynetSettings
from .conversation import PlannerConversation
from .plugins import InMemoryPluginRepository, RegistryError, create_registry


async def demo_registry(with_rag: bool = False):
    """Catálogo em memória (Proxmox e, opcionalmente, RAG), sem BD."""
    records = [PluginMetadata(
        plugin_id="proxmox", name="Proxmox", description="Observed resources",
        version="1.0.0", enabled=True,
    )]
    if with_rag:
        records.append(PluginMetadata(plugin_id="rag", name="RAG", description="Technical documentation",
                                      version="1.0.0", enabled=True))
    registry = create_registry(InMemoryPluginRepository(records))
    await registry.load()
    return registry


async def run(request: str | None, demo_proxmox: bool, *, user_id: UUID | None = None,
              conversation_id: UUID | None = None, chat: bool = False, with_rag: bool = False, planning: bool = False, debug: bool = False) -> str:
    client = SkynetClient(SkynetSettings.from_env())
    engine = None
    try:
        if demo_proxmox:
            if user_id is not None or conversation_id is not None:
                raise PlannerError("Database conversation IDs cannot be used in demo mode.")
            registry = await demo_registry(with_rag)
        else:
            try:
                from app.db.session import AsyncSessionLocal, engine
                from app.repositories.plugin_repository import SQLAlchemyPluginRepository
                from app.repositories.conversation_repository import SQLAlchemyConversationRepository
            except (ImportError, KeyError, ValueError):
                raise PlannerError("Configure DATABASE_URL and PYTHONPATH=backend:. for database mode.") from None
            async with AsyncSessionLocal() as session:
                registry = create_registry(SQLAlchemyPluginRepository(session))
                await registry.load()
        if conversation_id is not None and user_id is None:
            raise PlannerError("--conversation-id requires --user-id.")
        agent = PlannerAgent(client, registry, **({"debug_dir": DEFAULT_DEBUG_DIR} if debug else {}))
        history: list[HistoryMessage] = []
        current = request
        if chat:
            print("Conversa do Planner. Escreve /sair para terminar.", flush=True)
            if user_id is None:
                print("Histórico apenas nesta sessão; não será guardado na BD.", flush=True)
        while True:
            if current is None:
                if not chat:
                    raise PlannerError("A request is required.")
                try:
                    current = input("Tu: ").strip()
                except EOFError:
                    return ""
                if current == "/sair":
                    return ""
                if not current:
                    current = None
                    continue
            if user_id is not None:
                async with AsyncSessionLocal() as session:
                    async with session.begin():
                        conversation = PlannerConversation(agent, SQLAlchemyConversationRepository(session))
                        reply = await conversation.run(user_id, current, conversation_id, planning=planning)
                    # Só publicar o ID/resposta após o commit ter sucesso.
                    conversation_id = reply.conversation_id
                    answer = reply.text
                print(f"Conversation ID: {conversation_id}", flush=True)
            else:
                if planning:
                    result = await agent.plan(current, history=history)
                    answer = result.model_dump_json(indent=2)
                else:
                    answer = await agent.run(current, history=history)
                history.extend([HistoryMessage(role="user", content=current),
                                HistoryMessage(role="assistant", content=answer)])
                history = history[-40:]
            if not chat:
                return answer
            print(f"Planner: {answer}\n", flush=True)
            current = None
    finally:
        if engine is not None:
            await engine.dispose()


def main() -> int:
    parser = argparse.ArgumentParser(description="SND Planner: read-only tools and conversation history")
    parser.add_argument("request", nargs="?", help="Pedido em linguagem natural")
    parser.add_argument("--demo-proxmox", action="store_true",
                        help="Catálogo em memória; chamadas REAIS ao Skynet e Proxmox")
    parser.add_argument("--with-rag", action="store_true", help="Adicionar RAG ao catálogo de demonstração")
    parser.add_argument("--plan", action="store_true", help="Gerar NetworkSpec validado ou pedir esclarecimentos em JSON")
    parser.add_argument("--debug", action="store_true", help="Guardar respostas finais inválidas localmente em .planner-debug/")
    parser.add_argument("--chat", action="store_true", help="Conversa interativa no terminal")
    parser.add_argument("--user-id", type=UUID, help="Utilizador existente na BD (CLI administrativa local)")
    parser.add_argument("--conversation-id", type=UUID, help="Retomar conversa pertencente ao utilizador")
    args = parser.parse_args()
    if not args.request and not args.chat:
        parser.error("indica um pedido ou usa --chat")
    if args.conversation_id and not args.user_id:
        parser.error("--conversation-id exige --user-id")
    if args.with_rag and not args.demo_proxmox:
        parser.error("--with-rag exige --demo-proxmox; no modo BD, ativar o registo rag")
    if args.demo_proxmox and args.user_id:
        parser.error("--demo-proxmox não permite persistência por --user-id")
    load_dotenv(Path(__file__).resolve().parents[2] / ".env", override=False)
    try:
        answer = asyncio.run(run(args.request, args.demo_proxmox, user_id=args.user_id,
                                 conversation_id=args.conversation_id, chat=args.chat, with_rag=args.with_rag, planning=args.plan, debug=args.debug))
        if answer:
            print(answer)
    except (PlannerError, RegistryError, ConversationAccessError) as error:
        print(str(error), file=sys.stderr)
        return 1
    except SQLAlchemyError:
        print("Could not save/load conversation. Check the database or retry if it is busy.", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
