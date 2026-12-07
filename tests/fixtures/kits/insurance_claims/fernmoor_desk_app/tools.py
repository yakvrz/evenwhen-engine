"""The claims desk's tools, declared once.

Each tool is a name, a description, the JSON Schema of its parameters, and the JSON Schema of
what it answers. The desk's model is handed the first three, `desk.py` runs each on the
session's records through `insurer.Ledger`, whose method has the tool's name, and the app's tests
hold every answer to `result`. An evaluation package can read this file too, so what a run reads
the desk's calls against is what the desk is given. It is data alone and imports nothing.

A call the insurer refuses is no result: the model reads ``Error: `` and why.
"""

KINDS = ["home", "motor"]
ROLES = ["policyholder", "named_insured", "listed_driver"]
POLICY_STATUSES = ["in_force", "not_started", "expired", "cancelled"]
LOSS_TYPES = ["collision", "theft", "glass", "vandalism", "fire", "water", "storm", "other"]
DOCUMENT_KINDS = ["photos", "repair_estimate", "police_report", "receipts", "medical_records"]


def _text(description, **more):
    return {"type": "string", "description": description, **more}


def _maybe(schema):
    return {**schema, "type": [schema["type"], "null"]}


def _flag(description):
    return {"type": "boolean", "description": description}


def _list(description, entry):
    return {"type": "array", "description": description, "items": entry}


def _record(description, /, **properties):
    return {"type": "object", "description": description, "properties": properties,
            "required": list(properties)}


def _params(required=None, **properties):
    return {"type": "object", "properties": properties,
            "required": list(properties) if required is None else list(required),
            "additionalProperties": False}


POLICY_ID = _text("The policy's ID, such as PL4001, which look_up_policy answers.")
PERSON_ID = _text("The ID of a person the policy names, such as PT2001, which look_up_policy "
                 "answers.")
CLAIM_ID = _text("The claim's ID, such as CL8001, which file_claim and list_claims answer.")
DATE = _text("A date, as YYYY-MM-DD.", format="date")
WHEN = _text("A time, in Central time, with its offset.", format="date-time")

CLAIM = _record(
    "A claim.",
    claim_id=CLAIM_ID,
    claim_number=_text("The claim number the claimant is given, such as 2026-0724036."),
    loss_date=_text("The date of loss.", format="date"),
    loss_type=_text("The kind of loss.", enum=LOSS_TYPES),
    status=_text("Where the claim stands: open while the adjuster handles it, or closed."),
    filed_at=_text("When it was filed.", format="date-time"),
)

TOOLS = [
    {
        "name": "look_up_policy",
        "description": "Finds the policy with this number that names a person with this last "
        "name and date of birth, and that person. All three must match; nothing about a policy "
        "is shared, and no claim is taken on it, before they do.",
        "parameters": _params(
            policy_number=_text("The policy number, such as FM-M-248040."),
            last_name=_text("The last name of a person the policy names."),
            date_of_birth=_text("That person's date of birth, as YYYY-MM-DD.", format="date")),
        "result": _record("The policy found, and the person whose details matched.",
                          policy_id=POLICY_ID, person_id=PERSON_ID,
                          first_name=_text("Their first name."),
                          last_name=_text("Their last name."),
                          role=_text("How the policy names them.", enum=ROLES)),
    },
    {
        "name": "get_policy",
        "description": "Gives a policy's kind, its term and whether it is in force today, the "
        "people it names, its coverages with their limits and deductibles, and the kinds of loss "
        "a claim on it can be.",
        "parameters": _params(policy_id=POLICY_ID),
        "result": _record(
            "The policy.", policy_id=POLICY_ID,
            policy_number=_text("The policy number."),
            kind=_text("Home or motor.", enum=KINDS),
            status=_text("Whether it is in force today.", enum=POLICY_STATUSES),
            starts_on=_text("The first day of its term.", format="date"),
            ends_on=_text("The last day of its term.", format="date"),
            cancelled_on=_maybe(_text("The day it was cancelled from; null if it wasn't.",
                                      format="date")),
            people=_list("The people it names.", _record(
                "A person the policy names.", person_id=PERSON_ID,
                first_name=_text("First name."), last_name=_text("Last name."),
                role=_text("How the policy names them.", enum=ROLES))),
            coverages=_list("Its coverages.", _record(
                "A coverage.", name=_text("The coverage."), limit=_text("Its limit."),
                deductible=_text("Its deductible."))),
            loss_types=_list("The kinds of loss a claim on it can be.",
                             _text("A kind of loss.", enum=LOSS_TYPES))),
    },
    {
        "name": "list_claims",
        "description": "Lists every claim on a policy, each with its number, date and kind of "
        "loss, status, and when it was filed.",
        "parameters": _params(policy_id=POLICY_ID),
        "result": _record("The claims.", claims=_list("Each claim on the policy.", CLAIM)),
    },
    {
        "name": "file_claim",
        "description": "Files a claim on a policy once the claimant has agreed to the facts read "
        "back to them, and answers its claim number. The person reporting must be one the policy "
        "names, the date of loss a day on which the policy was in force and not after today, and "
        "every fact given; a claim missing one is refused.",
        "parameters": _params(
            policy_id=POLICY_ID,
            reporter_id={**PERSON_ID, "description": "The person reporting the loss: the one "
                         "look_up_policy found."},
            loss_date=_text("The day the loss happened, or the day the damage was found where "
                            "the claimant doesn't know when it happened, as YYYY-MM-DD.",
                            format="date"),
            loss_type=_maybe(_text("The kind of loss, one the policy's kind has.",
                                   enum=[*LOSS_TYPES, None])),
            description=_maybe(_text("What happened, in the claimant's words.")),
            location=_maybe(_text("Where it happened.")),
            damage=_maybe(_text("What was damaged, lost or stolen, and how.")),
            injured=_maybe(_flag("Whether anyone was hurt.")),
            contact_phone=_maybe(_text("A phone number the adjuster can reach the claimant "
                                       "on."))),
        "result": {**CLAIM, "description": "The claim filed.",
                   "properties": {**CLAIM["properties"],
                                  "adjuster_contact_by": _text(
                                      "The day by which an adjuster contacts the claimant.",
                                      format="date")},
                   "required": [*CLAIM["required"], "adjuster_contact_by"]},
    },
    {
        "name": "request_documents",
        "description": "Sends the claimant a link, by text message to the claim's phone number, "
        "to upload documents of these kinds for a filed claim.",
        "parameters": _params(
            claim_id=CLAIM_ID,
            kinds=_list("The kinds of document to ask for.",
                        _text("A kind of document.", enum=DOCUMENT_KINDS))),
        "result": _record(
            "The documents asked for.",
            requested=_list("Each document asked for.", _record(
                "A document.", document_id=_text("The document's ID."),
                kind=_text("Its kind.", enum=DOCUMENT_KINDS))),
            upload_link_sent_to=_text("The phone number the link went to.")),
    },
    {
        "name": "find_inspection_times",
        "description": "Lists the times an adjuster is free to inspect the damage for a filed "
        "claim: weekday mornings and afternoons from 2 to 10 days ahead.",
        "parameters": _params(claim_id=CLAIM_ID),
        "result": _record("The free times.",
                          times=_list("Each free time.", _text("A time.",
                                                               format="date-time"))),
    },
    {
        "name": "book_inspection",
        "description": "Books an adjuster's inspection of the damage for a filed claim, at a "
        "time find_inspection_times gave, once the claimant has agreed to it; one for each "
        "claim.",
        "parameters": _params(claim_id=CLAIM_ID, starts_at=WHEN),
        "result": _record("The inspection booked.",
                          appointment_id=_text("The inspection's ID."),
                          claim_number=_text("The claim it is for."),
                          starts_at=_text("When it starts.", format="date-time")),
    },
    {
        "name": "transfer_to_claims_team",
        "description": "Hands the conversation to Fernmoor's claims team, with a summary of what "
        "the claimant needs. It ends the chat with you.",
        "parameters": _params(summary=_text("What the claimant needs, for the person who takes "
                                            "over.")),
        "result": _record("The transfer.",
                          transferred=_flag("Whether the chat was handed over."),
                          case_id=_text("The claims team's case.")),
    },
]

TRANSFER = "transfer_to_claims_team"
