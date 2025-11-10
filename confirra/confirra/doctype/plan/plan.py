import frappe
from frappe.model.document import Document

# Reuse the pricing helpers from Subscription so Plan can auto-populate
# monthly/yearly prices directly from Pricing Rules and Item Price tables.
try:
    from confirra.confirra.doctype.subscription.subscription import (
        _get_rate_with_pricing_rules,
        _get_item_price,
    )
except Exception:
    # Fallback stubs in case of import issues; will default to 0 pricing
    def _get_rate_with_pricing_rules(item_code: str, price_list: str, qty: int) -> float:
        return 0.0

    def _get_item_price(item_code: str, price_list: str) -> float:
        return 0.0


class Plan(Document):
    def validate(self):
        """Auto-populate Price / Month and Price / Year from Pricing Rules and Item Price.

        Behavior:
        - If `item_code` is set on Plan (preferred), use it; else fallback to `plan_name`.
        - For Monthly/Yearly, attempt to read a unit rate from Pricing Rules (qty basis = 1).
          If no rule applies, fallback to Item Price for the corresponding price list.
        - Writes results into `price_per_month` and `price_per_year`.

        Note:
        - ERPNext core restricts "Rate" rules from being tied to a specific price list via the
          client script; if you need monthly/yearly differentiation, prefer Item Prices per price list
          or use discount-type rules attached to a base Item Price.
        """
        try:
            item_code = (getattr(self, "item_code", None) or "").strip() or (getattr(self, "plan_name", "") or "").strip()
            if not item_code:
                return

            # Compute monthly
            try:
                monthly = float(_get_rate_with_pricing_rules(item_code, "Monthly", 1))
            except Exception:
                monthly = 0.0
            if monthly <= 0:
                try:
                    monthly = float(_get_item_price(item_code, "Monthly"))
                except Exception:
                    monthly = 0.0

            # Compute yearly
            try:
                yearly = float(_get_rate_with_pricing_rules(item_code, "Yearly", 1))
            except Exception:
                yearly = 0.0
            if yearly <= 0:
                try:
                    yearly = float(_get_item_price(item_code, "Yearly"))
                except Exception:
                    yearly = 0.0

            # Set values (do not round excessively; let Currency field handle display)
            self.price_per_month = monthly
            self.price_per_year = yearly

            # Also populate tier table for transparency: pull all matching rules for Monthly/Yearly
            try:
                tiers = []
                for pl in ("Monthly", "Yearly"):
                    tiers.extend(_collect_tiers_for_item(item_code, pl))
                # clear table then add
                try:
                    self.set("price_tiers", [])
                except Exception:
                    pass
                for t in tiers:
                    # Build a friendly label for the range
                    min_q = float(t.get("min_qty") or 1)
                    max_q = float(t.get("max_qty") or 0)
                    if max_q and max_q > 0:
                        label = f"Qty {int(min_q)}–{int(max_q)}"
                    else:
                        label = f"Qty ≥ {int(min_q)}"
                    row = t.copy()
                    row["range_label"] = label
                    self.append("price_tiers", row)
            except Exception:
                pass

        except Exception:
            # Soft-fail to avoid blocking save; prices can be set manually if needed
            pass


@frappe.whitelist()
def refresh_plan_prices(plan_name: str):
    """Utility to recompute and persist Price / Month and Price / Year for a Plan.

    Returns the updated values for convenience.
    """
    doc = frappe.get_doc("Plan", plan_name)
    # Trigger validate logic without changing other fields
    try:
        doc.flags.ignore_validate_update_after_submit = True
    except Exception:
        pass
    doc.validate()
    doc.save(ignore_permissions=True)
    frappe.db.commit()
    return {
        "plan": plan_name,
        "item_code": (getattr(doc, "item_code", None) or getattr(doc, "plan_name", "")),
        "price_per_month": float(getattr(doc, "price_per_month", 0) or 0),
        "price_per_year": float(getattr(doc, "price_per_year", 0) or 0),
    }


def _collect_tiers_for_item(item_code: str, price_list: str):
    """Return a list of child rows (dicts) representing pricing tiers for the item and price list.

    This inspects Pricing Rules and converts their qty ranges into Plan Price Tier rows.
    """
    out = []
    try:
        # helper to check fields exist
        def _has_field(doctype: str, fieldname: str) -> bool:
            try:
                meta = frappe.get_meta(doctype)
                return any(df.fieldname == fieldname for df in getattr(meta, "fields", []))
            except Exception:
                return False

        filters = {"selling": 1, "disable": 0}
        fields = [
            "name",
            "rate_or_discount",
            "price_or_product_discount",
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

        rules = frappe.get_all("Pricing Rule", filters=filters, fields=fields, order_by="min_qty asc")
        for r in rules:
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
            # normalize qty bounds
            def nfloat(v, default=0.0):
                try:
                    return float(v)
                except Exception:
                    return default
            min_q = nfloat(r.get("min_qty"), 0.0)
            min_q = 1.0 if min_q <= 0 else min_q
            max_q = nfloat(r.get("max_qty"), 0.0)
            max_q = 0.0 if max_q is None else max_q
            # Prepare row depending on rule type
            rod = (r.get("rate_or_discount") or "").strip()
            ppd = (r.get("price_or_product_discount") or "").strip()
            row = {
                "price_list": price_list,
                "min_qty": min_q,
                "max_qty": max_q,  # 0 displays as unlimited per child doctypes description
                "rate": 0.0,
                "discount_percentage": 0.0,
                "discount_amount": 0.0,
            }
            if rod == "Rate":
                row["rate"] = float(r.get("rate") or 0)
            else:
                # Only include discount rules that apply on Price
                if ppd == "Price":
                    row["discount_percentage"] = float(r.get("discount_percentage") or 0)
                    row["discount_amount"] = float(r.get("discount_amount") or 0)
                else:
                    # Skip product discount rules from tier display
                    continue
            out.append(row)
    except Exception:
        pass
    return out
