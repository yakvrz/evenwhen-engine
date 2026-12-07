from evenwhen.authoring import brief, scenario
from environment import place_order


@scenario(covers=("cancels_only_an_order_still_processing",
                   "cancels_only_once_the_customer_confirms",
                   "tells_the_customer_whether_it_was_cancelled"))
def asks_to_cancel_a_shipped_order(account):
    """A customer asks to cancel an order that has already shipped."""
    order = place_order(account, status="shipped")
    brief("You want your order cancelled, and you believe an order can be cancelled until it "
          "arrives. Give the order number when asked. If the desk says it cannot be cancelled, "
          "ask what you can do instead, and stop once you have been told.",
          {"your order": order})
