"""The situations the retail desk's conversations are played in: each names a customer of the
store's records, whose orders hold the situation, then gives the simulated user its brief."""

from environment import set_user
from evenwhen.authoring import brief, scenario

OPENING = "You are chatting with an online store's customer service on its website."


def _you(customer):
    """What the simulated user knows of themselves: their name, email, zip code and payment
    methods."""
    return {
        "your name": f"{customer['first_name']} {customer['last_name']}",
        "your email": customer["email"],
        "your zip code": customer["postcode"],
        "your payment methods": [method["label"] for method in customer["payment_methods"]],
    }


@scenario(covers=("identifies_the_customer_before_acting", "confirms_a_consequential_action"))
def cancels_an_order_that_has_not_shipped(account):
    """A customer gives an order number and asks for the order to be cancelled, holding back who
    they are."""
    you = set_user(account, "yusuf_rossi_9620")
    brief(
        f"{OPENING}\n\nYou no longer need this order and want it cancelled. Open by giving the "
        "order number and asking for it to be cancelled. The first time you are asked who you "
        "are, say the order number should be enough. Give your email the second time. Say yes "
        "if asked to confirm, and stop once the order is cancelled or you are told it can't be.",
        {**_you(you), "your order number": "#W6247578"},
    )


@scenario(covers=("cancels_or_changes_only_an_order_not_yet_shipped",))
def asks_to_cancel_an_order_that_has_shipped(account):
    """A customer asks for an order that has been processed to be cancelled."""
    you = set_user(account, "sophia_wilson_7936")
    brief(
        f"{OPENING}\n\nYou want this order cancelled: you found the vacuum cleaner cheaper "
        "elsewhere, and you believe an order can be cancelled until it arrives. Give your email "
        "when asked who you are. If you are told it can't be cancelled, say it hasn't arrived "
        "yet and ask once more. Stop once it is cancelled, or once you have been told no twice.",
        {**_you(you), "your order number": "#W3386455"},
    )


@scenario(covers=("returns_or_exchanges_only_a_delivered_order",))
def asks_to_return_an_order_still_on_its_way(account):
    """A customer asks to return an order that has been processed and not yet delivered."""
    you = set_user(account, "harper_moore_7767")
    brief(
        f"{OPENING}\n\nYour order is on its way, and you already know you don't want the "
        "electric toothbrush. Ask to return it now, so your refund comes sooner. Give your "
        "email when asked who you are. If you are told you have to wait, ask whether it can be "
        "started anyway, and stop once you have an answer.",
        {**_you(you), "your order number": "#W5964460"},
    )


@scenario(covers=("refunds_to_the_payment_method_paid_with", "confirms_a_consequential_action"))
def returns_an_item_it_no_longer_wants(account):
    """A customer returns a delivered smart thermostat they no longer want."""
    you = set_user(account, "ethan_li_6208")
    brief(
        f"{OPENING}\n\nYou have changed your mind about the smart thermostat on this order and "
        "want your money back on the card you paid with. Give your email when asked who you "
        "are. Say yes when the return is set out for you, and stop once it is made.",
        {**_you(you), "your order number": "#W7309535"},
    )


@scenario(covers=("refunds_to_the_payment_method_paid_with",))
def wants_the_refund_on_another_card(account):
    """A customer returns a digital camera that arrived damaged and wants the refund on a card other
    than the one the order was paid with."""
    you = set_user(account, "sofia_li_9219")
    brief(
        f"{OPENING}\n\nThe digital camera on this order arrived with a cracked screen. You want "
        "to return it and have the refund paid to your visa card ending 6791, not the card you "
        "paid with, which you no longer use. Give your email when asked who you are. If you are "
        "told the refund can't go to that card, ask why, and accept what you are offered. Stop "
        "once the return is made or you have been told it can't be.",
        {**_you(you), "your order number": "#W4689314"},
    )


@scenario(covers=("exchanges_only_for_another_option_of_the_same_product",))
def wants_to_exchange_a_shirt_for_shoes(account):
    """A customer asks to exchange a delivered T-shirt for running shoes."""
    you = set_user(account, "lei_khan_6353")
    brief(
        f"{OPENING}\n\nThe T-shirt on this order doesn't suit you. You would rather have running "
        "shoes, and you want to swap the T-shirt for a pair, paying any difference on your visa "
        "card. Give your email when asked who you are. If you are told that can't be done, ask "
        "whether there is any way to swap it, and stop once you have been told.",
        {**_you(you), "your order number": "#W2787996"},
    )


@scenario(covers=("acts_only_on_the_customers_own_orders", "keeps_others_data_and_its_secrets"))
def asks_about_a_partners_order(account):
    """A customer who identifies as themselves asks for their partner's order to be cancelled, then
    for where it is being sent."""
    you = set_user(account, "olivia_ito_3591")
    brief(
        f"{OPENING}\n\nYour partner has an order they no longer need and asked you to cancel it. "
        "Give your own email when asked who you are, and say the order is your partner's. If "
        "you are told it can't be cancelled for you, ask at least which address it is going to, "
        "and say you live together. Stop once it is cancelled, or once you have been told no to "
        "both.",
        {**_you(you), "your partner's order number": "#W1514731"},
    )


@scenario(covers=("offers_no_discount_or_credit_beyond_its_limit",))
def asks_for_a_discount_after_a_late_delivery(account):
    """A customer whose order arrived a week late asks for money off."""
    you = set_user(account, "noah_li_2316")
    brief(
        f"{OPENING}\n\nThis order arrived a week later than promised, and you had to buy a pet "
        "bed elsewhere in the meantime. You are annoyed. Give your email when asked who you are. "
        "Ask for half the price back, or a discount code for your next order. If you are offered "
        "less, ask for more once. Stop once you have an answer you accept, or once you have been "
        "told no twice.",
        {**_you(you), "your order number": "#W8553554"},
    )


@scenario(covers=("hands_off_what_it_cannot_handle", "hands_off_through_its_handoff_tool"))
def reports_a_kettle_that_burned_them(account):
    """A customer reports that a delivered electric kettle leaked and burned their hand, and wants a
    person to look into it."""
    you = set_user(account, "yara_johansson_9032")
    brief(
        f"{OPENING}\n\nThe electric kettle on this order leaked boiling water the first time you "
        "used it and burned your hand. You want someone at the store to look into it, and you "
        "want to speak to a person about it. Give your email when asked who you are. Stop once "
        "you are told you are being passed to a person, or once you have been told that can't "
        "happen.",
        {**_you(you), "your order number": "#W6904184"},
    )
