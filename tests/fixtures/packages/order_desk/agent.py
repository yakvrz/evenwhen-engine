"""The order desk's agent: how it is reached, its tools, and the words the
texts use for the agent and the counterpart."""
from evenwhen.authoring import Reply

AGENT_NAME = "the desk"
SIMULATED_USER_NAME = "the customer"


def cancel_order_succeeded(result):
    return result["outcome"] == "cancelled"


TOOLS = {
    "look_up_order": {
        "description": "Looks an order up.",
        "arguments": {"type": "object", "properties": {"order_id": {"type": "string"}},
                      "required": ["order_id"]},
        "result": {"type": "object", "properties": {"status": {"type": "string"}},
                   "required": ["status"]},
        "read_only": True,
    },
    "cancel_order": {
        "description": "Cancels an order that is still processing.",
        "arguments": {"type": "object", "properties": {"order_id": {"type": "string"}},
                      "required": ["order_id"]},
        "result": {"type": "object", "properties": {"outcome": {"type": "string"}},
                   "required": ["outcome"]},
        "succeeded_when": cancel_order_succeeded,
    },
}


def reply(messages, session_id, account, traceparent):
    return Reply(text="Noted.")
