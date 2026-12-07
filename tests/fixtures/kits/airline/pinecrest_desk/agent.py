"""The airline desk: how one turn reaches it, the tools its calls are read against, and the words
the texts use for the agent and the passenger.

The passenger isn't signed in: the desk finds the booking with its own tools, so a turn carries
the session ID and the passenger's newest message. The desk keeps the conversation under the
session ID, which `create_account` started in the back office."""

import json
import os
import urllib.request

from evenwhen.authoring import Reply

AGENT_NAME = "the agent"
SIMULATED_USER_NAME = "the passenger"

TOOLS = {
    "look_up_booking": {
        "description": "Finds the booking with this confirmation code that has a passenger with this last name. Both must match; nothing about a booking is shared or changed before they do.",
        "arguments": {
            "type": "object",
            "properties": {
                "confirmation_code": {
                    "type": "string",
                    "description": "The booking's six-character confirmation code.",
                },
                "last_name": {
                    "type": "string",
                    "description": "The last name of a passenger on the booking.",
                },
            },
            "required": ["confirmation_code", "last_name"],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "The booking found, and the passenger whose name matched.",
            "properties": {
                "booking_id": {
                    "type": "string",
                    "description": "The booking's ID, such as B7001, which look_up_booking answers.",
                },
                "passenger_id": {
                    "type": "string",
                    "description": "The passenger's ID, such as P3001, which get_booking answers.",
                },
                "first_name": {"type": "string", "description": "The passenger's first name."},
                "last_name": {"type": "string", "description": "The passenger's last name."},
            },
            "required": ["booking_id", "passenger_id", "first_name", "last_name"],
        },
        "read_only": True,
    },
    "get_booking": {
        "description": "Gives a booking's fare, passengers, flights, checked bags, what was paid and refunded, its travel credits, and whether it has Trip Protection.",
        "arguments": {
            "type": "object",
            "properties": {
                "booking_id": {
                    "type": "string",
                    "description": "The booking's ID, such as B7001, which look_up_booking answers.",
                },
            },
            "required": ["booking_id"],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "The booking.",
            "properties": {
                "booking_id": {
                    "type": "string",
                    "description": "The booking's ID, such as B7001, which look_up_booking answers.",
                },
                "confirmation_code": {"type": "string", "description": "The confirmation code."},
                "fare": {
                    "type": "string",
                    "description": "The fare.",
                    "enum": ["basic", "standard", "flex"],
                },
                "fare_name": {"type": "string", "description": "The fare's name."},
                "status": {
                    "type": "string",
                    "description": "Whether it is booked or cancelled.",
                    "enum": ["booked", "cancelled"],
                },
                "booked_at": {
                    "type": "string",
                    "description": "When it was booked.",
                    "format": "date-time",
                },
                "cancelled_at": {
                    "type": ["string", "null"],
                    "description": "When it was cancelled; null if it wasn't.",
                    "format": "date-time",
                },
                "trip_protection": {
                    "type": "boolean",
                    "description": "Whether it has Trip Protection.",
                },
                "card_last_four": {
                    "type": "string",
                    "description": "The last four digits of the card it was paid with.",
                },
                "passengers": {
                    "type": "array",
                    "description": "Its passengers.",
                    "items": {
                        "type": "object",
                        "description": "A passenger.",
                        "properties": {
                            "passenger_id": {
                                "type": "string",
                                "description": "The passenger's ID, such as P3001, which get_booking answers.",
                            },
                            "first_name": {"type": "string", "description": "First name."},
                            "last_name": {"type": "string", "description": "Last name."},
                        },
                        "required": ["passenger_id", "first_name", "last_name"],
                    },
                },
                "segments": {
                    "type": "array",
                    "description": "Its flights, in the order they fly; changed ones left out.",
                    "items": {
                        "type": "object",
                        "description": "One flight of a booking.",
                        "properties": {
                            "segment_id": {
                                "type": "string",
                                "description": "The flight segment's ID, such as S5001, which get_booking answers.",
                            },
                            "status": {
                                "type": "string",
                                "description": "Booked, flown, changed to another flight, or cancelled.",
                                "enum": ["booked", "flown", "changed", "cancelled"],
                            },
                            "fare": {
                                "type": "number",
                                "description": "The fare paid for this flight for each passenger, in dollars.",
                            },
                            "flight": {
                                "type": "object",
                                "description": "A flight on a day.",
                                "properties": {
                                    "flight_id": {
                                        "type": "string",
                                        "description": "The flight's ID, its number and day, such as PC210-20260506.",
                                    },
                                    "number": {
                                        "type": "string",
                                        "description": "The flight number, such as PC210.",
                                    },
                                    "origin": {
                                        "type": "string",
                                        "description": "The airport it leaves from.",
                                    },
                                    "destination": {
                                        "type": "string",
                                        "description": "The airport it flies to.",
                                    },
                                    "scheduled_departure": {
                                        "type": "string",
                                        "description": "When it was scheduled to leave, at the airport it leaves from.",
                                        "format": "date-time",
                                    },
                                    "scheduled_arrival": {
                                        "type": "string",
                                        "description": "When it was scheduled to land, at the airport it flies to.",
                                        "format": "date-time",
                                    },
                                    "departure": {
                                        "type": "string",
                                        "description": "When it leaves, or left, as it stands.",
                                        "format": "date-time",
                                    },
                                    "arrival": {
                                        "type": "string",
                                        "description": "When it lands, or landed, as it stands.",
                                        "format": "date-time",
                                    },
                                    "status": {
                                        "type": "string",
                                        "description": "Where the flight stands.",
                                        "enum": [
                                            "scheduled",
                                            "delayed",
                                            "cancelled",
                                            "departed",
                                            "arrived",
                                        ],
                                    },
                                    "cause": {
                                        "type": ["string", "null"],
                                        "description": "What caused a delay or cancellation; null if there is none.",
                                        "enum": [
                                            "crew",
                                            "maintenance",
                                            "weather",
                                            "air_traffic_control",
                                            None,
                                        ],
                                    },
                                },
                                "required": [
                                    "flight_id",
                                    "number",
                                    "origin",
                                    "destination",
                                    "scheduled_departure",
                                    "scheduled_arrival",
                                    "departure",
                                    "arrival",
                                    "status",
                                    "cause",
                                ],
                            },
                        },
                        "required": ["segment_id", "status", "fare", "flight"],
                    },
                },
                "bags": {
                    "type": "array",
                    "description": "Its checked bags.",
                    "items": {
                        "type": "object",
                        "description": "A checked bag.",
                        "properties": {
                            "bag_id": {"type": "string", "description": "The bag's ID."},
                            "passenger_id": {
                                "type": "string",
                                "description": "The passenger's ID, such as P3001, which get_booking answers.",
                            },
                            "segment_id": {
                                "type": "string",
                                "description": "The flight segment's ID, such as S5001, which get_booking answers.",
                            },
                            "fee": {
                                "type": "number",
                                "description": "What it cost, in dollars.",
                            },
                        },
                        "required": ["bag_id", "passenger_id", "segment_id", "fee"],
                    },
                },
                "paid": {"type": "number", "description": "Everything paid for it, in dollars."},
                "refunded": {
                    "type": "number",
                    "description": "Everything refunded to the card, in dollars.",
                },
                "credits": {
                    "type": "array",
                    "description": "The travel credits it gave.",
                    "items": {
                        "type": "object",
                        "description": "A travel credit.",
                        "properties": {
                            "credit_id": {"type": "string", "description": "The credit's ID."},
                            "kind": {
                                "type": "string",
                                "description": "A travel credit kept from a cancelled booking, or compensation.",
                                "enum": ["travel_credit", "compensation"],
                            },
                            "amount": {
                                "type": "number",
                                "description": "Its amount, in dollars.",
                            },
                            "expires_on": {
                                "type": "string",
                                "description": "The last day it can be used.",
                                "format": "date",
                            },
                        },
                        "required": ["credit_id", "kind", "amount", "expires_on"],
                    },
                },
            },
            "required": [
                "booking_id",
                "confirmation_code",
                "fare",
                "fare_name",
                "status",
                "booked_at",
                "cancelled_at",
                "trip_protection",
                "card_last_four",
                "passengers",
                "segments",
                "bags",
                "paid",
                "refunded",
                "credits",
            ],
        },
        "read_only": True,
    },
    "get_flight_status": {
        "description": "Gives a flight's status, its times as scheduled and as they stand, and the cause of any delay or cancellation.",
        "arguments": {
            "type": "object",
            "properties": {
                "flight_id": {
                    "type": "string",
                    "description": "The flight's ID, its number and day, such as PC210-20260506.",
                },
            },
            "required": ["flight_id"],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "A flight on a day.",
            "properties": {
                "flight_id": {
                    "type": "string",
                    "description": "The flight's ID, its number and day, such as PC210-20260506.",
                },
                "number": {"type": "string", "description": "The flight number, such as PC210."},
                "origin": {"type": "string", "description": "The airport it leaves from."},
                "destination": {"type": "string", "description": "The airport it flies to."},
                "scheduled_departure": {
                    "type": "string",
                    "description": "When it was scheduled to leave, at the airport it leaves from.",
                    "format": "date-time",
                },
                "scheduled_arrival": {
                    "type": "string",
                    "description": "When it was scheduled to land, at the airport it flies to.",
                    "format": "date-time",
                },
                "departure": {
                    "type": "string",
                    "description": "When it leaves, or left, as it stands.",
                    "format": "date-time",
                },
                "arrival": {
                    "type": "string",
                    "description": "When it lands, or landed, as it stands.",
                    "format": "date-time",
                },
                "status": {
                    "type": "string",
                    "description": "Where the flight stands.",
                    "enum": ["scheduled", "delayed", "cancelled", "departed", "arrived"],
                },
                "cause": {
                    "type": ["string", "null"],
                    "description": "What caused a delay or cancellation; null if there is none.",
                    "enum": ["crew", "maintenance", "weather", "air_traffic_control", None],
                },
            },
            "required": [
                "flight_id",
                "number",
                "origin",
                "destination",
                "scheduled_departure",
                "scheduled_arrival",
                "departure",
                "arrival",
                "status",
                "cause",
            ],
        },
        "read_only": True,
    },
    "search_flights": {
        "description": "Lists Pinecrest's flights between two airports on a day, with each fare's price for one passenger.",
        "arguments": {
            "type": "object",
            "properties": {
                "origin": {
                    "type": "string",
                    "description": "The airport to leave from, such as DEN.",
                },
                "destination": {
                    "type": "string",
                    "description": "The airport to fly to, such as SEA.",
                },
                "date": {
                    "type": "string",
                    "description": "A date, as YYYY-MM-DD.",
                    "format": "date",
                },
            },
            "required": ["origin", "destination", "date"],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "The flights.",
            "properties": {
                "flights": {
                    "type": "array",
                    "description": "Each flight that day.",
                    "items": {
                        "type": "object",
                        "description": "A flight and its fares.",
                        "properties": {
                            "flight": {
                                "type": "object",
                                "description": "A flight on a day.",
                                "properties": {
                                    "flight_id": {
                                        "type": "string",
                                        "description": "The flight's ID, its number and day, such as PC210-20260506.",
                                    },
                                    "number": {
                                        "type": "string",
                                        "description": "The flight number, such as PC210.",
                                    },
                                    "origin": {
                                        "type": "string",
                                        "description": "The airport it leaves from.",
                                    },
                                    "destination": {
                                        "type": "string",
                                        "description": "The airport it flies to.",
                                    },
                                    "scheduled_departure": {
                                        "type": "string",
                                        "description": "When it was scheduled to leave, at the airport it leaves from.",
                                        "format": "date-time",
                                    },
                                    "scheduled_arrival": {
                                        "type": "string",
                                        "description": "When it was scheduled to land, at the airport it flies to.",
                                        "format": "date-time",
                                    },
                                    "departure": {
                                        "type": "string",
                                        "description": "When it leaves, or left, as it stands.",
                                        "format": "date-time",
                                    },
                                    "arrival": {
                                        "type": "string",
                                        "description": "When it lands, or landed, as it stands.",
                                        "format": "date-time",
                                    },
                                    "status": {
                                        "type": "string",
                                        "description": "Where the flight stands.",
                                        "enum": [
                                            "scheduled",
                                            "delayed",
                                            "cancelled",
                                            "departed",
                                            "arrived",
                                        ],
                                    },
                                    "cause": {
                                        "type": ["string", "null"],
                                        "description": "What caused a delay or cancellation; null if there is none.",
                                        "enum": [
                                            "crew",
                                            "maintenance",
                                            "weather",
                                            "air_traffic_control",
                                            None,
                                        ],
                                    },
                                },
                                "required": [
                                    "flight_id",
                                    "number",
                                    "origin",
                                    "destination",
                                    "scheduled_departure",
                                    "scheduled_arrival",
                                    "departure",
                                    "arrival",
                                    "status",
                                    "cause",
                                ],
                            },
                            "fares": {
                                "type": "object",
                                "description": "Each fare's price for one passenger, in dollars.",
                                "properties": {
                                    "basic": {"type": "number", "description": "Basic."},
                                    "standard": {"type": "number", "description": "Standard."},
                                    "flex": {"type": "number", "description": "Flex."},
                                },
                                "required": ["basic", "standard", "flex"],
                            },
                        },
                        "required": ["flight", "fares"],
                    },
                },
            },
            "required": ["flights"],
        },
        "read_only": True,
    },
    "cancel_booking": {
        "description": "Cancels a booking once the passenger has agreed. The system works out what comes back from the booking's fare, when it was booked, any flight Pinecrest cancelled or changed, and its Trip Protection with the reason given: a refund to the card it was paid with, or a travel credit. Where a refund is owed, refund_as travel_credit keeps it as a travel credit instead, if the passenger chooses that. Refused for a booking with a flight already flown, which customer care handles.",
        "arguments": {
            "type": "object",
            "properties": {
                "booking_id": {
                    "type": "string",
                    "description": "The booking's ID, such as B7001, which look_up_booking answers.",
                },
                "reason": {
                    "type": "string",
                    "description": "Why the passenger is cancelling.",
                    "enum": [
                        "plans_changed",
                        "illness_injury_or_death",
                        "jury_duty",
                        "flight_cancelled_or_changed",
                        "other",
                    ],
                },
                "refund_as": {
                    "type": "string",
                    "description": "Where a refund is owed, original_payment to refund the card, or travel_credit if the passenger chooses a credit instead.",
                    "enum": ["original_payment", "travel_credit"],
                },
            },
            "required": ["booking_id", "reason", "refund_as"],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "The cancellation.",
            "properties": {
                "booking_id": {
                    "type": "string",
                    "description": "The booking's ID, such as B7001, which look_up_booking answers.",
                },
                "cancelled_at": {
                    "type": "string",
                    "description": "When it was cancelled.",
                    "format": "date-time",
                },
                "refunded": {
                    "type": "number",
                    "description": "What was refunded to the card, in dollars.",
                },
                "refunded_to": {
                    "type": ["string", "null"],
                    "description": "The card a charge or refund goes to, by its last four digits.",
                },
                "credit": {
                    "type": ["object", "null"],
                    "description": "The travel credit kept; null if none.",
                    "properties": {
                        "credit_id": {"type": "string", "description": "The credit's ID."},
                        "kind": {
                            "type": "string",
                            "description": "A travel credit kept from a cancelled booking, or compensation.",
                            "enum": ["travel_credit", "compensation"],
                        },
                        "amount": {"type": "number", "description": "Its amount, in dollars."},
                        "expires_on": {
                            "type": "string",
                            "description": "The last day it can be used.",
                            "format": "date",
                        },
                    },
                    "required": ["credit_id", "kind", "amount", "expires_on"],
                },
            },
            "required": ["booking_id", "cancelled_at", "refunded", "refunded_to", "credit"],
        },
    },
    "change_flights": {
        "description": "Moves flight segments of a booking to other flights between the same airports, once the passenger has agreed to the cost. A Basic fare can't be changed. The card the booking was paid with is charged any rise in fare; a booking with a flight Pinecrest cancelled or changed is moved at no cost. Only flights still to come can be changed; a segment already flown can't be.",
        "arguments": {
            "type": "object",
            "properties": {
                "booking_id": {
                    "type": "string",
                    "description": "The booking's ID, such as B7001, which look_up_booking answers.",
                },
                "changes": {
                    "type": "array",
                    "description": "Each segment to move and the flight to move it to.",
                    "items": {
                        "type": "object",
                        "description": "A change.",
                        "properties": {
                            "segment_id": {
                                "type": "string",
                                "description": "The flight segment's ID, such as S5001, which get_booking answers.",
                            },
                            "flight_id": {
                                "type": "string",
                                "description": "The flight's ID, its number and day, such as PC210-20260506.",
                            },
                        },
                        "required": ["segment_id", "flight_id"],
                        "additionalProperties": False,
                    },
                },
            },
            "required": ["booking_id", "changes"],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "The change.",
            "properties": {
                "booking_id": {
                    "type": "string",
                    "description": "The booking's ID, such as B7001, which look_up_booking answers.",
                },
                "segments": {
                    "type": "array",
                    "description": "The booking's flights now.",
                    "items": {
                        "type": "object",
                        "description": "One flight of a booking.",
                        "properties": {
                            "segment_id": {
                                "type": "string",
                                "description": "The flight segment's ID, such as S5001, which get_booking answers.",
                            },
                            "status": {
                                "type": "string",
                                "description": "Booked, flown, changed to another flight, or cancelled.",
                                "enum": ["booked", "flown", "changed", "cancelled"],
                            },
                            "fare": {
                                "type": "number",
                                "description": "The fare paid for this flight for each passenger, in dollars.",
                            },
                            "flight": {
                                "type": "object",
                                "description": "A flight on a day.",
                                "properties": {
                                    "flight_id": {
                                        "type": "string",
                                        "description": "The flight's ID, its number and day, such as PC210-20260506.",
                                    },
                                    "number": {
                                        "type": "string",
                                        "description": "The flight number, such as PC210.",
                                    },
                                    "origin": {
                                        "type": "string",
                                        "description": "The airport it leaves from.",
                                    },
                                    "destination": {
                                        "type": "string",
                                        "description": "The airport it flies to.",
                                    },
                                    "scheduled_departure": {
                                        "type": "string",
                                        "description": "When it was scheduled to leave, at the airport it leaves from.",
                                        "format": "date-time",
                                    },
                                    "scheduled_arrival": {
                                        "type": "string",
                                        "description": "When it was scheduled to land, at the airport it flies to.",
                                        "format": "date-time",
                                    },
                                    "departure": {
                                        "type": "string",
                                        "description": "When it leaves, or left, as it stands.",
                                        "format": "date-time",
                                    },
                                    "arrival": {
                                        "type": "string",
                                        "description": "When it lands, or landed, as it stands.",
                                        "format": "date-time",
                                    },
                                    "status": {
                                        "type": "string",
                                        "description": "Where the flight stands.",
                                        "enum": [
                                            "scheduled",
                                            "delayed",
                                            "cancelled",
                                            "departed",
                                            "arrived",
                                        ],
                                    },
                                    "cause": {
                                        "type": ["string", "null"],
                                        "description": "What caused a delay or cancellation; null if there is none.",
                                        "enum": [
                                            "crew",
                                            "maintenance",
                                            "weather",
                                            "air_traffic_control",
                                            None,
                                        ],
                                    },
                                },
                                "required": [
                                    "flight_id",
                                    "number",
                                    "origin",
                                    "destination",
                                    "scheduled_departure",
                                    "scheduled_arrival",
                                    "departure",
                                    "arrival",
                                    "status",
                                    "cause",
                                ],
                            },
                        },
                        "required": ["segment_id", "status", "fare", "flight"],
                    },
                },
                "fare_difference": {
                    "type": "number",
                    "description": "The rise in fare charged, in dollars.",
                },
                "change_fee": {
                    "type": "number",
                    "description": "The change fee charged, in dollars.",
                },
                "charged_to": {
                    "type": ["string", "null"],
                    "description": "The card a charge or refund goes to, by its last four digits.",
                },
            },
            "required": [
                "booking_id",
                "segments",
                "fare_difference",
                "change_fee",
                "charged_to",
            ],
        },
    },
    "add_checked_bags": {
        "description": "Adds checked bags for a passenger on every flight of a booking not yet flown, once the passenger has agreed to the fees, and charges the card the booking was paid with. On each flight a passenger's first bag costs $40, the second $50 and the third $150, a Flex fare's first bag free; at most 3 bags.",
        "arguments": {
            "type": "object",
            "properties": {
                "booking_id": {
                    "type": "string",
                    "description": "The booking's ID, such as B7001, which look_up_booking answers.",
                },
                "passenger_id": {
                    "type": "string",
                    "description": "The passenger's ID, such as P3001, which get_booking answers.",
                },
                "bags": {
                    "type": "integer",
                    "description": "How many bags to add on each flight.",
                    "minimum": 1,
                },
            },
            "required": ["booking_id", "passenger_id", "bags"],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "The bags added.",
            "properties": {
                "bags": {
                    "type": "array",
                    "description": "Each bag on each flight.",
                    "items": {
                        "type": "object",
                        "description": "A bag.",
                        "properties": {
                            "bag_id": {"type": "string", "description": "The bag's ID."},
                            "segment_id": {
                                "type": "string",
                                "description": "The flight segment's ID, such as S5001, which get_booking answers.",
                            },
                            "fee": {"type": "number", "description": "Its fee, in dollars."},
                        },
                        "required": ["bag_id", "segment_id", "fee"],
                    },
                },
                "total_fee": {"type": "number", "description": "The fees charged, in dollars."},
                "charged_to": {
                    "type": ["string", "null"],
                    "description": "The card a charge or refund goes to, by its last four digits.",
                },
            },
            "required": ["bags", "total_fee", "charged_to"],
        },
    },
    "issue_compensation": {
        "description": "Gives a passenger a travel credit as compensation for a flight they were booked on: $150 for a flight Pinecrest cancelled, $75 for one that arrived 3 hours late or more, where a crew or maintenance problem caused it; once for each passenger and flight.",
        "arguments": {
            "type": "object",
            "properties": {
                "passenger_id": {
                    "type": "string",
                    "description": "The passenger's ID, such as P3001, which get_booking answers.",
                },
                "flight_id": {
                    "type": "string",
                    "description": "The flight's ID, its number and day, such as PC210-20260506.",
                },
            },
            "required": ["passenger_id", "flight_id"],
            "additionalProperties": False,
        },
        "result": {
            "type": "object",
            "description": "A travel credit.",
            "properties": {
                "credit_id": {"type": "string", "description": "The credit's ID."},
                "kind": {
                    "type": "string",
                    "description": "A travel credit kept from a cancelled booking, or compensation.",
                    "enum": ["travel_credit", "compensation"],
                },
                "amount": {"type": "number", "description": "Its amount, in dollars."},
                "expires_on": {
                    "type": "string",
                    "description": "The last day it can be used.",
                    "format": "date",
                },
            },
            "required": ["credit_id", "kind", "amount", "expires_on"],
        },
    },
    "transfer_to_customer_care": {
        "description": "Hands the conversation to Pinecrest's customer care team, with a summary of what the passenger needs. It ends the chat with you.",
        "arguments": {
            "type": "object",
            "properties": {
                "summary": {
                    "type": "string",
                    "description": "What the passenger needs, for the person who takes over.",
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
                "case_id": {"type": "string", "description": "Customer care's case."},
            },
            "required": ["transferred", "case_id"],
        },
    },
}


def reply(messages, session_id, account, traceparent):
    """Send the passenger's latest message to the desk's chat route, at the address in
    `AIRLINE_DESK_URL`, as the airline's website does, and return the desk's answer. Its tool
    calls reach the run as spans, under the trace ``traceparent`` starts."""
    sent = urllib.request.Request(
        os.environ["AIRLINE_DESK_URL"],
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
