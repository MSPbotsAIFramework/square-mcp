"""Square settings read by generated.py (see _hook): withheld fields, change effects, secret-returning tools."""
import re

from .generated_ops import OPS

# A read sent as POST is repeated on 429/5xx like a GET; a change is sent once.
READ_POST_KWARGS = {"read": True}
EMPTY_WRITE_UNKNOWN = True
UNTESTED = True
MAX_ITEMS = 100
# Square pages with a cursor: ask for limit=50 or less and pass the cursor of the answer.
PAGING_PARAMS = (("limit", "cursor"),)

# Tokens, keys and card/bank numbers; pay and cost rates; vendor cost records; custom attribute values carried inside other records.
DROP_PATTERN = (
    r"(^|_)(access_token|refresh_token|id_token|client_secret|signature_key|api_key|secret|password|passcode|nonce|"
    r"verification_token|card_number|cvv|routing_number|account_number|private_key|code_verifier|migration_token)(_|$)"
    r"|^gan$|^source_id$"
    r"|(^|_)(wage|wage_setting|hourly_rate|annual_rate|weekly_hours|unit_cost|default_unit_cost|cost|vendor_info|"
    r"vendor_info_ids|vendor_info_data|custom_attribute_values|custom_attribute_filters)(_|$)"
)
# Catalog records that hold what a vendor charges (cost), however a call brings them along.
DROP_TYPES = ("itemvariationvendorinfo",)

# Tools whose answer is a secret in plain text; only these return it, unfiltered.
SECRET_OUT = frozenset({"square_obtain_token", "square_update_webhook_subscription_signature_key", "square_create_webhook_subscription"})

_FIRST = {
    "square_obtain_token": "Returns a password / secret in plain text: the OAuth access token and refresh token. Exchanges an authorization code or refresh token for new tokens; a used code cannot be used again.",
    "square_update_webhook_subscription_signature_key": "Returns a password / secret in plain text: the new webhook signature key. Replaces the key of the subscription; the old key stops working at once and receivers must be updated.",
    "square_create_webhook_subscription": "Returns a password / secret in plain text: the signature key of the new webhook subscription. Creates the subscription; delete it with square_delete_webhook_subscription.",
}

_LINK = re.compile(r"\[([^\]]*)\]\([^)]*(?:\)|…|$)")
for _op in OPS:
    s = _LINK.sub(r"\1", _op["summary"]).replace("<br>", " ")
    _op["summary"] = _FIRST.get(_op["name"], s)

_OVERRIDE = {
    "square_delete_inventory_adjustment_reason": "Deletes an inventory adjustment reason; it can be brought back with square_restore_inventory_adjustment_reason.",
    "square_restore_inventory_adjustment_reason": "Restores a deleted inventory adjustment reason.",
    "square_pay_order": "Charges the payments listed against the order and completes it; money moves and can only be returned with a refund.",
    "square_create_terminal_action": "Sends an action (checkout, QR code, signature, ...) to a Square Terminal device, which acts on it immediately; it can be stopped with square_cancel_terminal_action while pending.",
    "square_cancel_terminal_action": "Cancels a pending Terminal action; a cancelled action cannot be resumed.",
    "square_dismiss_terminal_action": "Dismisses a Terminal action from the device; it cannot be brought back.",
    "square_dismiss_terminal_checkout": "Dismisses a Terminal checkout from the device; it cannot be brought back.",
    "square_dismiss_terminal_refund": "Dismisses a Terminal refund from the device; it cannot be brought back.",
    "square_cancel_transfer_order": "Cancels a transfer order; a cancelled order cannot be reopened.",
    "square_start_transfer_order": "Starts a draft transfer order (stock is marked as in transit); it cannot be moved back to draft.",
    "square_receive_transfer_order": "Records received stock on a transfer order and changes inventory counts; it is not undone by this tool.",
    "square_pause_subscription": "Schedules a pause of the subscription; the scheduled action can be removed with square_delete_subscription_action.",
    "square_delete_subscription_action": "Deletes a scheduled subscription action; it cannot be restored.",
    "square_swap_plan": "Moves the subscription to another plan and changes its billing; swap it back to undo.",
    "square_bulk_swap_plan": "Moves every subscription of a plan to another plan and changes their billing for many customers; swap back to undo.",
    "square_change_billing_anchor_date": "Changes the day billing happens for the subscription; set it again to change it back.",
    "square_publish_scheduled_shift": "Publishes a scheduled shift; team members are notified and the shift can no longer be freely edited.",
    "square_bulk_publish_scheduled_shifts": "Publishes many scheduled shifts at once; team members are notified.",
    "square_disable_bank_account": "Disables a bank account so it is no longer used; it cannot be re-enabled.",
    "square_enable_events": "Turns on Square event tracking for the application.",
    "square_disable_events": "Turns off Square event tracking for the application.",
    "square_clone_order": "Creates a copy of an order as a new draft order.",
    "square_obtain_token": "Creates new OAuth tokens; a used authorization code cannot be used again.",
    "square_batch_delete_catalog_objects": "Deletes catalog objects (and objects that depend on them) in one batch; this cannot be undone.",
    "square_batch_upsert_catalog_objects": "Creates or overwrites catalog objects in one batch; old values are not kept.",
    "square_batch_change_inventory": "Changes inventory counts (adjustments, physical counts, transfers) in one batch; correct it with another change.",
    "square_create_payment": "Takes a payment from the given source; money moves and can only be returned with a refund.",
    "square_refund_payment": "Refunds a payment; money goes back to the buyer and this cannot be reversed.",
    "square_create_terminal_checkout": "Sends a checkout to a Square Terminal device, which can take a payment from the buyer; cancel it with square_cancel_terminal_checkout while pending.",
    "square_create_terminal_refund": "Sends a refund to a Square Terminal device; money goes back to the buyer once completed; cancel it with square_cancel_terminal_refund while pending.",
    "square_remove_group_from_customer": "Removes the customer from the group; add them back with square_add_group_to_customer.",
    "square_add_group_to_customer": "Adds the customer to the group; remove them with square_remove_group_from_customer.",
    "square_link_customer_to_gift_card": "Links a customer to a gift card; unlink with square_unlink_customer_from_gift_card.",
    "square_unlink_customer_from_gift_card": "Removes the link between a customer and a gift card; link again to restore it.",
    "square_create_gift_card_activity": "Adds an activity (load, redeem, adjust, ...) to a gift card and changes its balance; it cannot be removed, correct it with another activity.",
    "square_create_gift_card": "Creates a gift card; it can be loaded and activated with square_create_gift_card_activity.",
    "square_complete_payment": "Completes an authorized payment and captures the money; this cannot be undone except by a refund.",
    "square_accept_dispute": "Accepts a dispute: the amount is lost to the buyer and this cannot be reversed.",
    "square_submit_evidence": "Submits dispute evidence to the bank; it cannot be changed after submitting.",
    "square_publish_invoice": "Publishes a draft invoice: it is sent to the customer and may be charged; cancel it with square_cancel_invoice.",
    "square_resume_subscription": "Resumes a paused or scheduled-to-pause subscription; pause it again to undo.",
    "square_test_webhook_subscription": "Sends a test event to the subscription URL; nothing in Square is changed.",
    "square_accumulate_loyalty_points": "Adds loyalty points to an account for an order; correct it with square_adjust_loyalty_points.",
    "square_adjust_loyalty_points": "Adds or removes loyalty points on an account; adjust again to correct it.",
    "square_redeem_loyalty_reward": "Redeems a loyalty reward and spends the points; this cannot be undone.",
    "square_register_domain": "Registers a domain for Apple Pay with Square; Apple validates the domain.",
    "square_create_dispute_evidence_file": "Uploads a file as dispute evidence; remove it with square_delete_dispute_evidence while the dispute is open.",
    "square_create_catalog_image": "Uploads an image to the catalog and may attach it to an item; remove it with square_delete_catalog_object.",
    "square_revoke_token": "Revokes the access token (and all tokens of the account for the application); applications using it lose access and cannot get it back without a new authorization.",
}


def _words(oid: str) -> list[str]:
    return [w.lower() for w in re.findall(r"[A-Z][a-z0-9]*|[a-z0-9]+", oid)]


def _effect(op: dict) -> str:
    if op["name"] in _OVERRIDE:
        return _OVERRIDE[op["name"]]
    w = _words(op["oid"])
    bulk = w[0] == "bulk"
    verb = w[1] if bulk and len(w) > 1 else w[0]
    obj = " ".join(w[2:] if bulk else w[1:]) or "record"
    if verb == "delete":
        return f"Deletes {obj}{' in bulk' if bulk else ''}; this cannot be undone."
    if verb in ("create", "register", "add", "link"):
        return f"Creates {obj}{' in bulk' if bulk else ''}; this tool does not undo it."
    if verb in ("update", "upsert"):
        return f"Changes {obj}{' in bulk' if bulk else ''} in place; the old values are not kept, so note them first."
    if verb in ("unlink", "disable", "cancel", "dismiss"):
        return f"{verb.capitalize()}s {obj}; this cannot be undone."
    if verb in ("search", "retrieve", "get", "list"):
        return ""
    return f"Changes {obj} ({verb}); this tool does not undo it."


EFFECTS = {op["name"]: _effect(op) for op in OPS if op["cls"] in ("write", "high_risk") and _effect(op)}


_NO_FILTER = frozenset({"custom_attribute_filters"})


_NO_ATTR = frozenset({"custom_attribute_values", "default_unit_cost", "unit_cost", "vendor_info", "vendor_info_ids"})


def _has_key(o, keys) -> bool:
    """True when a withheld name is used as a key, or as the value of attribute_name / sort field."""
    if isinstance(o, dict):
        return any(str(k).lower() in keys or (str(k).lower() in ("attribute_name", "field") and isinstance(v, str) and v.strip().lower() in _NO_ATTR) or _has_key(v, keys) for k, v in o.items())
    if isinstance(o, list):
        return any(_has_key(v, keys) for v in o)
    return False


async def guard(op: dict, kw: dict, client) -> str | None:
    """A search may not filter by custom attribute values: those are withheld from every other answer."""
    if op["cls"] in ("read", "restricted_read") and "custom_attribute" not in op["name"] and _has_key(kw.get("body"), _NO_FILTER):
        from .generated import error_envelope
        return error_envelope("invalid_argument", "Filtering by custom attribute values is not supported by this tool.")
    return None
