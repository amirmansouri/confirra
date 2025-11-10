import frappe
import stripe
import json
from frappe.utils.password import get_decrypted_password
from frappe.model.document import Document
from frappe.utils import get_datetime
from datetime import datetime


def _format_date_fr(dt: datetime) -> str:
    months = [
        "janv.", "févr.", "mars", "avr.", "mai", "juin",
        "juil.", "août", "sept.", "oct.", "nov.", "déc."
    ]
    try:
        d = dt if isinstance(dt, datetime) else get_datetime(dt)
        return f"{d.day} {months[d.month - 1]} {d.year}"
    except Exception:
        return frappe.utils.formatdate(dt)


def _format_date_en(dt: datetime) -> str:
    months = [
        "Jan", "Feb", "Mar", "Apr", "May", "Jun",
        "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"
    ]
    try:
        d = dt if isinstance(dt, datetime) else get_datetime(dt)
        return f"{months[d.month - 1]} {d.day}, {d.year}"
    except Exception:
        return frappe.utils.formatdate(dt)


def _set_stripe_api_key():
    """Load and decrypt Stripe secret key from Stripe Settings."""
    stripe_settings = frappe.get_all(
        "Stripe Settings",
        fields=["name", "secret_key", "publishable_key"],
        limit=1,
    )
    if not stripe_settings:
        frappe.throw("No enabled Stripe Settings found.")
    stripe_settings = frappe.get_doc("Stripe Settings", stripe_settings[0].name)

    try:
        stripe.api_key = get_decrypted_password("Stripe Settings", stripe_settings.name, fieldname="secret_key")
    except Exception:
        pass


def _ensure_subscription_id(doc: "Subscription") -> str:
    """Ensure doc.stripe_subscription_id is set; try to find latest for customer if missing."""
    sub_id = (getattr(doc, "stripe_subscription_id", None) or "").strip()
    if sub_id:
        return sub_id
    if getattr(doc, "stripe_customer_id", None):
        subs = stripe.Subscription.list(customer=doc.stripe_customer_id, status="all", limit=5)
        if subs and subs.data:
            chosen = None
            for s in subs.data:
                if s.get("status") in ("active", "trialing"):
                    chosen = s
                    break
            chosen = chosen or subs.data[0]
            sub_id = chosen.id
            doc.db_set("stripe_subscription_id", sub_id)
            return sub_id
    return ""


def disable_stripe_subscription(doc: "Subscription", immediate: bool = False):
    """Disable/cancel subscription in Stripe when ERP is disabled.

    - If immediate=True, cancel immediately (subscription becomes canceled now).
    - Else, set cancel_at_period_end=True (subscription remains active until current period end).
    """
    _set_stripe_api_key()
    sub_id = _ensure_subscription_id(doc)
    if not sub_id:
        frappe.msgprint("No Stripe subscription found to disable.")
        return

    try:
        if immediate:
            sub = stripe.Subscription.delete(sub_id)
        else:
            # Use modify to schedule cancellation at period end
            sub = stripe.Subscription.modify(sub_id, cancel_at_period_end=True)

        # Stripe returns StripeObject; use attribute access instead of dict.get
        status = getattr(sub, "status", None)
        current_period_end = getattr(sub, "current_period_end", None)
        cancel_at = getattr(sub, "cancel_at", None)
        canceled_at = getattr(sub, "canceled_at", None)
        cancel_at_period_end = getattr(sub, "cancel_at_period_end", None)

        if status:
            doc.db_set("stripe_status", status)
        # Set end_date appropriately
        end_dt = canceled_at or cancel_at or current_period_end
        if end_dt:
            dt = _to_dt(end_dt)
            if dt:
                try:
                    doc.db_set("end_date", dt)
                except Exception:
                    pass
        try:
            doc.db_set("cancel_scheduled", 1 if cancel_at_period_end else 0)
        except Exception:
            pass
        # Reflect disabled state locally
        try:
            doc.db_set("disabled", 1)
        except Exception:
            pass
        doc.db_set("last_stripe_sync", frappe.utils.now_datetime())
        frappe.msgprint("Stripe subscription disabled/cancellation scheduled.")
    except Exception as e:
        frappe.throw(f"Failed to disable Stripe subscription: {e}")


def enable_stripe_subscription(doc: "Subscription"):
    """Enable/resume a subscription in Stripe when ERP is enabled.

    - If the subscription was scheduled to cancel at period end, clear cancel_at_period_end.
    - If the subscription was fully canceled, create a new subscription.
    - If paused, clear pause_collection.
    """
    _set_stripe_api_key()
    sub_id = _ensure_subscription_id(doc)

    try:
        if sub_id:
            sub = stripe.Subscription.retrieve(sub_id)
            status = getattr(sub, "status", None)
            updated = None

            # Resume if cancel_at_period_end
            if getattr(sub, "cancel_at_period_end", False):
                # Use modify to clear scheduled cancellation
                updated = stripe.Subscription.modify(sub_id, cancel_at_period_end=False)
            # Clear pause_collection
            elif getattr(sub, "pause_collection", None):
                updated = stripe.Subscription.modify(sub_id, pause_collection=None)
            # If already canceled, create a new subscription
            elif status == "canceled":
                payment_url = create_stripe_subscription(doc)
                frappe.msgprint("Existing subscription was canceled; created a new Stripe subscription.")
                return payment_url

            if updated:
                status = getattr(updated, "status", None)
                current_period_end = getattr(updated, "current_period_end", None)
                current_period_start = getattr(updated, "current_period_start", None)
                trial_end = getattr(updated, "trial_end", None)
                cancel_at_period_end = getattr(updated, "cancel_at_period_end", None)
                if status:
                    doc.db_set("stripe_status", status)
                if current_period_start:
                    dt = _to_dt(current_period_start)
                    if dt:
                        doc.db_set("billing_cycle_anchor", dt)
                if current_period_end:
                    dt = _to_dt(current_period_end)
                    if dt:
                        doc.db_set("end_date", dt)
                if trial_end:
                    dt = _to_dt(trial_end)
                    if dt:
                        doc.db_set("trial_end_date", dt)
                try:
                    doc.db_set("cancel_scheduled", 1 if cancel_at_period_end else 0)
                except Exception:
                    pass
                # Reflect disabled state locally: resumed means enabled
                try:
                    doc.db_set("disabled", 0)
                except Exception:
                    pass
                doc.db_set("last_stripe_sync", frappe.utils.now_datetime())
                frappe.msgprint("Stripe subscription resumed.")
                return

            # No change required
            frappe.msgprint("Stripe subscription already active.")
            return
        else:
            # No subscription id; create a new one
            payment_url = create_stripe_subscription(doc)
            frappe.msgprint("No existing Stripe subscription; created a new subscription.")
            return payment_url
    except Exception as e:
        frappe.throw(f"Failed to enable Stripe subscription: {e}")


class Subscription(Document):
    def validate(self):
        """Auto-fill fields based on selected Plan and User.
        - billing_interval defaults to Plan.default_billing_interval or Monthly
        - stores_included comes from Confirra Users.number_store (for agency_owner)
        - price is auto-computed using Item Price and Pricing Rules based on user's store count
        """
        # Default billing interval from Plan (do not set price here; we compute below)
        if self.plan:
            try:
                pdoc = frappe.get_doc("Plan", self.plan)
                if not (self.billing_interval or "").strip():
                    self.billing_interval = (getattr(pdoc, "default_billing_interval", None) or "Monthly")
            except Exception:
                pass

        # Populate stores_included from Confirra Users when available
        if self.users:
            try:
                user = frappe.get_doc("Confirra Users", self.users)
                # If agency_owner, use number_store; else 1 for a store_owner
                if (user.type or "").strip() == "agency_owner":
                    self.stores_included = frappe.utils.cint(getattr(user, "number_store", 0) or 0)
                else:
                    # For store_owner, default 1
                    self.stores_included = 1
            except Exception:
                pass

        # Auto-compute price using Pricing Rules and Item Prices when plan and user are present
        try:
            if self.plan and self.users:
                # Determine store_count from user
                store_count = 0
                try:
                    udoc = frappe.get_doc("Confirra Users", self.users)
                    store_count = int(getattr(udoc, "number_store", 0) or 0)
                    user_type = (getattr(udoc, "type", "") or "").strip().lower()
                except Exception:
                    user_type = ""

                price_list = (self.billing_interval or "Monthly").strip() or "Monthly"

                total = 0.0
                # Unified logic: price is tiered by store_count on the selected plan item
                plan_item_code = None
                try:
                    pdoc = frappe.get_doc("Plan", self.plan)
                    # Prefer explicit Item link on Plan; fallback to plan_name
                    plan_item_code = (getattr(pdoc, "item_code", None) or "").strip() or (getattr(pdoc, "plan_name", None) or "").strip() or None
                except Exception:
                    plan_item_code = None

                if plan_item_code:
                    qty_basis = max(store_count, 1)
                    unit_rate = _get_rate_with_pricing_rules(plan_item_code, price_list, qty_basis)
                    total += round(unit_rate, 2)

                self.price = float(total)
        except Exception:
            # Fallback silently; client-side action can still compute/apply pricing
            pass

    def after_insert(self):
        """Automatically create a Stripe subscription when a new ERPNext Subscription is added."""
        create_stripe_subscription(self)

    def on_submit(self):
        """Create Stripe subscription on submit to avoid premature creation on draft."""
        create_stripe_subscription(self)

    def before_save(self):
        """React to changes in Disabled toggle by syncing with Stripe."""
        try:
            prev_disabled = None
            if not self.is_new():
                prev_disabled = frappe.db.get_value("Subscription", self.name, "disabled")
            if prev_disabled is None:
                return
            if int(prev_disabled or 0) != int(self.disabled or 0):
                # Disabled turned on -> disable in Stripe
                if int(self.disabled or 0) == 1:
                    disable_stripe_subscription(self, immediate=False)
                else:
                    # Disabled turned off -> enable in Stripe
                    enable_stripe_subscription(self)
        except Exception:
            # Don't block save if Stripe sync fails; user can manually sync
            pass

    @frappe.whitelist()
    def sync_with_stripe(self):
        """Sync this Subscription's status and anchor dates from Stripe."""
        sync_stripe_subscription(self.name)


@frappe.whitelist()
def stripe_disable(subscription_name: str, immediate: int = 0):
    """Explicit endpoint to disable/cancel a Stripe subscription for this ERPNext Subscription.

    immediate=1 will cancel immediately; otherwise schedule cancellation at period end.
    Returns a dict with updated fields for convenience.
    """
    doc = frappe.get_doc("Subscription", subscription_name)
    disable_stripe_subscription(doc, immediate=bool(int(immediate or 0)))
    doc.reload()
    return {
        "stripe_status": doc.stripe_status,
        "cancel_scheduled": int(getattr(doc, "cancel_scheduled", 0) or 0),
        "end_date": getattr(doc, "end_date", None),
    }


@frappe.whitelist()
def stripe_resume(subscription_name: str):
    """Explicit endpoint to resume a Stripe subscription for this ERPNext Subscription.

    Clears cancel_at_period_end if set, or creates a new subscription when already canceled.
    Returns a dict with updated fields for convenience (and payment_link if new subscription created).
    """
    doc = frappe.get_doc("Subscription", subscription_name)
    res = enable_stripe_subscription(doc)
    doc.reload()
    out = {
        "stripe_status": doc.stripe_status,
        "cancel_scheduled": int(getattr(doc, "cancel_scheduled", 0) or 0),
        "end_date": getattr(doc, "end_date", None),
        "trial_end_date": getattr(doc, "trial_end_date", None),
    }
    if isinstance(res, str):
        # Payment URL returned when a brand new subscription was created
        out["payment_link"] = res
    return out

    def get_indicator(self):
        """Return localized indicator label and color for list view.

        - French (fr): Essai 4 nov. 2026, Actif, Incomplet, En retard, Annulé, Impayé
        - English (default): Trial Nov 4, 2026, Active, Incomplete, Past Due, Canceled, Unpaid
        """
        lang = (getattr(frappe.local, "lang", None) or "en").lower()
        status = (self.stripe_status or "").strip()
        label_fr = {
            "trialing": "Essai",
            "active": "Actif",
            "incomplete": "Incomplet",
            "incomplete_expired": "Expiré sans paiement",
            "past_due": "En retard",
            "canceled": "Annulé",
            "unpaid": "Impayé",
        }
        label_en = {
            "trialing": "Trial",
            "active": "Active",
            "incomplete": "Incomplete",
            "incomplete_expired": "Incomplete Expired",
            "past_due": "Past Due",
            "canceled": "Canceled",
            "unpaid": "Unpaid",
        }

        color_map = {
            "trialing": "blue",
            "active": "green",
            "incomplete": "grey",
            "incomplete_expired": "grey",
            "past_due": "orange",
            "canceled": "red",
            "unpaid": "red",
        }

        color = color_map.get(status, "grey")

        # Compose trial label with date when available
        if status == "trialing":
            when = self.trial_end_date or self.end_date
            if when:
                if lang.startswith("fr"):
                    return (f"Essai {_format_date_fr(when)}", color)
                else:
                    return (f"Trial {_format_date_en(when)}", color)
            else:
                return ((label_fr.get(status) if lang.startswith("fr") else label_en.get(status, status.title())), color)

        # Non-trial statuses
        if lang.startswith("fr"):
            return (label_fr.get(status, status.title()), color)
        else:
            return (label_en.get(status, status.title()), color)


def create_stripe_subscription(doc):
    """Creates Stripe Customer, Product, Price, and Subscription from ERPNext data.
    After creating the subscription, also create a Stripe Checkout Session link.
    """

    if getattr(doc, "stripe_subscription_id", None):
        return

    # 1️⃣ Load Stripe settings
    stripe_settings = frappe.get_all(
        "Stripe Settings",
        fields=["name", "secret_key", "publishable_key"],
        limit=1,
    )
    if not stripe_settings:
        frappe.throw("No enabled Stripe Settings found.")
    stripe_settings = frappe.get_doc("Stripe Settings", stripe_settings[0].name)

    # Use Stripe Settings, fallback to env/test only if missing
    try:
        # Secret fields return '******' when accessed directly; always decrypt
        stripe.api_key = get_decrypted_password("Stripe Settings", stripe_settings.name, fieldname="secret_key")
    except Exception:
        # keep existing api_key if decryption fails
        pass

    # 2️⃣ Get or create Stripe Customer
    customer_id = doc.stripe_customer_id
    if not customer_id:
        try:
            user_doc = frappe.get_doc("Confirra Users", doc.users)
            user_email = getattr(user_doc, "email", None) or f"{doc.name}@confirra.local"
            user_name = getattr(user_doc, "username", None)

            customer = stripe.Customer.create(
                email=user_email,
                name=user_name or doc.name,
            )
            customer_id = customer.id

            doc.stripe_customer_id = customer_id
            doc.save(ignore_permissions=True)
            frappe.db.commit()
        except Exception as e:
            frappe.throw(f"Failed to create Stripe customer: {e}")

    # 3️⃣ Load Plan
    plan_doc = frappe.get_doc("Plan", doc.plan)
    plan_name = plan_doc.plan_name
    # Compute amount primarily from the calculated Subscription.price (server/client),
    # else fallback to Plan price_per_month/year based on the selected billing_interval.
    amount = float(getattr(doc, "price", None) or 0)
    if amount <= 0:
        interval_label = (doc.billing_interval or "Monthly")
        fallback = float(plan_doc.price_per_month or 0) if interval_label.lower() == "monthly" else float(plan_doc.price_per_year or 0)
        amount = fallback
        if amount <= 0:
            if getattr(plan_doc, "trial_enabled", 0) and int(getattr(plan_doc, "trial_days", 0) or 0) > 0:
                frappe.throw(
                    f"Plan '{plan_name}' has trial enabled but no recurring price set for {interval_label}. "
                    "Stripe requires a non-zero recurring price even with a trial. "
                    "Please set 'price_per_month' (or 'price_per_year' for Yearly)."
                )
            else:
                frappe.throw(
                    f"Plan '{plan_name}' has no valid price set for {interval_label}. "
                    "Please set 'price_per_month' (or 'price_per_year' for Yearly)."
                )

    currency = "usd"
    interval_map = {"monthly": "month", "yearly": "year"}
    interval = interval_map.get((doc.billing_interval or "Monthly").lower(), "month")

    # 4️⃣ Create/find Product & Price
    try:
        product = None
        products = stripe.Product.list(limit=100)
        for p in products.data:
            if p["name"] == plan_name:
                product = p
                break
        if not product:
            product = stripe.Product.create(name=plan_name)

        price = None
        prices = stripe.Price.list(product=product.id)
        for p in prices.data:
            if (
                int(p["unit_amount"]) == int(amount * 100)
                and p["recurring"]["interval"] == interval
            ):
                price = p
                break
        if not price:
            price = stripe.Price.create(
                unit_amount=int(amount * 100),
                currency=currency,
                recurring={"interval": interval},
                product=product.id,
                nickname=f"{plan_name} {interval.capitalize()}",
            )
    except Exception as e:
        frappe.throw(f"Failed to find or create product/price in Stripe: {e}")

    # 5️⃣ Create Subscription or Checkout for trial
    try:
        trial_days = 0
        try:
            if getattr(plan_doc, "trial_enabled", 0):
                trial_days = int(getattr(plan_doc, "trial_days", 0) or 0)
        except Exception:
            trial_days = 0

        if trial_days > 0:
            # Create a Checkout Session with trial so Stripe collects PM now and charges after trial
            checkout = stripe.checkout.Session.create(
                customer=customer_id,
                mode="subscription",
                line_items=[{"price": price.id, "quantity": 1}],
                subscription_data={"trial_period_days": trial_days},
                payment_method_collection="always",
                success_url=f"{frappe.utils.get_url()}/success?session_id={{CHECKOUT_SESSION_ID}}",
                cancel_url=f"{frappe.utils.get_url()}/cancel",
            )

            payment_url = checkout.url
            frappe.msgprint(f"  Trial started for plan: {plan_name} ({trial_days} days)")
            frappe.msgprint(f"  Complete setup: {payment_url}")
            doc.db_set("stripe_payment_link", payment_url)
            frappe.logger().info(f"Stripe trial checkout created, link: {payment_url}")
            return payment_url
        else:
            # No trial: create subscription immediately, pending payment
            sub = stripe.Subscription.create(
                customer=customer_id,
                items=[{"price": price.id}],
                payment_behavior="default_incomplete",
                expand=["latest_invoice.payment_intent"],
            )

            doc.stripe_subscription_id = sub.id
            doc.billing_cycle_anchor = get_datetime(sub["current_period_start"]) if sub.get("current_period_start") else None
            doc.db_set("stripe_status", sub.get("status"))
            doc.save(ignore_permissions=True)
            frappe.db.commit()

            checkout = stripe.checkout.Session.create(
                customer=customer_id,
                mode="subscription",
                line_items=[{"price": price.id, "quantity": 1}],
                success_url=f"{frappe.utils.get_url()}/success?session_id={{CHECKOUT_SESSION_ID}}",
                cancel_url=f"{frappe.utils.get_url()}/cancel",
            )

            payment_url = checkout.url
            frappe.msgprint(f"  Stripe Subscription Created: {sub.id}")
            frappe.msgprint(f"  Payment Link: {payment_url}")
            doc.db_set("stripe_payment_link", payment_url)
            frappe.logger().info(f"Stripe subscription created: {sub.id}, link: {payment_url}")
            return payment_url

    except Exception as e:
        frappe.throw(f"Failed to create Stripe subscription or payment link: {e}")


@frappe.whitelist()
def sync_stripe_subscription(subscription_name: str):
    """Retrieve current status from Stripe and update the Subscription doc.
    - Updates stripe_status, billing_cycle_anchor, end_date when canceled, and last_stripe_sync.
    - If stripe_subscription_id is missing but customer exists, attempts to find an active subscription for the customer.
    """

    doc = frappe.get_doc("Subscription", subscription_name)

    # Load Stripe settings
    stripe_settings = frappe.get_all(
        "Stripe Settings",
        fields=["name", "secret_key", "publishable_key"],
        limit=1,
    )
    if not stripe_settings:
        frappe.throw("No enabled Stripe Settings found.")
    stripe_settings = frappe.get_doc("Stripe Settings", stripe_settings[0].name)

    try:
        stripe.api_key = get_decrypted_password("Stripe Settings", stripe_settings.name, fieldname="secret_key")
    except Exception:
        pass

    try:
        sub_id = (doc.stripe_subscription_id or "").strip()
        if not sub_id and doc.stripe_customer_id:
            # Try to find latest subscription for this customer
            subs = stripe.Subscription.list(customer=doc.stripe_customer_id, status="all", limit=3)
            if subs and subs.data:
                # Prefer active/trialing, else take the first
                chosen = None
                for s in subs.data:
                    if getattr(s, "status", None) in ("active", "trialing"):
                        chosen = s
                        break
                chosen = chosen or subs.data[0]
                sub_id = chosen.id
                doc.db_set("stripe_subscription_id", sub_id)

        if not sub_id:
            frappe.throw("No Stripe Subscription ID associated and none found for customer.")

        sub = stripe.Subscription.retrieve(sub_id)
        status = getattr(sub, "status", None)
        current_period_start = getattr(sub, "current_period_start", None)
        current_period_end = getattr(sub, "current_period_end", None)
        trial_end = getattr(sub, "trial_end", None)
        cancel_at = getattr(sub, "cancel_at", None)
        canceled_at = getattr(sub, "canceled_at", None)
        cancel_at_period_end = getattr(sub, "cancel_at_period_end", None)

        doc.db_set("stripe_status", status)
        if current_period_start:
            dt = _to_dt(current_period_start)
            if dt:
                doc.db_set("billing_cycle_anchor", dt)
        # Set end_date if canceled
        end_dt = canceled_at or cancel_at or current_period_end
        if end_dt:
            dt = _to_dt(end_dt)
            if dt:
                try:
                    doc.db_set("end_date", dt)
                except Exception:
                    pass

        if trial_end:
            dt = _to_dt(trial_end)
            if dt:
                try:
                    doc.db_set("trial_end_date", dt)
                except Exception:
                    pass

        try:
            doc.db_set("cancel_scheduled", 1 if cancel_at_period_end else 0)
        except Exception:
            pass

        # Reflect disabled locally based on Stripe status
        try:
            if status == "canceled" or cancel_at_period_end:
                doc.db_set("disabled", 1)
            else:
                doc.db_set("disabled", 0)
        except Exception:
            pass

        doc.db_set("last_stripe_sync", frappe.utils.now_datetime())
        frappe.msgprint(f"Stripe status synced: {status}")
        return status
    except Exception as e:
        frappe.throw(f"Failed to sync with Stripe: {e}")
def _to_dt(value):
    """Convert Stripe timestamp (int) or date string to python datetime."""
    try:
        if isinstance(value, (int, float)):
            return datetime.fromtimestamp(int(value))
        return get_datetime(value)
    except Exception:
        try:
            # Last resort, let frappe try formatdate then parse back
            return get_datetime(frappe.utils.formatdate(value))
        except Exception:
            return None


def _get_item_price(item_code: str, price_list: str) -> float:
    """Return unit price for an Item from Item Price table for the given price list.

    This avoids relying on Sales Order pricing engine and works anywhere.
    """
    try:
        rec = frappe.get_all(
            "Item Price",
            filters={"item_code": item_code, "price_list": price_list},
            fields=["price_list_rate"],
            limit=1,
        )
        if rec:
            return float(rec[0].get("price_list_rate") or 0)
    except Exception:
        pass
    return 0.0


def _get_rate_with_pricing_rules(item_code: str, price_list: str, qty: float) -> float:
    """Return unit rate applying Pricing Rules (qty tiers) if available; fallback to Item Price.

    Correctly reads ERPNext Pricing Rule fields:
    - `for_price_list` (or `price_list` on older schemas), `apply_on`, `disable`,
      `rate_or_discount`, `price_or_product_discount`
    - Matches the item via child table `Pricing Rule Item Code` when `apply_on = 'Item Code'`
    - Chooses the rule where qty ∈ [min_qty, max_qty] with highest min_qty priority
    - If rule is Rate, use `rate`; if Discount %, apply to base Item Price; if Discount Amount, subtract
    """
    base_price = _get_item_price(item_code, price_list)
    try:
        # Determine which price list field exists on Pricing Rule
        def _has_field(doctype: str, fieldname: str) -> bool:
            try:
                meta = frappe.get_meta(doctype)
                return any(df.fieldname == fieldname for df in getattr(meta, "fields", []) )
            except Exception:
                return False

        # Fetch rules without filtering by price list to support blank values
        # We still filter by enabled (disable = 0) and selling = 1
        filters = {"selling": 1, "disable": 0}

        # Build fields list conditionally (some schemas don't have core price_list field)
        fields = [
            "name",
            "price_or_product_discount",
            "rate_or_discount",
            "rate",
            "discount_amount",
            "discount_percentage",
            "min_qty",
            "max_qty",
        ]
        if _has_field("Pricing Rule", "for_price_list"):
            fields.append("for_price_list")
        if _has_field("Pricing Rule", "price_list"):
            fields.append("price_list")

        # Fetch candidate rules (ordered by min_qty asc)
        rules = frappe.get_all(
            "Pricing Rule",
            filters=filters,
            fields=fields,
            order_by="min_qty asc",
        )

        # Filter to rules that explicitly include this item_code via child table
        matched = []
        for r in rules:
            # Accept rules only if price list matches or is blank
            v_for = (r.get("for_price_list") or r.get("price_list") or "").strip()
            if v_for and v_for != price_list:
                continue
            has_item = frappe.get_all(
                "Pricing Rule Item Code",
                filters={"parent": r["name"], "item_code": item_code},
                fields=["item_code"],
                limit=1,
            )
            if not has_item:
                continue
            # Treat blank/zero min_qty as 1; blank/zero max_qty as open-ended
            # In many setups, max_qty is saved as 0.0 to indicate "no upper bound"
            min_q_raw = r.get("min_qty")
            try:
                min_q_val = float(min_q_raw) if (min_q_raw not in (None, "")) else 0.0
            except Exception:
                min_q_val = 0.0
            min_q = 1.0 if min_q_val <= 0 else min_q_val

            max_q_raw = r.get("max_qty")
            try:
                max_q_val = float(max_q_raw) if (max_q_raw not in (None, "")) else 0.0
            except Exception:
                max_q_val = 0.0
            # If max_qty <= 0, treat as unlimited
            max_q = None if max_q_val <= 0 else max_q_val
            if qty >= min_q and (max_q is None or qty <= max_q):
                matched.append(r)

        if matched:
            # Prefer rule with highest min_qty
            chosen = sorted(matched, key=lambda x: float(x.get("min_qty") or 0), reverse=True)[0]
            rod = (chosen.get("rate_or_discount") or "").strip()
            ppd = (chosen.get("price_or_product_discount") or "").strip()

            if rod == "Rate":
                rate = float(chosen.get("rate") or 0)
                return rate if rate > 0 else base_price
            # Discount on Price (percentage or amount)
            if ppd == "Price":
                pct = float(chosen.get("discount_percentage") or 0)
                amt = float(chosen.get("discount_amount") or 0)
                discounted = base_price
                if pct > 0:
                    discounted = base_price * (1 - pct / 100.0)
                if amt > 0:
                    discounted = discounted - amt
                return max(round(discounted, 2), 0)
    except Exception:
        pass
    return base_price


@frappe.whitelist()
def compute_subscription_items(subscription_name: str, price_list: str = "Monthly"):
    """Compute the plan/add‑on item breakdown and pricing for a Subscription.

    Rules implemented:
    - Normal users (Starter/Pro/Business): plan line has qty=1; Extra Store qty = max(user.store_count - included_stores, 0)
    - Agency: one item "Confirra Agency (per store)" with qty = user.store_count

    Pricing:
    - Reads Item Price for the given price list (Monthly/Yearly). If pricing rules exist,
      they will be applied later by Sales Order; here we only use Item Price as a base.

    Returns a dict with `items` array: [{item_code, qty, unit_rate, amount}] and `summary`.
    """
    doc = frappe.get_doc("Subscription", subscription_name)

    # Read user and store counts
    store_count = 0
    user_type = ""
    try:
        if getattr(doc, "users", None):
            user_doc = frappe.get_doc("Confirra Users", doc.users)
            store_count = int(getattr(user_doc, "number_store", 0) or 0)
            user_type = (getattr(user_doc, "type", "") or "").strip().lower()
    except Exception:
        pass

    # Included stores from plan/user mapping (validate() already fills it, but recompute if missing)
    included_stores = int(getattr(doc, "stores_included", 0) or 0)
    if included_stores <= 0:
        try:
            included_stores = 1 if user_type != "agency_owner" else store_count
        except Exception:
            included_stores = 1

    items = []
    notes = []

    # Plan item code (assumes Item exists with same name as Plan.plan_name)
    plan_item_code = None
    try:
        plan_doc = frappe.get_doc("Plan", doc.plan)
        plan_item_code = (getattr(plan_doc, "item_code", None) or "").strip() or plan_doc.plan_name
    except Exception:
        plan_item_code = None

    # Single plan item logic for all users: choose tier by store_count, apply as unit price
    if plan_item_code:
        qty_rule_basis = max(store_count, 1)
        unit_rate = _get_rate_with_pricing_rules(plan_item_code, price_list, qty_rule_basis)
        amount = round(unit_rate, 2)
        items.append({
            "item_code": plan_item_code,
            "qty": 1,
            "unit_rate": unit_rate,
            "amount": amount,
        })

    total = round(sum(i["amount"] for i in items), 2)
    summary = {
        "price_list": price_list,
        "store_count": store_count,
        "included_stores": included_stores,
        "user_type": user_type,
        "total": total,
        "notes": notes,
    }

    return {"items": items, "summary": summary}


@frappe.whitelist()
def compute_subscription_price_preview(users: str, plan: str, price_list: str = "Monthly"):
    """Compute the subscription price preview without needing to save the document.

    Inputs are raw field values from the unsaved form:
    - users: Confirra Users link value
    - plan: Plan link value
    - price_list: "Monthly" or "Yearly"

    Logic mirrors compute_subscription_items but returns only the total (one plan line),
    applying tiered pricing rules based on the user's store count.
    """
    store_count = 0
    try:
        if users:
            user_doc = frappe.get_doc("Confirra Users", users)
            store_count = int(getattr(user_doc, "number_store", 0) or 0)
    except Exception:
        store_count = 0

    plan_item_code = None
    try:
        if plan:
            plan_doc = frappe.get_doc("Plan", plan)
            plan_item_code = (getattr(plan_doc, "item_code", None) or "").strip() or plan_doc.plan_name
    except Exception:
        plan_item_code = None

    total = 0.0
    if plan_item_code:
        qty_basis = max(store_count, 1)
        try:
            unit_rate = _get_rate_with_pricing_rules(plan_item_code, (price_list or "Monthly"), qty_basis)
            total = round(unit_rate, 2)
        except Exception:
            total = 0.0

    return {"total": total}

@frappe.whitelist()
def get_compatible_plans(subscription_name: str):
    """Return a list of compatible Plan names for the selected user in the Subscription.

    Compatibility rules (generic):
    - If user type is 'agency_owner', include plans whose name contains 'Agency' (case-insensitive)
    - Else, include plans that are not Agency, and where stores_included >= store_count when field exists
    Fallbacks gracefully when Plan fields are missing.
    """
    doc = frappe.get_doc("Subscription", subscription_name)
    store_count = 0
    user_type = ""
    try:
        if getattr(doc, "users", None):
            user_doc = frappe.get_doc("Confirra Users", doc.users)
            store_count = int(getattr(user_doc, "number_store", 0) or 0)
            user_type = (getattr(user_doc, "type", "") or "").strip().lower()
    except Exception:
        pass

    plans = frappe.get_all("Plan", fields=["name", "plan_name", "stores_included"], limit=500)
    out = []
    for p in plans:
        name = p.get("name")
        plan_name = (p.get("plan_name") or name or "").strip()
        incl = int(p.get("stores_included") or 0)
        is_agency = (plan_name.lower().find("agency") >= 0)
        if user_type == "agency_owner":
            if is_agency:
                out.append(name)
        else:
            if not is_agency and (incl == 0 or store_count <= incl):
                out.append(name)
    return out


@frappe.whitelist()
def sync_stripe_subscription(subscription_name: str):
    """Pull latest Subscription and (first) Subscription Schedule status from Stripe and persist.

    Updates fields:
    - stripe_status
    - billing_cycle_anchor, end_date, trial_end_date
    - cancel_scheduled (from cancel_at_period_end)
    - disabled (set to 1 if stripe_status == 'canceled')
    - stripe_schedule_status (if a schedule exists)
    - last_stripe_sync
    """
    doc = frappe.get_doc("Subscription", subscription_name)
    _set_stripe_api_key()
    sub_id = _ensure_subscription_id(doc)

    if sub_id:
        try:
            sub = stripe.Subscription.retrieve(sub_id)
        except Exception as e:
            frappe.throw(f"Failed to retrieve Stripe subscription: {e}")

        status = getattr(sub, "status", None)
        current_period_start = getattr(sub, "current_period_start", None)
        current_period_end = getattr(sub, "current_period_end", None)
        trial_end = getattr(sub, "trial_end", None)
        cancel_at_period_end = getattr(sub, "cancel_at_period_end", None)
        canceled_at = getattr(sub, "canceled_at", None)
        cancel_at = getattr(sub, "cancel_at", None)
        pause_collection = getattr(sub, "pause_collection", None)

        if status:
            doc.db_set("stripe_status", status)
        if current_period_start:
            dt = _to_dt(current_period_start)
            if dt:
                # Anchor and start date from Stripe
                doc.db_set("billing_cycle_anchor", dt)
                try:
                    doc.db_set("start_date", dt)
                except Exception:
                    pass
        if current_period_end:
            dt = _to_dt(current_period_end)
            if dt:
                doc.db_set("end_date", dt)
        # If canceled/scheduled, end_date might be cancel timestamps
        if (canceled_at or cancel_at) and not current_period_end:
            dt = _to_dt(canceled_at or cancel_at)
            if dt:
                try:
                    doc.db_set("end_date", dt)
                except Exception:
                    pass
        if trial_end:
            dt = _to_dt(trial_end)
            if dt:
                doc.db_set("trial_end_date", dt)
        try:
            doc.db_set("cancel_scheduled", 1 if cancel_at_period_end else 0)
        except Exception:
            pass
        # Mark schedule completed if paused and billing is Yearly
        try:
            if pause_collection and (getattr(doc, "billing_interval", "") == "Yearly"):
                doc.db_set("stripe_schedule_status", "completed")
        except Exception:
            pass
        # If Stripe subscription is canceled, reflect disabled locally
        try:
            if status == "canceled" or canceled_at:
                doc.db_set("disabled", 1)
        except Exception:
            pass

    # Try to read latest Subscription Schedule for the same customer
    schedule_status = None
    try:
        if getattr(doc, "stripe_customer_id", None):
            schedules = stripe.SubscriptionSchedule.list(customer=doc.stripe_customer_id, limit=1)
            if schedules and getattr(schedules, "data", None):
                sch = schedules.data[0]
                schedule_status = getattr(sch, "status", None)
    except Exception:
        pass

    if schedule_status:
        try:
            doc.db_set("stripe_schedule_status", schedule_status)
        except Exception:
            pass

    doc.db_set("last_stripe_sync", frappe.utils.now_datetime())
    return {
        "stripe_status": getattr(doc, "stripe_status", None),
        "stripe_schedule_status": getattr(doc, "stripe_schedule_status", None),
    }


@frappe.whitelist()
def stripe_resume(subscription_name: str):
    """Resume/enable subscription in Stripe and update ERP fields. Returns payment URL if a new subscription is created."""
    doc = frappe.get_doc("Subscription", subscription_name)
    res = enable_stripe_subscription(doc)
    return {"payment_url": res} if isinstance(res, str) else {}


@frappe.whitelist()
def stripe_disable(subscription_name: str, immediate: int | str = 0):
    """Disable/cancel subscription in Stripe. Set immediate=1 to cancel right now; else schedule at period end."""
    doc = frappe.get_doc("Subscription", subscription_name)
    imm = bool(int(immediate or 0))
    disable_stripe_subscription(doc, immediate=imm)
    return {"immediate": imm}


@frappe.whitelist(allow_guest=True)
def stripe_webhook():
    """
    Minimal Stripe webhook to reflect subscription status in ERPNext.

    Handles events:
    - customer.subscription.updated
    - customer.subscription.deleted

    Updates fields on Subscription:
    - stripe_status
    - cancel_scheduled (from cancel_at_period_end)
    - disabled (mirrors canceled or cancel_at_period_end)
    - current_period_end
    - last_stripe_sync
    """
    try:
        payload = frappe.request.data
        event = json.loads(payload or '{}')
    except Exception:
        frappe.log_error("Invalid Stripe webhook payload", "Stripe Webhook")
        frappe.response["http_status_code"] = 400
        return

    event_type = (event.get("type") or "").lower()
    data_obj = (event.get("data") or {}).get("object") or {}

    # Two families of events we care about:
    # 1) customer.subscription.* -> object is a Subscription
    # 2) subscription_schedule.* -> object is a SubscriptionSchedule and has .subscription

    if event_type.startswith("subscription_schedule."):
        sub_id = data_obj.get("subscription")
        schedule_status = data_obj.get("status")
        if not sub_id:
            frappe.response["http_status_code"] = 200
            return

        # Locate ERPNext Subscription by stripe_subscription_id
        match = frappe.get_all(
            "Subscription",
            filters={"stripe_subscription_id": sub_id},
            fields=["name"],
            limit=1,
        )
        if not match:
            frappe.response["http_status_code"] = 200
            return

        name = match[0]["name"]
        # Reuse existing sync to fetch latest status/flags from Stripe
        try:
            sync_stripe_subscription(name)
        except Exception:
            # Avoid failing webhook; just acknowledge
            pass
        try:
            if schedule_status:
                doc = frappe.get_doc("Subscription", name)
                doc.db_set("stripe_schedule_status", schedule_status)
        except Exception:
            pass
        frappe.logger().info(f"Stripe webhook {event_type} applied via schedule for Subscription {name}")
        frappe.response["http_status_code"] = 200
        return

    elif event_type.startswith("customer.subscription."):
        sub_id = data_obj.get("id")
        status = data_obj.get("status")
        cancel_at_period_end = bool(data_obj.get("cancel_at_period_end"))
        current_period_start = data_obj.get("current_period_start")
        current_period_end = data_obj.get("current_period_end")
        pause_collection = data_obj.get("pause_collection")

        if not sub_id:
            frappe.response["http_status_code"] = 200
            return

        # Find our Subscription doc by stripe_subscription_id
        match = frappe.get_all(
            "Subscription",
            filters={"stripe_subscription_id": sub_id},
            fields=["name"],
            limit=1,
        )
        if not match:
            # Not our subscription, acknowledge
            frappe.response["http_status_code"] = 200
            return

        name = match[0]["name"]
        doc = frappe.get_doc("Subscription", name)

        # Update status fields based on webhook
        if status:
            doc.db_set("stripe_status", status)

        try:
            doc.db_set("cancel_scheduled", 1 if cancel_at_period_end else 0)
        except Exception:
            pass

        # Reflect disabled locally based on Stripe status
        try:
            if status == "canceled" or cancel_at_period_end:
                doc.db_set("disabled", 1)
            else:
                doc.db_set("disabled", 0)
        except Exception:
            pass

        # Period start/end mapping
        try:
            if current_period_start:
                dt_val = _to_dt(current_period_start)
                doc.db_set("start_date", dt_val)
                doc.db_set("billing_cycle_anchor", dt_val)
        except Exception:
            pass
        try:
            if current_period_end:
                dt_val = _to_dt(current_period_end)
                doc.db_set("end_date", dt_val)
        except Exception:
            pass
        # Mark schedule completed if paused and Yearly billing
        try:
            if pause_collection and (getattr(doc, "billing_interval", "") == "Yearly"):
                doc.db_set("stripe_schedule_status", "completed")
        except Exception:
            pass

        doc.db_set("last_stripe_sync", frappe.utils.now_datetime())
        frappe.logger().info(f"Stripe webhook {event_type} applied to Subscription {name}")
        frappe.response["http_status_code"] = 200
        return

    # Other events: acknowledge
    frappe.response["http_status_code"] = 200
    return
