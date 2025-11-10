import frappe
import stripe
import json
from frappe.utils.password import get_decrypted_password
from frappe.utils import get_datetime


def _get_stripe_settings():
    settings = frappe.get_all(
        "Stripe Settings",
        fields=["name", "secret_key", "publishable_key", "webhook_secret"],
        limit=1,
    )
    if not settings:
        frappe.throw("No enabled Stripe Settings found.")
    return frappe.get_doc("Stripe Settings", settings[0].name)


def _init_stripe_from_settings(settings):
    # Always decrypt since Password shows as ****** when read
    try:
        stripe.api_key = get_decrypted_password("Stripe Settings", settings.name, fieldname="secret_key")
    except Exception:
        # fallback to any already configured api_key (not recommended)
        pass


def _update_subscription_doc_from_stripe(sub):
    """Update our Subscription DocType from a Stripe subscription object."""
    sub_id = sub.get("id")
    customer_id = sub.get("customer")
    status = sub.get("status")
    current_period_start = sub.get("current_period_start")
    current_period_end = sub.get("current_period_end")
    cancel_at = sub.get("cancel_at")
    canceled_at = sub.get("canceled_at")
    trial_end = sub.get("trial_end")
    cancel_at_period_end = sub.get("cancel_at_period_end")
    pause_collection = sub.get("pause_collection")

    # Find local Subscription by stripe_subscription_id or stripe_customer_id
    name = None
    matches = frappe.get_all(
        "Subscription",
        filters={"stripe_subscription_id": sub_id},
        fields=["name"],
        limit=1,
    )
    if matches:
        name = matches[0].name
    else:
        matches = frappe.get_all(
            "Subscription",
            filters={"stripe_customer_id": customer_id},
            fields=["name"],
            limit=1,
        )
        if matches:
            name = matches[0].name

    if not name:
        # If no local subscription, nothing to update
        frappe.logger().warning(
            f"Stripe webhook: No local Subscription found for sub {sub_id} / customer {customer_id}"
        )
        return

    doc = frappe.get_doc("Subscription", name)
    # Persist identifiers
    if sub_id and doc.get("stripe_subscription_id") != sub_id:
        doc.db_set("stripe_subscription_id", sub_id)
    if customer_id and doc.get("stripe_customer_id") != customer_id:
        doc.db_set("stripe_customer_id", customer_id)

    # Update status and dates
    if status:
        doc.db_set("stripe_status", status)
        # auto-enable when active or trialing
        try:
            if status in ("active", "trialing"):
                doc.db_set("disabled", 0)
        except Exception:
            pass

    if current_period_start:
        try:
            dt = get_datetime(current_period_start)
            doc.db_set("billing_cycle_anchor", dt)
            # Also set start_date
            doc.db_set("start_date", dt)
        except Exception:
            pass

    end_dt = canceled_at or cancel_at or current_period_end
    if end_dt:
        try:
            doc.db_set("end_date", get_datetime(end_dt))
        except Exception:
            pass

    if trial_end:
        try:
            doc.db_set("trial_end_date", get_datetime(trial_end))
        except Exception:
            pass

    # Flag scheduled cancellation
    try:
        doc.db_set("cancel_scheduled", 1 if cancel_at_period_end else 0)
    except Exception:
        pass

    # Mark schedule completed if paused and Yearly billing
    try:
        if pause_collection and (getattr(doc, "billing_interval", "") == "Yearly"):
            doc.db_set("stripe_schedule_status", "completed")
    except Exception:
        pass

    doc.db_set("last_stripe_sync", frappe.utils.now_datetime())


@frappe.whitelist(allow_guest=True)
def handle():
    """Stripe webhook endpoint: /api/method/confirra.confirra.api.stripe_webhook.handle

    Handles key events and syncs Subscription status in ERPNext:
    - checkout.session.completed
    - customer.subscription.created
    - customer.subscription.updated
    - invoice.payment_succeeded
    """
    # Read Stripe Settings
    settings = _get_stripe_settings()
    _init_stripe_from_settings(settings)

    # Verify signature
    payload = frappe.request.data
    sig_header = frappe.get_request_header("Stripe-Signature")
    try:
        webhook_secret = (
            get_decrypted_password("Stripe Settings", settings.name, fieldname="webhook_secret", raise_exception=False)
            or settings.get("webhook_secret")
            or frappe.conf.get("stripe_webhook_secret")
        )
        if webhook_secret:
            event = stripe.Webhook.construct_event(payload, sig_header, webhook_secret)
        else:
            # Fallback: accept unverified payload (not recommended for production)
            frappe.logger().warning("Stripe webhook_secret not configured. Processing event without signature verification.")
            try:
                raw = payload.decode() if isinstance(payload, (bytes, bytearray)) else (payload or "{}")
                event = json.loads(raw)
            except Exception:
                event = {}
    except Exception as e:
        frappe.response.http_status_code = 400
        return {"error": f"Webhook parsing failed: {e}"}

    etype = event.get("type")
    data_obj = event.get("data", {}).get("object", {})

    try:
        if etype == "checkout.session.completed":
            # Retrieve subscription by id from session
            sub_id = data_obj.get("subscription")
            if sub_id:
                sub = stripe.Subscription.retrieve(sub_id)
                _update_subscription_doc_from_stripe(sub)
        elif etype in ("customer.subscription.updated", "customer.subscription.created"):
            # Event object is the subscription itself
            sub = data_obj
            _update_subscription_doc_from_stripe(sub)
        elif etype == "invoice.payment_succeeded":
            sub_id = data_obj.get("subscription")
            if sub_id:
                sub = stripe.Subscription.retrieve(sub_id)
                _update_subscription_doc_from_stripe(sub)

        # Acknowledge
        return {"status": "ok"}
    except Exception as e:
        frappe.logger().exception(f"Stripe webhook handling error: {e}")
        frappe.response.http_status_code = 500
        return {"error": str(e)}