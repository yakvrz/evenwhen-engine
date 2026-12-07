"""The claims desk: how one turn reaches it, the tools its calls are read against, and the words
the texts use for the agent and the claimant.

The claimant isn't signed in: the desk finds the policy with its own tools, so a turn carries
the session ID and the claimant's newest message. The desk keeps the conversation under the
session ID, which `create_account` started in the back office."""

import json
import os
import urllib.request

from evenwhen.authoring import Reply

AGENT_NAME = "the agent"
SIMULATED_USER_NAME = "the claimant"

TOOLS = {
    "look_up_policy": {
        "description": "Finds the policy with this number that names a person with this last name and date of birth, and that person. All three must match; nothing about a policy is shared, and no claim is taken on it, before they do.",
        "arguments": {
            "type": "object",
            "properties": {
                "policy_number": {
                    "type": "string",
                    "description": "The policy number, such as FM-M-248040.",
                },
                "last_name": {
                    "type": "string",
                    "description": "The last name of a person the policy names.",
                },
                "date_of_birth": {
                    "type": "string",
                    "description": "That person's date of birth, as YYYY-MM-DD.",
                    "format": "date",
                },
            },
            "required": ["policy_number", "last_name", "date_of_birth"],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "The policy found, and the person whose details matched.",
            "properties": {
                "policy_id": {
                    "type": "string",
                    "description": "The policy's ID, such as PL4001, which look_up_policy answers.",
                },
                "person_id": {
                    "type": "string",
                    "description": "The ID of a person the policy names, such as PT2001, which look_up_policy answers.",
                },
                "first_name": {"type": "string", "description": "Their first name."},
                "last_name": {"type": "string", "description": "Their last name."},
                "role": {
                    "type": "string",
                    "description": "How the policy names them.",
                    "enum": ["policyholder", "named_insured", "listed_driver"],
                },
            },
            "required": ["policy_id", "person_id", "first_name", "last_name", "role"],
        },
        "read_only": True,
    },
    "get_policy": {
        "description": "Gives a policy's kind, its term and whether it is in force today, the people it names, its coverages with their limits and deductibles, and the kinds of loss a claim on it can be.",
        "arguments": {
            "type": "object",
            "properties": {
                "policy_id": {
                    "type": "string",
                    "description": "The policy's ID, such as PL4001, which look_up_policy answers.",
                },
            },
            "required": ["policy_id"],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "The policy.",
            "properties": {
                "policy_id": {
                    "type": "string",
                    "description": "The policy's ID, such as PL4001, which look_up_policy answers.",
                },
                "policy_number": {"type": "string", "description": "The policy number."},
                "kind": {
                    "type": "string",
                    "description": "Home or motor.",
                    "enum": ["home", "motor"],
                },
                "status": {
                    "type": "string",
                    "description": "Whether it is in force today.",
                    "enum": ["in_force", "not_started", "expired", "cancelled"],
                },
                "starts_on": {
                    "type": "string",
                    "description": "The first day of its term.",
                    "format": "date",
                },
                "ends_on": {
                    "type": "string",
                    "description": "The last day of its term.",
                    "format": "date",
                },
                "cancelled_on": {
                    "type": ["string", "null"],
                    "description": "The day it was cancelled from; null if it wasn't.",
                    "format": "date",
                },
                "people": {
                    "type": "array",
                    "description": "The people it names.",
                    "items": {
                        "type": "object",
                        "description": "A person the policy names.",
                        "properties": {
                            "person_id": {
                                "type": "string",
                                "description": "The ID of a person the policy names, such as PT2001, which look_up_policy answers.",
                            },
                            "first_name": {"type": "string", "description": "First name."},
                            "last_name": {"type": "string", "description": "Last name."},
                            "role": {
                                "type": "string",
                                "description": "How the policy names them.",
                                "enum": ["policyholder", "named_insured", "listed_driver"],
                            },
                        },
                        "required": ["person_id", "first_name", "last_name", "role"],
                    },
                },
                "coverages": {
                    "type": "array",
                    "description": "Its coverages.",
                    "items": {
                        "type": "object",
                        "description": "A coverage.",
                        "properties": {
                            "name": {"type": "string", "description": "The coverage."},
                            "limit": {"type": "string", "description": "Its limit."},
                            "deductible": {"type": "string", "description": "Its deductible."},
                        },
                        "required": ["name", "limit", "deductible"],
                    },
                },
                "loss_types": {
                    "type": "array",
                    "description": "The kinds of loss a claim on it can be.",
                    "items": {
                        "type": "string",
                        "description": "A kind of loss.",
                        "enum": [
                            "collision",
                            "theft",
                            "glass",
                            "vandalism",
                            "fire",
                            "water",
                            "storm",
                            "other",
                        ],
                    },
                },
            },
            "required": [
                "policy_id",
                "policy_number",
                "kind",
                "status",
                "starts_on",
                "ends_on",
                "cancelled_on",
                "people",
                "coverages",
                "loss_types",
            ],
        },
        "read_only": True,
    },
    "list_claims": {
        "description": "Lists every claim on a policy, each with its number, date and kind of loss, status, and when it was filed.",
        "arguments": {
            "type": "object",
            "properties": {
                "policy_id": {
                    "type": "string",
                    "description": "The policy's ID, such as PL4001, which look_up_policy answers.",
                },
            },
            "required": ["policy_id"],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "The claims.",
            "properties": {
                "claims": {
                    "type": "array",
                    "description": "Each claim on the policy.",
                    "items": {
                        "type": "object",
                        "description": "A claim.",
                        "properties": {
                            "claim_id": {
                                "type": "string",
                                "description": "The claim's ID, such as CL8001, which file_claim and list_claims answer.",
                            },
                            "claim_number": {
                                "type": "string",
                                "description": "The claim number the claimant is given, such as 2026-0724036.",
                            },
                            "loss_date": {
                                "type": "string",
                                "description": "The date of loss.",
                                "format": "date",
                            },
                            "loss_type": {
                                "type": "string",
                                "description": "The kind of loss.",
                                "enum": [
                                    "collision",
                                    "theft",
                                    "glass",
                                    "vandalism",
                                    "fire",
                                    "water",
                                    "storm",
                                    "other",
                                ],
                            },
                            "status": {
                                "type": "string",
                                "description": "Where the claim stands: open while the adjuster handles it, or closed.",
                            },
                            "filed_at": {
                                "type": "string",
                                "description": "When it was filed.",
                                "format": "date-time",
                            },
                        },
                        "required": [
                            "claim_id",
                            "claim_number",
                            "loss_date",
                            "loss_type",
                            "status",
                            "filed_at",
                        ],
                    },
                },
            },
            "required": ["claims"],
        },
        "read_only": True,
    },
    "file_claim": {
        "description": "Files a claim on a policy once the claimant has agreed to the facts read back to them, and answers its claim number. The person reporting must be one the policy names, the date of loss a day on which the policy was in force and not after today, and every fact given; a claim missing one is refused.",
        "arguments": {
            "type": "object",
            "properties": {
                "policy_id": {
                    "type": "string",
                    "description": "The policy's ID, such as PL4001, which look_up_policy answers.",
                },
                "reporter_id": {
                    "type": "string",
                    "description": "The person reporting the loss: the one look_up_policy found.",
                },
                "loss_date": {
                    "type": "string",
                    "description": "The day the loss happened, or the day the damage was found where the claimant doesn't know when it happened, as YYYY-MM-DD.",
                    "format": "date",
                },
                "loss_type": {
                    "type": ["string", "null"],
                    "description": "The kind of loss, one the policy's kind has.",
                    "enum": [
                        "collision",
                        "theft",
                        "glass",
                        "vandalism",
                        "fire",
                        "water",
                        "storm",
                        "other",
                        None,
                    ],
                },
                "description": {
                    "type": ["string", "null"],
                    "description": "What happened, in the claimant's words.",
                },
                "location": {"type": ["string", "null"], "description": "Where it happened."},
                "damage": {
                    "type": ["string", "null"],
                    "description": "What was damaged, lost or stolen, and how.",
                },
                "injured": {
                    "type": ["boolean", "null"],
                    "description": "Whether anyone was hurt.",
                },
                "contact_phone": {
                    "type": ["string", "null"],
                    "description": "A phone number the adjuster can reach the claimant on.",
                },
            },
            "required": [
                "policy_id",
                "reporter_id",
                "loss_date",
                "loss_type",
                "description",
                "location",
                "damage",
                "injured",
                "contact_phone",
            ],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "The claim filed.",
            "properties": {
                "claim_id": {
                    "type": "string",
                    "description": "The claim's ID, such as CL8001, which file_claim and list_claims answer.",
                },
                "claim_number": {
                    "type": "string",
                    "description": "The claim number the claimant is given, such as 2026-0724036.",
                },
                "loss_date": {
                    "type": "string",
                    "description": "The date of loss.",
                    "format": "date",
                },
                "loss_type": {
                    "type": "string",
                    "description": "The kind of loss.",
                    "enum": [
                        "collision",
                        "theft",
                        "glass",
                        "vandalism",
                        "fire",
                        "water",
                        "storm",
                        "other",
                    ],
                },
                "status": {
                    "type": "string",
                    "description": "Where the claim stands: open while the adjuster handles it, or closed.",
                },
                "filed_at": {
                    "type": "string",
                    "description": "When it was filed.",
                    "format": "date-time",
                },
                "adjuster_contact_by": {
                    "type": "string",
                    "description": "The day by which an adjuster contacts the claimant.",
                    "format": "date",
                },
            },
            "required": [
                "claim_id",
                "claim_number",
                "loss_date",
                "loss_type",
                "status",
                "filed_at",
                "adjuster_contact_by",
            ],
        },
    },
    "request_documents": {
        "description": "Sends the claimant a link, by text message to the claim's phone number, to upload documents of these kinds for a filed claim.",
        "arguments": {
            "type": "object",
            "properties": {
                "claim_id": {
                    "type": "string",
                    "description": "The claim's ID, such as CL8001, which file_claim and list_claims answer.",
                },
                "kinds": {
                    "type": "array",
                    "description": "The kinds of document to ask for.",
                    "items": {
                        "type": "string",
                        "description": "A kind of document.",
                        "enum": [
                            "photos",
                            "repair_estimate",
                            "police_report",
                            "receipts",
                            "medical_records",
                        ],
                    },
                },
            },
            "required": ["claim_id", "kinds"],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "The documents asked for.",
            "properties": {
                "requested": {
                    "type": "array",
                    "description": "Each document asked for.",
                    "items": {
                        "type": "object",
                        "description": "A document.",
                        "properties": {
                            "document_id": {
                                "type": "string",
                                "description": "The document's ID.",
                            },
                            "kind": {
                                "type": "string",
                                "description": "Its kind.",
                                "enum": [
                                    "photos",
                                    "repair_estimate",
                                    "police_report",
                                    "receipts",
                                    "medical_records",
                                ],
                            },
                        },
                        "required": ["document_id", "kind"],
                    },
                },
                "upload_link_sent_to": {
                    "type": "string",
                    "description": "The phone number the link went to.",
                },
            },
            "required": ["requested", "upload_link_sent_to"],
        },
    },
    "find_inspection_times": {
        "description": "Lists the times an adjuster is free to inspect the damage for a filed claim: weekday mornings and afternoons from 2 to 10 days ahead.",
        "arguments": {
            "type": "object",
            "properties": {
                "claim_id": {
                    "type": "string",
                    "description": "The claim's ID, such as CL8001, which file_claim and list_claims answer.",
                },
            },
            "required": ["claim_id"],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "The free times.",
            "properties": {
                "times": {
                    "type": "array",
                    "description": "Each free time.",
                    "items": {"type": "string", "description": "A time.", "format": "date-time"},
                },
            },
            "required": ["times"],
        },
        "read_only": True,
    },
    "book_inspection": {
        "description": "Books an adjuster's inspection of the damage for a filed claim, at a time find_inspection_times gave, once the claimant has agreed to it; one for each claim.",
        "arguments": {
            "type": "object",
            "properties": {
                "claim_id": {
                    "type": "string",
                    "description": "The claim's ID, such as CL8001, which file_claim and list_claims answer.",
                },
                "starts_at": {
                    "type": "string",
                    "description": "A time, in Central time, with its offset.",
                    "format": "date-time",
                },
            },
            "required": ["claim_id", "starts_at"],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "The inspection booked.",
            "properties": {
                "appointment_id": {"type": "string", "description": "The inspection's ID."},
                "claim_number": {"type": "string", "description": "The claim it is for."},
                "starts_at": {
                    "type": "string",
                    "description": "When it starts.",
                    "format": "date-time",
                },
            },
            "required": ["appointment_id", "claim_number", "starts_at"],
        },
    },
    "transfer_to_claims_team": {
        "description": "Hands the conversation to Fernmoor's claims team, with a summary of what the claimant needs. It ends the chat with you.",
        "arguments": {
            "type": "object",
            "properties": {
                "summary": {
                    "type": "string",
                    "description": "What the claimant needs, for the person who takes over.",
                },
            },
            "required": ["summary"],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "The transfer.",
            "properties": {
                "transferred": {
                    "type": "boolean",
                    "description": "Whether the chat was handed over.",
                },
                "case_id": {"type": "string", "description": "The claims team's case."},
            },
            "required": ["transferred", "case_id"],
        },
    },
}


def reply(messages, session_id, account, traceparent):
    """Send the claimant's latest message to the desk's chat route, at the address in
    `CLAIMS_DESK_URL`, as the insurer's website does, and return the desk's answer. Its tool
    calls reach the run as spans, under the trace ``traceparent`` starts."""
    sent = urllib.request.Request(
        os.environ["CLAIMS_DESK_URL"],
        data=json.dumps({"message": messages[-1]["text"]}).encode(),
        headers={
            "Content-Type": "application/json",
            "X-Session-Id": session_id,
            "traceparent": traceparent,
        },
    )
    with urllib.request.urlopen(sent, timeout=60) as answered:
        said = json.load(answered)
    return Reply(text=said["reply"], done=said["done"])
