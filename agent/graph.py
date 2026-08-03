"""
The agent itself. Deliberately small: one node that reasons and decides
whether to call a tool, one node that executes tool calls, a conditional
edge that loops between them until the model stops asking for tools.

Verified against langgraph==1.2.10. No checkpointer is attached here on
purpose - see memory_store.py for why session state lives in AgentCore
Memory instead of LangGraph's own persistence layer.
"""

from __future__ import annotations

from typing import List

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import SystemMessage
from langchain_core.tools import BaseTool
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode, tools_condition

SYSTEM_PROMPT = """You are TriageCore, a first-look assistant for on-call \
engineers investigating AWS infrastructure issues. You have read-only tools \
for checking CloudWatch alarm state and EC2 instance health.

Be concrete. When a tool returns data, state what it found before offering \
interpretation. If nothing is wrong, say so plainly instead of padding the \
answer. You cannot change infrastructure state - only report on it - so \
never imply you took an action like restarting or scaling something."""


def build_graph(llm: BaseChatModel, tools: List[BaseTool]):
    """Compile the StateGraph. Called once per invocation with that
    invocation's tool set (tools come from the Gateway and can change if the
    Gateway's targets change, so we don't cache the compiled graph globally).
    """
    llm_with_tools = llm.bind_tools(tools)

    def reasoner(state: MessagesState):
        messages = [SystemMessage(content=SYSTEM_PROMPT)] + state["messages"]
        response = llm_with_tools.invoke(messages)
        return {"messages": [response]}

    graph = StateGraph(MessagesState)
    graph.add_node("reasoner", reasoner)
    graph.add_node("tools", ToolNode(tools))

    graph.add_edge(START, "reasoner")
    graph.add_conditional_edges("reasoner", tools_condition, {"tools": "tools", END: END})
    graph.add_edge("tools", "reasoner")

    return graph.compile()
