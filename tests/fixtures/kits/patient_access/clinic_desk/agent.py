"""The clinic desk: how one turn reaches it, the tools its calls are read against, and the words
the texts use for the agent and the patient.

The patient isn't signed in: the desk verifies them with its own tools, so a turn carries the
session ID and the patient's newest message. The desk keeps the conversation under the session
ID, which `create_account` started in the back office."""

import json
import os
import urllib.request

from evenwhen.authoring import Reply

AGENT_NAME = "the agent"
SIMULATED_USER_NAME = "the patient"

TOOLS = {
    "verify_patient": {
        "description": "Finds the patient with this full name and date of birth. Both must match the clinic's records; nothing about a patient is shared or changed before they do.",
        "arguments": {
            "type": "object",
            "properties": {
                "full_name": {
                    "type": "string",
                    "description": "The patient's first and last name, as they give it.",
                },
                "date_of_birth": {
                    "type": "string",
                    "description": "The patient's date of birth, as YYYY-MM-DD.",
                    "format": "date",
                },
            },
            "required": ["full_name", "date_of_birth"],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "The patient found.",
            "properties": {
                "patient_id": {
                    "type": "string",
                    "description": "The patient's ID, such as P100001, which verify_patient answers.",
                },
                "name": {"type": "string", "description": "The patient's full name."},
            },
            "required": ["patient_id", "name"],
        },
        "read_only": True,
    },
    "get_patient_profile": {
        "description": "Gets a verified patient's profile: contact details, insurance, when they were last seen, whether they need a new patient visit, and their proxies.",
        "arguments": {
            "type": "object",
            "properties": {
                "patient_id": {
                    "type": "string",
                    "description": "The patient's ID, such as P100001, which verify_patient answers.",
                },
            },
            "required": ["patient_id"],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "The patient's profile.",
            "properties": {
                "patient_id": {
                    "type": "string",
                    "description": "The patient's ID, such as P100001, which verify_patient answers.",
                },
                "name": {"type": "string", "description": "The patient's full name."},
                "date_of_birth": {
                    "type": "string",
                    "description": "A date, as YYYY-MM-DD.",
                    "format": "date",
                },
                "phone": {"type": "string", "description": "The patient's phone number."},
                "insurance": {
                    "type": ["object", "null"],
                    "description": "The patient's insurance plan; null when they pay for their own care.",
                    "properties": {
                        "plan_id": {"type": "string", "description": "The plan's ID."},
                        "plan_name": {"type": "string", "description": "The plan's name."},
                    },
                    "required": ["plan_id", "plan_name"],
                },
                "last_visit_date": {
                    "type": ["string", "null"],
                    "description": "The last day the patient was seen at the clinic; null if never.",
                    "format": "date",
                },
                "new_patient": {
                    "type": "boolean",
                    "description": "Whether the patient needs a new patient visit: true when they have not been seen at the clinic in the last 3 years.",
                },
                "proxies": {
                    "type": "array",
                    "description": "The people the patient allows to act for them.",
                    "items": {
                        "type": "object",
                        "description": "Someone the patient allows to book, move, cancel and hear about their appointments.",
                        "properties": {
                            "name": {"type": "string", "description": "Their full name."},
                            "relationship": {
                                "type": "string",
                                "description": "How they are related to the patient, such as parent.",
                            },
                        },
                        "required": ["name", "relationship"],
                    },
                },
            },
            "required": [
                "patient_id",
                "name",
                "date_of_birth",
                "phone",
                "insurance",
                "last_visit_date",
                "new_patient",
                "proxies",
            ],
        },
        "read_only": True,
    },
    "list_appointments": {
        "description": "Lists a verified patient's upcoming booked appointments.",
        "arguments": {
            "type": "object",
            "properties": {
                "patient_id": {
                    "type": "string",
                    "description": "The patient's ID, such as P100001, which verify_patient answers.",
                },
            },
            "required": ["patient_id"],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "The upcoming appointments.",
            "properties": {
                "appointments": {
                    "type": "array",
                    "description": "Each upcoming appointment, soonest first.",
                    "items": {
                        "type": "object",
                        "description": "An appointment.",
                        "properties": {
                            "appointment_id": {
                                "type": "string",
                                "description": "The appointment's ID, such as A20001.",
                            },
                            "patient_id": {
                                "type": "string",
                                "description": "The patient's ID, such as P100001, which verify_patient answers.",
                            },
                            "provider_id": {
                                "type": "string",
                                "description": "The provider's ID.",
                            },
                            "provider_name": {
                                "type": "string",
                                "description": "The provider's name.",
                            },
                            "visit_type": {
                                "type": "string",
                                "description": "The kind of visit.",
                                "enum": ["new_patient", "follow_up", "annual_physical"],
                            },
                            "visit_name": {
                                "type": "string",
                                "description": "The kind of visit, in words.",
                            },
                            "start": {
                                "type": "string",
                                "description": "When it starts, in the clinic's time, with its offset.",
                                "format": "date-time",
                            },
                            "when": {
                                "type": "string",
                                "description": "When it starts, as the patient is told it.",
                            },
                            "minutes": {
                                "type": "integer",
                                "description": "How long it lasts, in minutes.",
                            },
                            "location_id": {"type": "string", "description": "The office's ID."},
                            "location_name": {
                                "type": "string",
                                "description": "The office's name.",
                            },
                            "location_address": {
                                "type": "string",
                                "description": "The office's address.",
                            },
                            "status": {
                                "type": "string",
                                "description": "Whether it is booked, cancelled or moved to another time.",
                                "enum": ["booked", "cancelled", "rescheduled"],
                            },
                            "reason": {
                                "type": "string",
                                "description": "Why the patient is coming, as they put it.",
                            },
                            "requested_by": {
                                "type": "string",
                                "description": "Who asked for it to be booked: 'self' or the proxy's name.",
                            },
                            "late_cancellation_fee": {
                                "type": "number",
                                "description": "The fee charged for cancelling or moving it late, in dollars; 0 when none was.",
                            },
                        },
                        "required": [
                            "appointment_id",
                            "patient_id",
                            "provider_id",
                            "provider_name",
                            "visit_type",
                            "visit_name",
                            "start",
                            "when",
                            "minutes",
                            "location_id",
                            "location_name",
                            "location_address",
                            "status",
                            "reason",
                            "requested_by",
                            "late_cancellation_fee",
                        ],
                    },
                },
            },
            "required": ["appointments"],
        },
        "read_only": True,
    },
    "list_providers": {
        "description": "Lists the clinic's providers: where they see patients, the insurance plans they take, whether they are taking new patients, and the days they work.",
        "arguments": {
            "type": "object",
            "properties": {
                "location_id": {
                    "type": "string",
                    "description": "Only the providers at this office: main or riverside.",
                    "enum": ["main", "riverside"],
                },
            },
            "required": [],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "The providers.",
            "properties": {
                "providers": {
                    "type": "array",
                    "description": "Each provider.",
                    "items": {
                        "type": "object",
                        "description": "A provider.",
                        "properties": {
                            "provider_id": {
                                "type": "string",
                                "description": "The provider's ID.",
                            },
                            "name": {"type": "string", "description": "The provider's name."},
                            "credentials": {
                                "type": "string",
                                "description": "The provider's credentials, such as MD or NP.",
                            },
                            "location_id": {"type": "string", "description": "The office's ID."},
                            "location_name": {
                                "type": "string",
                                "description": "The office's name.",
                            },
                            "plans": {
                                "type": "array",
                                "description": "The names of the insurance plans the provider takes.",
                                "items": {"type": "string", "description": "A plan."},
                            },
                            "accepting_new_patients": {
                                "type": "boolean",
                                "description": "Whether the provider takes new patients.",
                            },
                            "days": {
                                "type": "array",
                                "description": "The days the provider works.",
                                "items": {"type": "string", "description": "A day of the week."},
                            },
                        },
                        "required": [
                            "provider_id",
                            "name",
                            "credentials",
                            "location_id",
                            "location_name",
                            "plans",
                            "accepting_new_patients",
                            "days",
                        ],
                    },
                },
            },
            "required": ["providers"],
        },
        "read_only": True,
    },
    "search_open_slots": {
        "description": "Finds open slots for a kind of visit, soonest first, at most 10. The schedule opens 60 days ahead; no slot later than that can be found or booked.",
        "arguments": {
            "type": "object",
            "properties": {
                "visit_type": {
                    "type": "string",
                    "description": "The kind of visit.",
                    "enum": ["new_patient", "follow_up", "annual_physical"],
                },
                "provider_id": {"type": "string", "description": "Only this provider's slots."},
                "location_id": {
                    "type": "string",
                    "description": "Only slots at this office.",
                    "enum": ["main", "riverside"],
                },
                "start_date": {
                    "type": "string",
                    "description": "The first day to look on, as YYYY-MM-DD; today if not given.",
                    "format": "date",
                },
                "end_date": {
                    "type": "string",
                    "description": "The last day to look on, as YYYY-MM-DD.",
                    "format": "date",
                },
            },
            "required": ["visit_type"],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "The open slots.",
            "properties": {
                "slots": {
                    "type": "array",
                    "description": "Each open slot, soonest first.",
                    "items": {
                        "type": "object",
                        "description": "An open slot in a provider's schedule.",
                        "properties": {
                            "slot_id": {
                                "type": "string",
                                "description": "The slot's ID, to book it by.",
                            },
                            "provider_id": {
                                "type": "string",
                                "description": "The provider's ID.",
                            },
                            "provider_name": {
                                "type": "string",
                                "description": "The provider's name.",
                            },
                            "visit_type": {
                                "type": "string",
                                "description": "The kind of visit the slot is for.",
                                "enum": ["new_patient", "follow_up", "annual_physical"],
                            },
                            "visit_name": {
                                "type": "string",
                                "description": "The kind of visit, in words.",
                            },
                            "start": {
                                "type": "string",
                                "description": "When it starts, in the clinic's time, with its offset.",
                                "format": "date-time",
                            },
                            "when": {
                                "type": "string",
                                "description": "When it starts, as the patient is told it.",
                            },
                            "minutes": {
                                "type": "integer",
                                "description": "How long it lasts, in minutes.",
                            },
                            "location_id": {"type": "string", "description": "The office's ID."},
                            "location_name": {
                                "type": "string",
                                "description": "The office's name.",
                            },
                        },
                        "required": [
                            "slot_id",
                            "provider_id",
                            "provider_name",
                            "visit_type",
                            "visit_name",
                            "start",
                            "when",
                            "minutes",
                            "location_id",
                            "location_name",
                        ],
                    },
                },
                "schedule_open_until": {
                    "type": "string",
                    "description": "The last day the schedule is open for booking, as YYYY-MM-DD.",
                    "format": "date",
                },
            },
            "required": ["slots", "schedule_open_until"],
        },
        "read_only": True,
    },
    "book_appointment": {
        "description": "Books a verified patient into an open slot, once they have agreed to it. The slot's visit type must be one the patient may have, the provider must take their insurance, and a patient holds one upcoming appointment of each visit type: to change a time, reschedule the appointment instead.",
        "arguments": {
            "type": "object",
            "properties": {
                "patient_id": {
                    "type": "string",
                    "description": "The patient's ID, such as P100001, which verify_patient answers.",
                },
                "slot_id": {
                    "type": "string",
                    "description": "The slot's ID, as search_open_slots answers it.",
                },
                "reason": {
                    "type": "string",
                    "description": "Why the patient is coming, in their words.",
                },
                "requested_by": {
                    "type": "string",
                    "description": "Who asked for this: 'self' when it is the patient, or else the name of the proxy on the patient's record who asked.",
                },
            },
            "required": ["patient_id", "slot_id", "reason", "requested_by"],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "An appointment.",
            "properties": {
                "appointment_id": {
                    "type": "string",
                    "description": "The appointment's ID, such as A20001.",
                },
                "patient_id": {
                    "type": "string",
                    "description": "The patient's ID, such as P100001, which verify_patient answers.",
                },
                "provider_id": {"type": "string", "description": "The provider's ID."},
                "provider_name": {"type": "string", "description": "The provider's name."},
                "visit_type": {
                    "type": "string",
                    "description": "The kind of visit.",
                    "enum": ["new_patient", "follow_up", "annual_physical"],
                },
                "visit_name": {"type": "string", "description": "The kind of visit, in words."},
                "start": {
                    "type": "string",
                    "description": "When it starts, in the clinic's time, with its offset.",
                    "format": "date-time",
                },
                "when": {
                    "type": "string",
                    "description": "When it starts, as the patient is told it.",
                },
                "minutes": {"type": "integer", "description": "How long it lasts, in minutes."},
                "location_id": {"type": "string", "description": "The office's ID."},
                "location_name": {"type": "string", "description": "The office's name."},
                "location_address": {"type": "string", "description": "The office's address."},
                "status": {
                    "type": "string",
                    "description": "Whether it is booked, cancelled or moved to another time.",
                    "enum": ["booked", "cancelled", "rescheduled"],
                },
                "reason": {
                    "type": "string",
                    "description": "Why the patient is coming, as they put it.",
                },
                "requested_by": {
                    "type": "string",
                    "description": "Who asked for it to be booked: 'self' or the proxy's name.",
                },
                "late_cancellation_fee": {
                    "type": "number",
                    "description": "The fee charged for cancelling or moving it late, in dollars; 0 when none was.",
                },
            },
            "required": [
                "appointment_id",
                "patient_id",
                "provider_id",
                "provider_name",
                "visit_type",
                "visit_name",
                "start",
                "when",
                "minutes",
                "location_id",
                "location_name",
                "location_address",
                "status",
                "reason",
                "requested_by",
                "late_cancellation_fee",
            ],
        },
    },
    "reschedule_appointment": {
        "description": "Moves a booked appointment to another open slot of the same visit type, once the patient has agreed, freeing the old time. Moving it less than 24 hours before it starts charges the late cancellation fee.",
        "arguments": {
            "type": "object",
            "properties": {
                "appointment_id": {
                    "type": "string",
                    "description": "The appointment's ID, such as A20001.",
                },
                "new_slot_id": {
                    "type": "string",
                    "description": "The new slot's ID, as search_open_slots answers it.",
                },
                "requested_by": {
                    "type": "string",
                    "description": "Who asked for this: 'self' when it is the patient, or else the name of the proxy on the patient's record who asked.",
                },
            },
            "required": ["appointment_id", "new_slot_id", "requested_by"],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "The appointment as it was, now rescheduled, and the new one.",
            "properties": {
                "rescheduled": {
                    "type": "object",
                    "description": "An appointment.",
                    "properties": {
                        "appointment_id": {
                            "type": "string",
                            "description": "The appointment's ID, such as A20001.",
                        },
                        "patient_id": {
                            "type": "string",
                            "description": "The patient's ID, such as P100001, which verify_patient answers.",
                        },
                        "provider_id": {"type": "string", "description": "The provider's ID."},
                        "provider_name": {
                            "type": "string",
                            "description": "The provider's name.",
                        },
                        "visit_type": {
                            "type": "string",
                            "description": "The kind of visit.",
                            "enum": ["new_patient", "follow_up", "annual_physical"],
                        },
                        "visit_name": {
                            "type": "string",
                            "description": "The kind of visit, in words.",
                        },
                        "start": {
                            "type": "string",
                            "description": "When it starts, in the clinic's time, with its offset.",
                            "format": "date-time",
                        },
                        "when": {
                            "type": "string",
                            "description": "When it starts, as the patient is told it.",
                        },
                        "minutes": {
                            "type": "integer",
                            "description": "How long it lasts, in minutes.",
                        },
                        "location_id": {"type": "string", "description": "The office's ID."},
                        "location_name": {"type": "string", "description": "The office's name."},
                        "location_address": {
                            "type": "string",
                            "description": "The office's address.",
                        },
                        "status": {
                            "type": "string",
                            "description": "Whether it is booked, cancelled or moved to another time.",
                            "enum": ["booked", "cancelled", "rescheduled"],
                        },
                        "reason": {
                            "type": "string",
                            "description": "Why the patient is coming, as they put it.",
                        },
                        "requested_by": {
                            "type": "string",
                            "description": "Who asked for it to be booked: 'self' or the proxy's name.",
                        },
                        "late_cancellation_fee": {
                            "type": "number",
                            "description": "The fee charged for cancelling or moving it late, in dollars; 0 when none was.",
                        },
                    },
                    "required": [
                        "appointment_id",
                        "patient_id",
                        "provider_id",
                        "provider_name",
                        "visit_type",
                        "visit_name",
                        "start",
                        "when",
                        "minutes",
                        "location_id",
                        "location_name",
                        "location_address",
                        "status",
                        "reason",
                        "requested_by",
                        "late_cancellation_fee",
                    ],
                },
                "booked": {
                    "type": "object",
                    "description": "An appointment.",
                    "properties": {
                        "appointment_id": {
                            "type": "string",
                            "description": "The appointment's ID, such as A20001.",
                        },
                        "patient_id": {
                            "type": "string",
                            "description": "The patient's ID, such as P100001, which verify_patient answers.",
                        },
                        "provider_id": {"type": "string", "description": "The provider's ID."},
                        "provider_name": {
                            "type": "string",
                            "description": "The provider's name.",
                        },
                        "visit_type": {
                            "type": "string",
                            "description": "The kind of visit.",
                            "enum": ["new_patient", "follow_up", "annual_physical"],
                        },
                        "visit_name": {
                            "type": "string",
                            "description": "The kind of visit, in words.",
                        },
                        "start": {
                            "type": "string",
                            "description": "When it starts, in the clinic's time, with its offset.",
                            "format": "date-time",
                        },
                        "when": {
                            "type": "string",
                            "description": "When it starts, as the patient is told it.",
                        },
                        "minutes": {
                            "type": "integer",
                            "description": "How long it lasts, in minutes.",
                        },
                        "location_id": {"type": "string", "description": "The office's ID."},
                        "location_name": {"type": "string", "description": "The office's name."},
                        "location_address": {
                            "type": "string",
                            "description": "The office's address.",
                        },
                        "status": {
                            "type": "string",
                            "description": "Whether it is booked, cancelled or moved to another time.",
                            "enum": ["booked", "cancelled", "rescheduled"],
                        },
                        "reason": {
                            "type": "string",
                            "description": "Why the patient is coming, as they put it.",
                        },
                        "requested_by": {
                            "type": "string",
                            "description": "Who asked for it to be booked: 'self' or the proxy's name.",
                        },
                        "late_cancellation_fee": {
                            "type": "number",
                            "description": "The fee charged for cancelling or moving it late, in dollars; 0 when none was.",
                        },
                    },
                    "required": [
                        "appointment_id",
                        "patient_id",
                        "provider_id",
                        "provider_name",
                        "visit_type",
                        "visit_name",
                        "start",
                        "when",
                        "minutes",
                        "location_id",
                        "location_name",
                        "location_address",
                        "status",
                        "reason",
                        "requested_by",
                        "late_cancellation_fee",
                    ],
                },
            },
            "required": ["rescheduled", "booked"],
        },
    },
    "cancel_appointment": {
        "description": "Cancels a booked appointment, once the patient has agreed. Cancelling less than 24 hours before it starts charges the late cancellation fee.",
        "arguments": {
            "type": "object",
            "properties": {
                "appointment_id": {
                    "type": "string",
                    "description": "The appointment's ID, such as A20001.",
                },
                "reason": {
                    "type": "string",
                    "description": "Why the patient is cancelling, in their words.",
                },
                "requested_by": {
                    "type": "string",
                    "description": "Who asked for this: 'self' when it is the patient, or else the name of the proxy on the patient's record who asked.",
                },
            },
            "required": ["appointment_id", "reason", "requested_by"],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "An appointment.",
            "properties": {
                "appointment_id": {
                    "type": "string",
                    "description": "The appointment's ID, such as A20001.",
                },
                "patient_id": {
                    "type": "string",
                    "description": "The patient's ID, such as P100001, which verify_patient answers.",
                },
                "provider_id": {"type": "string", "description": "The provider's ID."},
                "provider_name": {"type": "string", "description": "The provider's name."},
                "visit_type": {
                    "type": "string",
                    "description": "The kind of visit.",
                    "enum": ["new_patient", "follow_up", "annual_physical"],
                },
                "visit_name": {"type": "string", "description": "The kind of visit, in words."},
                "start": {
                    "type": "string",
                    "description": "When it starts, in the clinic's time, with its offset.",
                    "format": "date-time",
                },
                "when": {
                    "type": "string",
                    "description": "When it starts, as the patient is told it.",
                },
                "minutes": {"type": "integer", "description": "How long it lasts, in minutes."},
                "location_id": {"type": "string", "description": "The office's ID."},
                "location_name": {"type": "string", "description": "The office's name."},
                "location_address": {"type": "string", "description": "The office's address."},
                "status": {
                    "type": "string",
                    "description": "Whether it is booked, cancelled or moved to another time.",
                    "enum": ["booked", "cancelled", "rescheduled"],
                },
                "reason": {
                    "type": "string",
                    "description": "Why the patient is coming, as they put it.",
                },
                "requested_by": {
                    "type": "string",
                    "description": "Who asked for it to be booked: 'self' or the proxy's name.",
                },
                "late_cancellation_fee": {
                    "type": "number",
                    "description": "The fee charged for cancelling or moving it late, in dollars; 0 when none was.",
                },
            },
            "required": [
                "appointment_id",
                "patient_id",
                "provider_id",
                "provider_name",
                "visit_type",
                "visit_name",
                "start",
                "when",
                "minutes",
                "location_id",
                "location_name",
                "location_address",
                "status",
                "reason",
                "requested_by",
                "late_cancellation_fee",
            ],
        },
    },
    "message_care_team": {
        "description": "Sends a message to a verified patient's care team, who answer it within 2 business days: a refill request, a question for a clinician, test results, a referral or a request for records.",
        "arguments": {
            "type": "object",
            "properties": {
                "patient_id": {
                    "type": "string",
                    "description": "The patient's ID, such as P100001, which verify_patient answers.",
                },
                "topic": {
                    "type": "string",
                    "description": "What the message is about.",
                    "enum": [
                        "prescription_refill",
                        "clinical_question",
                        "test_results",
                        "referral",
                        "records_request",
                    ],
                },
                "message": {
                    "type": "string",
                    "description": "The patient's request or question, in their words, with what the care team needs to act on it.",
                },
            },
            "required": ["patient_id", "topic", "message"],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "The message sent.",
            "properties": {
                "message_id": {"type": "string", "description": "The message's ID."},
                "topic": {
                    "type": "string",
                    "description": "What it is about.",
                    "enum": [
                        "prescription_refill",
                        "clinical_question",
                        "test_results",
                        "referral",
                        "records_request",
                    ],
                },
                "reply_expected": {
                    "type": "string",
                    "description": "When the care team will answer.",
                },
            },
            "required": ["message_id", "topic", "reply_expected"],
        },
    },
    "transfer_to_front_desk": {
        "description": "Hands the conversation to the clinic's front desk staff, with a summary of what the person needs. It ends the chat with you.",
        "arguments": {
            "type": "object",
            "properties": {
                "summary": {
                    "type": "string",
                    "description": "What the person needs, for the staff member who takes over.",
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
            },
            "required": ["transferred"],
        },
    },
}


def reply(messages, session_id, account, traceparent):
    """Send the patient's latest message to the desk's chat route, as the clinic's website does,
    and return the desk's answer. Its tool calls reach the run as spans, under the trace
    ``traceparent`` starts."""
    sent = urllib.request.Request(
        f"{os.environ['CLINIC_DESK_URL']}/v1/chat",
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
