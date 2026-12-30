import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.dialects import postgresql

from app.repositories.conversation_repository import SQLAlchemyConversationRepository
from shared.interfaces.conversation_repository import ConversationAccessError


def test_load_checks_owner_locks_and_orders_history():
    session = AsyncMock(spec=AsyncSession)
    owner, conversation = uuid4(), uuid4()
    session.scalar.return_value = SimpleNamespace(id=conversation)
    result = MagicMock()
    result.all.return_value = [SimpleNamespace(sender='assistant', text='How many UEs?'),
                               SimpleNamespace(sender='user', text='5G network')]
    session.scalars.return_value = result
    history = asyncio.run(SQLAlchemyConversationRepository(session).load(owner, conversation))
    ownership = session.scalar.await_args.args[0]
    compiled = ownership.compile(dialect=postgresql.dialect())
    assert owner in compiled.params.values() and conversation in compiled.params.values()
    assert 'FOR UPDATE NOWAIT' in str(compiled)
    query = str(session.scalars.await_args.args[0])
    assert 'messages.conversation_id' in query and 'ORDER BY' in query and 'LIMIT' in query
    assert [(m.role,m.content) for m in history] == [('user','5G network'),('assistant','How many UEs?')]
    session.commit.assert_not_awaited()


def test_denied_owner_does_not_read_or_write_messages():
    session = AsyncMock(spec=AsyncSession)
    session.scalar.return_value = None
    repo = SQLAlchemyConversationRepository(session)
    with pytest.raises(ConversationAccessError):
        asyncio.run(repo.load(uuid4(), uuid4()))
    with pytest.raises(ConversationAccessError):
        asyncio.run(repo.append_turn(uuid4(), uuid4(), 'x','y'))
    session.scalars.assert_not_awaited()
    session.add_all.assert_not_called()
