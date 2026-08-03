# Short-term memory only. AgentCore Memory also supports long-term
# strategies (SEMANTIC, SUMMARY, USER_PREFERENCE, EPISODIC) via a separate
# aws_bedrockagentcore_memory_strategy resource, which run an LLM extraction
# pass over stored events and need their own execution role. That's a real
# feature worth having in a longer-running on-call tool - it's what would let
# the agent recall "we saw this same alarm flap three times last month" - but
# it's also a second moving piece with its own cost and correctness surface,
# so it's deliberately out of scope for this walkthrough. Session-scoped
# history (memory_store.py's load_history/save_turn) is all this resource
# needs to back.
resource "aws_bedrockagentcore_memory" "this" {
  name                   = "${var.project_name}_memory"
  event_expiry_duration  = 30 # days a stored event stays in short-term memory
  description            = "Session-scoped conversation history for TriageCore."

  tags = var.tags
}
