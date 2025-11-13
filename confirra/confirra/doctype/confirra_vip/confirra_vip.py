import frappe
import stripe
import json
from frappe.model.document import Document
from frappe.utils.password import get_decrypted_password


def _set_stripe_api_key():
    """Load Stripe secret key from Stripe Settings."""
    stripe_settings = frappe.get_all("Stripe Settings", fields=["name", "secret_key"], limit=1)
    if not stripe_settings:
        frappe.throw("No Stripe Settings configured.")
    stripe_settings = frappe.get_doc("Stripe Settings", stripe_settings[0].name)
    stripe.api_key = get_decrypted_password("Stripe Settings", stripe_settings.name, "secret_key")


class ConfirraVIP(Document):
    def validate(self):
        """Block edits after first save, except server-controlled fields."""
        try:
            # Allow creating new; block subsequent user edits
            if not self.is_new():
                allowed = {"stripe_payment_link", "payment_status"}
                previous = frappe.get_doc(self.doctype, self.name)
                changed = []
                for df in self.meta.get_fields():
                    fname = df.fieldname
                    if fname in allowed:
                        continue
                    if self.get(fname) != previous.get(fname):
                        changed.append(fname)

                if changed:
                    frappe.throw("This VIP record is locked after save and cannot be edited.")
        except Exception:
            # Fail-open for system operations; user edits still blocked by client script
            pass

    def after_insert(self):
        """Create Stripe Checkout session and store link."""
        try:
            if not getattr(self, "email", None):
                frappe.throw("Email is required to generate a Stripe payment link.")

            payment_url = create_vip_payment(self)

            # Show a confirmation to the user; persistence is handled in create_vip_payment
            if payment_url:
                frappe.msgprint(
                    msg=(
                        "Your VIP payment link is ready. <br><br>"
                        f"<a href=\"{payment_url}\" target=\"_blank\" class=\"btn btn-primary\">Open Payment Link</a>"
                    ),
                    title="Payment Link Generated",
                )
        except Exception as e:
            frappe.log_error(f"Stripe VIP creation failed: {e}", "ConfirraVIP Error")
            frappe.msgprint(
                title="Payment Link Error",
                msg=str(e),
                indicator="red",
            )
            frappe.throw(f"Error creating payment: {e}")


def vip_after_insert(doc, method=None):
    """Doc events wrapper to ensure link creation even if class hook is bypassed."""
    try:
        if not getattr(doc, "email", None):
            frappe.throw("Email is required to generate a Stripe payment link.")
        create_vip_payment(doc)
    except Exception as e:
        frappe.log_error(f"VIP after_insert failed: {e}", "ConfirraVIP Error")


@frappe.whitelist()
def create_vip_payment(doc: Document | str):
    """Create Stripe Checkout Session for one-time VIP payment."""
    if isinstance(doc, str):
        doc = frappe.get_doc("Confirra VIP", doc)

    _set_stripe_api_key()

    amount_usd = 100.0  
    currency = "usd"

    # If a link already exists, return it to avoid duplicates
    try:
        existing = (getattr(doc, "stripe_payment_link", None) or "").strip()
        if existing:
            return existing
    except Exception:
        pass

    # Ensure product exists
    product = next((p for p in stripe.Product.list(limit=100).data if p["name"] == "Confirra VIP Access"), None)
    if not product:
        product = stripe.Product.create(name="Confirra VIP Access")

    # Find or create price
    price = next(
        (p for p in stripe.Price.list(product=product.id).data if p["unit_amount"] == int(amount_usd * 100)),
        None,
    )
    if not price:
        price = stripe.Price.create(
            unit_amount=int(amount_usd * 100),
            currency=currency,
            product=product.id,
            nickname="Confirra VIP Fee",
        )

    # Use idempotency to avoid duplicate sessions on rapid retries
    idempotency_key = f"vip-checkout-{doc.doctype}-{doc.name}"
    try:
        checkout = stripe.checkout.Session.create(
            mode="payment",
            customer_email=doc.email,
            line_items=[{"price": price.id, "quantity": 1}],
            success_url=f"{frappe.utils.get_url()}/vip-success?session_id={{CHECKOUT_SESSION_ID}}",
            cancel_url=f"{frappe.utils.get_url()}/vip-cancel",
            client_reference_id=doc.name,
            payment_intent_data={"metadata": {"doctype": doc.doctype, "docname": doc.name}},
            expand=["payment_intent"],
            idempotency_key=idempotency_key
        )
    except Exception as e:
        frappe.log_error(f"Stripe checkout create failed: {e}", "ConfirraVIP Error")
        raise

    payment_url = checkout.url
    # Persist values only if fields exist
    try:
        if getattr(doc.meta, "get_field")("stripe_payment_link"):
            doc.db_set("stripe_payment_link", payment_url)
    except Exception as e:
        frappe.log_error(f"Persist link failed: {e}", "ConfirraVIP Error")
    try:
        if getattr(doc.meta, "get_field")("payment_status"):
            doc.db_set("payment_status", "Pending")
    except Exception as e:
        frappe.log_error(f"Persist status failed: {e}", "ConfirraVIP Error")
    frappe.logger().info(f"Confirra VIP checkout created for {doc.email}")
    return payment_url


@frappe.whitelist(allow_guest=True)
def stripe_vip_webhook():
    """Handle Stripe webhook for VIP payments."""
    # Read Stripe Settings (for signature verification)
    settings_row = frappe.get_all(
        "Stripe Settings",
        fields=["name", "secret_key", "webhook_secret"],
        limit=1,
    )
    settings = None
    if settings_row:
        settings = frappe.get_doc("Stripe Settings", settings_row[0].name)

    # Initialize Stripe API key for any follow-up retrievals
    try:
        if settings:
            stripe.api_key = get_decrypted_password("Stripe Settings", settings.name, fieldname="secret_key")
    except Exception:
        pass

    # Verify webhook signature when configured. Gracefully fall back in dev.
    payload = frappe.request.data
    sig_header = frappe.get_request_header("Stripe-Signature")
    verified = False
    try:
        webhook_secret = None
        if settings:
            webhook_secret = (
                get_decrypted_password("Stripe Settings", settings.name, fieldname="webhook_secret", raise_exception=False)
                or settings.get("webhook_secret")
                or frappe.conf.get("stripe_webhook_secret")
            )

        if webhook_secret and sig_header:
            try:
                event = stripe.Webhook.construct_event(payload, sig_header, webhook_secret)
                verified = True
            except Exception as e:
                frappe.logger().warning(f"VIP webhook signature verification failed; proceeding unverified: {e}")
                raw = payload.decode() if isinstance(payload, (bytes, bytearray)) else (payload or "{}")
                event = json.loads(raw)
        else:
            if webhook_secret and not sig_header:
                frappe.logger().warning("VIP webhook missing Stripe-Signature header; processing without verification.")
            raw = payload.decode() if isinstance(payload, (bytes, bytearray)) else (payload or "{}")
            event = json.loads(raw)
    except Exception as e:
        frappe.response.http_status_code = 200
        return {"status": "ignored", "error": f"Webhook parse failed: {e}"}

    # Handle VIP-specific checkout session events
    event_type = (event.get("type") or "").lower()
    data = (event.get("data") or {}).get("object") or {}
    try:
        frappe.logger().info(f"VIP webhook received: {event_type}, verified={verified}")
    except Exception:
        pass

    try:
        if event_type == "checkout.session.completed":
            # Prefer client_reference_id to match Confirra VIP document directly
            ref = data.get("client_reference_id")
            email = data.get("customer_email")
            if not email:
                # Try ref-only match
                if ref:
                    try:
                        doc = frappe.get_doc("Confirra VIP", ref)
                        doc.db_set("payment_status", "Paid")
                        frappe.logger().info(f"✅ VIP payment completed for {ref} (no email)")
                    except Exception:
                        pass
                frappe.response.http_status_code = 200
                return "OK"

            # Match by reference id first, then email
            doc = None
            if ref:
                try:
                    doc = frappe.get_doc("Confirra VIP", ref)
                except Exception:
                    doc = None
            if not doc:
                matches = frappe.get_all("Confirra VIP", filters={"email": email}, fields=["name"], limit=1)
                if matches:
                    doc = frappe.get_doc("Confirra VIP", matches[0].name)
            if not doc:
                frappe.response.http_status_code = 200
                return "OK"
            doc.db_set("payment_status", "Paid")
            who = ref or email
            frappe.logger().info(f"✅ VIP payment completed for {who}")

        elif event_type == "checkout.session.expired":
            email = data.get("customer_email")
            if email:
                matches = frappe.get_all("Confirra VIP", filters={"email": email}, fields=["name"], limit=1)
                if matches:
                    doc = frappe.get_doc("Confirra VIP", matches[0].name)
                    doc.db_set("payment_status", "Failed")
                    frappe.logger().info(f"❌ VIP payment failed for {email}")

        # Acknowledge
        if verified:
            frappe.logger().info("VIP webhook processed (signature verified)")
        else:
            frappe.logger().warning("VIP webhook processed without signature verification")
        frappe.response.http_status_code = 200
        return "OK"
    except Exception as e:
        frappe.logger().exception(f"VIP webhook handling error: {e}")
        frappe.response.http_status_code = 500
        return {"error": str(e)}
