import uuid

from sqlalchemy import func, select, update

from .BaseDataModel import BaseDataModel
from .db_schemes import Conversation, ConversationMessage


class ConversationModel(BaseDataModel):
    @classmethod
    async def create_instance(cls, db_client):
        return cls(db_client)

    async def create_conversation(self, project_id: int, department_id: int):
        conversation = Conversation(
            conversation_id=uuid.uuid4(),
            project_id=project_id,
            department_id=department_id,
        )
        async with self.db_client() as session:
            session.add(conversation)
            await session.commit()
            await session.refresh(conversation)
        return conversation

    async def create_conversation_with_turn(
        self,
        project_id: int,
        department_id: int,
        user_text: str,
        assistant_text: str,
    ):
        conversation = Conversation(
            conversation_id=uuid.uuid4(),
            project_id=project_id,
            department_id=department_id,
        )
        async with self.db_client() as session:
            async with session.begin():
                session.add(conversation)
                await session.flush()
                session.add_all(
                    [
                        ConversationMessage(
                            conversation_id=conversation.conversation_id,
                            role="user",
                            content=user_text,
                        ),
                        ConversationMessage(
                            conversation_id=conversation.conversation_id,
                            role="assistant",
                            content=assistant_text,
                        ),
                    ]
                )
                await session.execute(
                    update(Conversation)
                    .where(Conversation.conversation_id == conversation.conversation_id)
                    .values(updated_at=func.now())
                )
        return conversation

    async def get_conversation(self, conversation_id, project_id: int):
        async with self.db_client() as session:
            result = await session.execute(
                select(Conversation).where(
                    Conversation.conversation_id == conversation_id,
                    Conversation.project_id == project_id,
                )
            )
            return result.scalar_one_or_none()

    async def get_recent_messages(self, conversation_id, limit: int = 8):
        if limit < 1:
            return []

        async with self.db_client() as session:
            result = await session.execute(
                select(ConversationMessage)
                .where(ConversationMessage.conversation_id == conversation_id)
                .order_by(ConversationMessage.message_id.desc())
                .limit(limit)
            )
            messages = result.scalars().all()

        messages.reverse()
        return [
            {"role": item.role, "content": item.content}
            for item in messages
        ]

    async def append_turn(
        self,
        conversation_id,
        user_text: str,
        assistant_text: str,
    ):
        async with self.db_client() as session:
            async with session.begin():
                session.add_all(
                    [
                        ConversationMessage(
                            conversation_id=conversation_id,
                            role="user",
                            content=user_text,
                        ),
                        ConversationMessage(
                            conversation_id=conversation_id,
                            role="assistant",
                            content=assistant_text,
                        ),
                    ]
                )
                await session.execute(
                    update(Conversation)
                    .where(Conversation.conversation_id == conversation_id)
                    .values(updated_at=func.now())
                )