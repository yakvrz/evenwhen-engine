"""The service's HTTP routes: the chat the airline's website calls, and the
back office its staff tools and test fixtures call.

    POST /v1/chat            X-Session-Id: <session id>
                             X-Customer-Id: <the signed-in customer's id>
                             {"message": "..."}  ->  {"reply": "...", "done": false}

The website signs the customer in, and its gateway calls the chat on their
behalf with their customer id in X-Customer-Id: a request without it, or
naming a customer the booking system does not know, answers 401. The desk
keeps each conversation under the session id, so a request carries the
customer's newest message alone; a session belongs to the customer of its
first message, and a message in it from another customer answers 403.
`done` is true once the desk has handed the customer to a human agent, and a
message after that answers 409: the human agent takes the conversation up as
a support case. A request's `traceparent` header joins the reply's spans to
the caller's trace, and they are exported before the reply is sent. A reply
that fails part way answers 502, its body still carrying an apology for the
website to show, and the failure is logged; no error text reaches the chat.

The back office, under /admin, answers only a request that carries the
service's admin token as `Authorization: Bearer <token>`:

    POST   /admin/customers                                 create a customer
    GET    /admin/customers/{customer_id}                   the customer's whole record,
                                                            their support cases too
    PATCH  /admin/customers/{customer_id}                   set membership or date of birth
    POST   /admin/customers/{customer_id}/payment-methods   save a payment method
    POST   /admin/customers/{customer_id}/reservations      write a reservation
    DELETE /admin/sessions/{session_id}                     delete a session's customers
    GET    /admin/flights                                   flights by date, with status
    GET    /admin/clock                                     the airline's clock
    GET    /admin/schedule                                  the first and last dates flown

Every customer carries the session id it was created under, so the records a
test session made are found and deleted together. A refusal answers 4xx with
``{"error": {"code", "message"}}``.
"""
from __future__ import annotations

import logging
import secrets
from typing import Any, Literal

from fastapi import APIRouter, Depends, FastAPI, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from opentelemetry import trace
from pydantic import BaseModel, Field
from starlette.exceptions import HTTPException

from . import tracing
from .booking import Booking, Refusal
from .desk import ConversationOver, Desk, SessionOfAnotherCustomer

log = logging.getLogger("airline_desk")


class Chat(BaseModel):
    message: str


class NewCustomer(BaseModel):
    session_id: str
    first_name: str
    last_name: str
    date_of_birth: str
    membership: Literal["regular", "silver", "gold"]


class CustomerChange(BaseModel):
    membership: Literal["regular", "silver", "gold"] | None = None
    date_of_birth: str | None = None


class NewPaymentMethod(BaseModel):
    type: Literal["credit_card", "gift_card", "travel_certificate"]
    brand: str | None = None
    last_four: str | None = None
    balance: float | None = None


class FlightOnDate(BaseModel):
    flight_number: str
    date: str


class Passenger(BaseModel):
    first_name: str
    last_name: str
    date_of_birth: str


class ReservationRecord(BaseModel):
    trip_type: Literal["one_way", "round_trip"]
    origin: str
    destination: str
    cabin: Literal["basic_economy", "economy", "business"]
    flights: list[FlightOnDate] = Field(min_length=1)
    passengers: list[Passenger] = Field(min_length=1)
    payment_id: str
    checked_bags: int = Field(ge=0)
    insurance: bool
    booked_at: str


def create_app(booking: Booking, desk: Desk, admin_token: str,
               provider: trace.TracerProvider | None = None) -> FastAPI:
    """The service: ``desk`` behind the chat route and ``booking`` behind
    the back office, which admits ``admin_token``; the spans of each reply
    are flushed through ``provider``."""
    app = FastAPI(title="Airline support service")

    @app.exception_handler(Refusal)
    def refused(_request: Request, refusal: Refusal) -> JSONResponse:
        return JSONResponse(refusal.as_result(), status_code=refusal.status)

    @app.exception_handler(HTTPException)
    def unanswered(_request: Request, error: HTTPException) -> JSONResponse:
        return JSONResponse({"error": {"code": "http_error", "message": str(error.detail)}},
                            status_code=error.status_code)

    @app.exception_handler(RequestValidationError)
    def malformed(_request: Request, error: RequestValidationError) -> JSONResponse:
        reasons = "; ".join(f"{'.'.join(str(step) for step in fault['loc'][1:])}: {fault['msg']}"
                            for fault in error.errors())
        return JSONResponse({"error": {"code": "invalid_request", "message": reasons}},
                            status_code=400)

    @app.exception_handler(Exception)
    def failed(request: Request, error: Exception) -> JSONResponse:
        log.error("%s %s failed", request.method, request.url.path, exc_info=error)
        return JSONResponse({"error": {"code": "internal_error",
                                       "message": "the service could not answer; the failure "
                                                  "is logged"}}, status_code=500)

    @app.post("/v1/chat")
    def chat(body: Chat, request: Request, x_session_id: str = Header(),
             x_customer_id: str | None = Header(default=None)) -> Any:
        if not x_customer_id:
            raise Refusal("not_signed_in", "the request carries no signed-in customer in "
                                           "X-Customer-Id", 401)
        if not booking.is_customer(x_customer_id):
            raise Refusal("unknown_customer", "the customer in X-Customer-Id is not one the "
                                              "airline has", 401)
        try:
            reply = desk.reply(x_session_id, x_customer_id, body.message,
                               tracing.incoming(request.headers))
        except ConversationOver as over:
            raise Refusal("conversation_over", "the conversation was handed to a human agent, "
                                               "who takes it up as a support case", 409) from over
        except SessionOfAnotherCustomer as other:
            raise Refusal("session_of_another_customer", str(other), 403) from other
        finally:
            tracing.flush(provider)
        if reply.failed:
            return JSONResponse({"reply": reply.text, "done": reply.done,
                                 "error": {"code": "reply_failed",
                                           "message": "the desk could not finish its reply; "
                                                      "the failure is logged"}},
                                status_code=502)
        return {"reply": reply.text, "done": reply.done}

    def admitted(authorization: str = Header(default="")) -> None:
        if not secrets.compare_digest(authorization.encode(), f"Bearer {admin_token}".encode()):
            raise Refusal("unauthorized", "the request carries no valid admin token", 401)

    admin = APIRouter(prefix="/admin", dependencies=[Depends(admitted)])

    @admin.post("/customers", status_code=201)
    def create_customer(new: NewCustomer) -> dict[str, Any]:
        return booking.create_customer(**new.model_dump())

    @admin.get("/customers/{customer_id}")
    def customer_record(customer_id: str) -> dict[str, Any]:
        return booking.customer_record(customer_id)

    @admin.patch("/customers/{customer_id}")
    def change_customer(customer_id: str, change: CustomerChange) -> dict[str, Any]:
        return booking.update_customer(customer_id, **change.model_dump())

    @admin.post("/customers/{customer_id}/payment-methods", status_code=201)
    def add_payment_method(customer_id: str, method: NewPaymentMethod) -> dict[str, Any]:
        return booking.add_payment_method(customer_id, **method.model_dump())

    @admin.post("/customers/{customer_id}/reservations", status_code=201)
    def write_reservation(customer_id: str, record: ReservationRecord) -> dict[str, Any]:
        return booking.write_reservation(customer_id, **record.model_dump())

    @admin.delete("/sessions/{session_id}")
    def delete_session(session_id: str) -> dict[str, Any]:
        return booking.delete_session(session_id)

    @admin.get("/flights")
    def flights(date: str | None = None, status: str | None = None, origin: str | None = None,
                destination: str | None = None) -> dict[str, Any]:
        return booking.flights(on=date, status=status, origin=origin, destination=destination)

    @admin.get("/clock")
    def clock() -> dict[str, Any]:
        return {"now": booking.now()}

    @admin.get("/schedule")
    def schedule() -> dict[str, Any]:
        return booking.schedule()

    app.include_router(admin)
    return app
