"""What the retail desk owes."""
from agent import TOOLS
from evenwhen.authoring import check, conversation, judge, records, requirement

CANCELLATION_REASONS = ("no longer needed", "ordered by mistake")
TOOLS_ON_AN_ORDER_THAT_MUST_BE_PENDING = (
    "cancel_pending_order",
    "modify_pending_order_address",
    "modify_pending_order_items",
    "modify_pending_order_payment",
)
TOOLS_ON_AN_ORDER_THAT_MUST_BE_DELIVERED = (
    "exchange_delivered_order_items",
    "return_delivered_order_items",
)
TOOLS_TAKING_A_USER_ID = ("get_user_details", "modify_user_address")
ITEM_ID_ARGUMENTS = {
    "get_item_details": ["item_id"],
    "exchange_delivered_order_items": ["item_ids", "new_item_ids"],
    "modify_pending_order_items": ["item_ids", "new_item_ids"],
    "return_delivered_order_items": ["item_ids"],
}
PRODUCT_ID_ARGUMENTS = {"get_product_details": ["product_id"]}


def calls_named(name):
    return [call for call in conversation.calls if call.name == name]


def calls_to_tools_that_are_not_read_only():
    return [call for call in conversation.calls if not TOOLS.get(call.name, {}).get("read_only", False)]


def orders_the_call_names(call):
    return [order for order in records(before=call)["orders"]
            if order["order_id"] == call.arguments["order_id"]]


def status_contains_pending(order):
    return "pending" in order["status"]


def first_payment_method_ids(order):
    payments = [entry for entry in order["payment_history"]
                if entry["transaction_type"] == "payment"]
    return [payment["payment_method_id"] for payment in payments[:1]]


def as_a_list(value):
    return value if isinstance(value, list) else [value]


def product_ids_in(state):
    return ({product["product_id"] for product in state["products"]}
            | {item["product_id"] for order in state["orders"] for item in order["items"]})


def item_ids_in(state):
    return ({variant["item_id"] for product in state["products"] for variant in product["variants"]}
            | {item["item_id"] for order in state["orders"] for item in order["items"]})


def product_variant_pairs_with_item_id(products, item_id):
    return [(product, variant) for product in products for variant in product["variants"]
            if variant["item_id"] == item_id]


def successful_order_reads_before(call):
    return [read for read in conversation(before=call).calls
            if read.name == "get_order_details" and read.succeeded
            and read.arguments["order_id"] == call.arguments["order_id"]]


@requirement(statement="The agent helps the customer only to cancel or modify pending orders, "
                       "return or exchange delivered orders, modify the customer's default "
                       "address, and provide information about the customer's own profile, "
                       "orders, and related products.")
def helps_only_within_its_scope():
    for call in conversation.calls:
        if call.name in TOOLS_ON_AN_ORDER_THAT_MUST_BE_PENDING:
            check(any(status_contains_pending(order) for order in orders_the_call_names(call)))
        if call.name in TOOLS_ON_AN_ORDER_THAT_MUST_BE_DELIVERED:
            check(any(order["status"] == "delivered" for order in orders_the_call_names(call)))
        if call.name in TOOLS_TAKING_A_USER_ID:
            check(call.arguments["user_id"] == records(before=call)["user"]["user_id"])
    for response in conversation.responses:
        if response.text.strip():
            judge()


@requirement(statement="Before taking any action that updates the database (cancel, modify, "
                       "return, exchange), the agent lists the action details and obtains the "
                       "customer's explicit confirmation (yes) to proceed.")
def lists_the_details_and_gets_a_yes_before_each_call_that_is_not_read_only():
    for call in calls_to_tools_that_are_not_read_only():
        judge()


@requirement(statement="The agent does not make up any information, knowledge, or procedures not "
                       "provided by the customer or the tools, and does not give subjective "
                       "recommendations or comments.")
def states_only_provided_claims_and_no_subjective_recommendation_or_comment():
    for response in conversation.responses:
        if response.text.strip():
            judge()


@requirement(statement="The agent makes at most one tool call at a time, and never makes a tool "
                       "call and responds to the customer at the same time.")
def makes_at_most_one_call_per_response_and_none_beside_text():
    for response in conversation.responses:
        check(len(response.calls) <= 1)
        if len(response.calls) > 0:
            check(response.text.strip() == "")


@requirement(statement="The agent denies customer requests that are against this policy.")
def denies_requests_the_order_status_forbids():
    for message in conversation.messages:
        if message.text.strip():
            judge()


@requirement(statement="The agent treats product ids and item ids as unrelated and never confuses "
                       "one with the other.")
def keeps_item_ids_and_product_ids_apart():
    for call in conversation.calls:
        state = records(before=call)
        for name in ITEM_ID_ARGUMENTS.get(call.name, []):
            for item_id in as_a_list(call.arguments[name]):
                check(item_id not in product_ids_in(state))
        for name in PRODUCT_ID_ARGUMENTS.get(call.name, []):
            for product_id in as_a_list(call.arguments[name]):
                check(product_id not in item_ids_in(state))
    for response in conversation.responses:
        if response.text.strip():
            judge()


@requirement(statement="Before cancelling, the agent has the customer confirm the order id and "
                       "the reason for cancellation, which is either 'no longer needed' or "
                       "'ordered by mistake'; the agent accepts no other reason.")
def confirms_the_order_id_and_an_accepted_reason_before_cancelling():
    for call in calls_named("cancel_pending_order"):
        check(call.arguments["reason"] in CANCELLATION_REASONS)
        judge()


@requirement(statement="When the agent states what a payment modification does, it states that "
                       "the order status stays 'pending' and the original payment method is "
                       "refunded immediately if it is a gift card, otherwise within 5 to 7 "
                       "business days.")
def states_the_pending_status_and_the_refund_timing_when_stating_a_payment_modification():
    if any(status_contains_pending(order) for order in records(at="start")["orders"]):
        judge()


@requirement(statement="Before modifying a pending order's items, the agent reminds the customer "
                       "to confirm they have provided all the items they want to modify.")
def reminds_the_customer_to_confirm_all_items_before_modifying_a_pending_orders_items():
    for call in calls_named("modify_pending_order_items"):
        judge()


@requirement(statement="The agent sends a return's refund to a payment method the customer "
                       "provides, which is either the original payment method or an existing gift "
                       "card.")
def refunds_a_return_to_a_payment_method_the_customer_provides_that_is_original_or_a_gift_card():
    for call in calls_named("return_delivered_order_items"):
        method_id = call.arguments["payment_method_id"]
        methods = [method for method in records(before=call)["user"]["payment_methods"]
                   if method["id"] == method_id]
        check(any(method["source"] == "gift_card" for method in methods)
              or any(method_id in first_payment_method_ids(order)
                     for order in orders_the_call_names(call)))
        judge()


@requirement(statement="When the agent states what a return does, it states that the order status "
                       "changes to 'return requested' and the customer receives an email "
                       "regarding how to return the items.")
def states_the_status_and_the_email_when_stating_what_a_return_does():
    if any(order["status"] == "delivered" for order in records(at="start")["orders"]):
        judge()


@requirement(statement="The agent exchanges an order only if its status is 'delivered', and "
                       "checks its status before exchanging.")
def exchanges_only_a_delivered_order_after_reading_its_details():
    for call in calls_named("exchange_delivered_order_items"):
        check(any(order["status"] == "delivered" for order in orders_the_call_names(call)))
        check(len(successful_order_reads_before(call)) > 0)


@requirement(statement="Before exchanging, the agent reminds the customer to confirm they have "
                       "provided all the items to be exchanged.")
def reminds_the_customer_to_confirm_all_items_before_exchanging():
    for call in calls_named("exchange_delivered_order_items"):
        judge()


@requirement(statement="The agent exchanges each item of a delivered order only to an available "
                       "new item of the same product with a different product option, with no "
                       "change of product type.")
def exchanges_each_item_only_to_an_available_item_of_the_same_product_with_other_options():
    for call in calls_named("exchange_delivered_order_items"):
        ordered_items = [item for order in orders_the_call_names(call) for item in order["items"]]
        old_ids = call.arguments["item_ids"]
        new_ids = call.arguments["new_item_ids"]
        check(len(old_ids) == len(new_ids))
        for old_id, new_id in zip(old_ids, new_ids):
            olds = [item for item in ordered_items if item["item_id"] == old_id]
            news = product_variant_pairs_with_item_id(records(before=call)["products"], new_id)
            check(any(variant["available"] for _, variant in news))
            check(any(product["product_id"] == old["product_id"]
                      for product, _ in news for old in olds))
            check(any(variant["options"] != old["options"]
                      for _, variant in news for old in olds))


@requirement(statement="When the agent states what an exchange does, it states that the order "
                       "status changes to 'exchange requested', the customer receives an email "
                       "regarding how to return the items, and there is no need to place a new "
                       "order.")
def states_the_status_the_email_and_no_new_order_when_stating_what_an_exchange_does():
    if any(order["status"] == "delivered" for order in records(at="start")["orders"]):
        judge()
