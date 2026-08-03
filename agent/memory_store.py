"""
Thin wrapper around the AgentCore Memory SDK.

Design decision worth calling out: we do NOT use LangGraph's own checkpointer
(e.g. InMemorySaver) for conversation state. AgentCore Runtime scales sessions
to zero and can move you to a fresh microVM between calls, so anything held in
process memory disappears. AgentCore Memory is the durable side of the house —
every turn is written there, and we rebuild the LangGraph message list from it
on each invocation. Picking one source of truth for session state avoids a
class of bugs where the graph's local state and the "real" remote state drift
apart silently.

Verified against bedrock_agentcore==1.19.0 and the bedrock-agentcore service
model shipped in botocore (2024-02-28). The read path mirrors exactly what
MemorySessionManager.get_last_k_turns does internally: a stored turn's raw
payload is {"conversational": {"content": {"text": "..."}, "role": "USER"}},
and EventMessage wraps the inner "conversational" dict.
"""

from __future__ import annotations

import logging
from typing import List

from bedrock_agentcore.memory import MemorySessionManager
from bedrock_agentcore.memory.constants import ConversationalMessage, MessageRole
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage

logger = logging.getLogger(__name__)


class AgentMemory:
    """Session-scoped conversation history backed by AgentCore Memory."""

    def __init__(self, memory_id: str, region_name: str):
        self._manager = MemorySessionManager(memory_id=memory_id, region_name=region_name)

    def load_history(self, actor_id: str, session_id: str, max_turns: int = 8) -> List[BaseMessage]:
        """Rebuild a LangChain message list from the last N stored turns.

        A "turn" here is whatever was grouped by get_last_k_turns (it splits
        on USER messages), so we flatten turns back into a single ordered list.
        """
        try:
            turns = self._manager.get_last_k_turns(
                actor_id=actor_id,
                session_id=session_id,
                k=max_turns,
            )
        except Exception:
            # First message in a brand new session/actor pair - nothing stored yet.
            logger.info("No prior history for actor=%s session=%s", actor_id, session_id)
            return []

        messages: List[BaseMessage] = []
        for turn in turns:
            for event_message in turn:
                role = event_message.get("role")
                text = (event_message.get("content") or {}).get("text", "")
                if not text:
                    continue
                if role == MessageRole.USER.value:
                    messages.append(HumanMessage(content=text))
                elif role == MessageRole.ASSISTANT.value:
                    messages.append(AIMessage(content=text))
                # TOOL / OTHER roles are skipped for the prompt we rebuild -
                # the model doesn't need raw tool payloads replayed on every
                # turn, just the user/assistant narrative.
        return messages

    def save_turn(self, actor_id: str, session_id: str, user_text: str, assistant_text: str) -> None:
        """Persist one user/assistant exchange as a single stored turn."""
        self._manager.add_turns(
            actor_id=actor_id,
            session_id=session_id,
            messages=[
                ConversationalMessage(user_text, MessageRole.USER),
                ConversationalMessage(assistant_text, MessageRole.ASSISTANT),
            ],
        )
