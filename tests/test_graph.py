"""
Run with: pytest tests/test_graph.py
Exercises the reasoner -> tools -> reasoner -> END routing with a scripted
fake model, so this needs no Bedrock access and no real Gateway/MCP tools.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "agent"))

from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel  # noqa: E402
from langchain_core.messages import AIMessage, HumanMessage  # noqa: E402
from langchain_core.tools import tool  # noqa: E402

from graph import build_graph  # noqa: E402


class ScriptedChatModel(FakeMessagesListChatModel):
    """FakeMessagesListChatModel plus a working bind_tools().

    The base class raises NotImplementedError on bind_tools() since real tool
    binding is provider-specific (it shapes the request sent to the actual
    model API). We don't need that here - these tests are about whether the
    graph correctly routes on tool_calls in the response, not about how a
    real model decides to produce them - so bind_tools is a no-op that
    returns the already-scripted model unchanged.
    """

    def bind_tools(self, tools, **kwargs):
        return self


@tool
def check_cloudwatch_alarms(namespace_prefix: str = "") -> dict:
    """Fake version of the Gateway-backed tool for routing tests."""
    return {"alarm_count": 1, "alarms": [{"alarm_name": "high-cpu-prod"}]}


def test_graph_ends_immediately_when_no_tool_call_requested():
    fake_llm = ScriptedChatModel(responses=[AIMessage(content="Nothing looks wrong right now.")])
    graph = build_graph(fake_llm, [check_cloudwatch_alarms])

    result = graph.invoke({"messages": [HumanMessage(content="Is everything ok?")]})

    assert result["messages"][-1].content == "Nothing looks wrong right now."
    # Only the reasoner ran - no tool round trip.
    assert len(result["messages"]) == 2  # human + ai


def test_graph_routes_through_tool_node_and_back():
    tool_call_message = AIMessage(
        content="",
        tool_calls=[{"name": "check_cloudwatch_alarms", "args": {}, "id": "call_1"}],
    )
    final_message = AIMessage(content="There's one active alarm: high-cpu-prod.")
    fake_llm = ScriptedChatModel(responses=[tool_call_message, final_message])

    graph = build_graph(fake_llm, [check_cloudwatch_alarms])
    result = graph.invoke({"messages": [HumanMessage(content="Any alarms firing?")]})

    # human -> ai (tool call) -> tool result -> ai (final)
    assert len(result["messages"]) == 4
    assert result["messages"][-1].content == "There's one active alarm: high-cpu-prod."
    tool_message = result["messages"][2]
    assert tool_message.name == "check_cloudwatch_alarms"
    assert "high-cpu-prod" in tool_message.content


def test_system_prompt_is_injected_without_mutating_caller_state():
    """The reasoner prepends a SystemMessage but shouldn't leak it into the
    returned state - LangGraph only persists what the node returns, and our
    node returns {"messages": [response]}, not the full prompt it built."""
    fake_llm = ScriptedChatModel(responses=[AIMessage(content="ok")])
    graph = build_graph(fake_llm, [check_cloudwatch_alarms])

    result = graph.invoke({"messages": [HumanMessage(content="hello")]})

    roles = [type(m).__name__ for m in result["messages"]]
    assert "SystemMessage" not in roles
