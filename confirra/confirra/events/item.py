import frappe
from frappe.utils import today

def _ensure_price_lists_exist():
    """Ensure Monthly and Yearly Price Lists exist."""
    for pl in ["Monthly", "Yearly"]:
        if not frappe.db.exists("Price List", pl):
            price_list = frappe.new_doc("Price List")
            price_list.price_list_name = pl
            price_list.currency = "USD"
            price_list.selling = 1
            price_list.enabled = 1
            price_list.save(ignore_permissions=True)


def _is_direct_child_of_saas_plans(item_group_name: str) -> bool:
    """Return True if the given Item Group's parent is 'SaaS Plans'."""
    if not item_group_name:
        return False
    parent = frappe.db.get_value("Item Group", item_group_name, "parent_item_group")
    return (parent or "").strip() == "SaaS Plans"


def _create_pricing_rule_if_missing(item_code: str, price_list: str, title_suffix: str):
    """Create a simple Rate Pricing Rule for the given item and price list if it doesn't exist.

    The rule will:
    - be enabled for selling
    - apply_on = Item Code
    - price_or_product_discount = Price
    - rate_or_discount = Rate
    - for_price_list = price_list
    - rate defaults to 0 (to be updated manually by user)
    - min_qty defaults to 1
    """
    rule_title = f"{item_code} {title_suffix}"
    if frappe.db.exists("Pricing Rule", {"title": rule_title}):
        return

    pr = frappe.new_doc("Pricing Rule")
    pr.title = rule_title
    pr.selling = 1
    pr.disable = 0
    pr.apply_on = "Item Code"
    pr.price_or_product_discount = "Price"
    pr.rate_or_discount = "Rate"
    pr.currency = frappe.defaults.get_global_default("currency") or "USD"
    # Determine which price list field exists on Pricing Rule
    try:
        meta = frappe.get_meta("Pricing Rule")
        has_for = any(df.fieldname == "for_price_list" for df in getattr(meta, "fields", []))
        has_price_list = any(df.fieldname == "price_list" for df in getattr(meta, "fields", []))
    except Exception:
        has_for = True
        has_price_list = False

    if has_for:
        pr.for_price_list = price_list
    elif has_price_list:
        pr.price_list = price_list
    pr.min_qty = 1
    pr.rate = 0
    pr.priority = 1
    pr.valid_from = today()
    pr.company = frappe.defaults.get_global_default("company")
    pr.append("items", {"item_code": item_code})
    pr.save(ignore_permissions=True)


def after_insert(doc, method=None):
    """When a new Item is created under the SaaS Plans hierarchy, auto-create Monthly and Yearly pricing rules.

    The user can then edit these rules to set Rate and min/max qty tiers.
    """
    try:
        if not _is_direct_child_of_saas_plans(doc.item_group):
            return

        _ensure_price_lists_exist()
        item_code = (doc.item_code or doc.name)

        # Create two baseline pricing rules
        _create_pricing_rule_if_missing(item_code, "Monthly", "Monthly")
        _create_pricing_rule_if_missing(item_code, "Yearly", "Yearly")

    except Exception:
        # Don't block item creation if pricing rule scaffolding fails
        frappe.logger().exception("Failed to scaffold pricing rules for SaaS Plan item")


@frappe.whitelist()
def scaffold_pricing_rules_for_item(item_code: str):
    """Manually scaffold Monthly and Yearly pricing rules for an existing Item under SaaS Plans.

    Safe to call multiple times; skips creating rules that already exist.
    """
    if not item_code:
        return {"ok": False, "message": "Missing item_code"}

    # Verify the item exists and belongs to SaaS Plans hierarchy
    item_group = frappe.db.get_value("Item", item_code, "item_group")
    if not _is_direct_child_of_saas_plans(item_group):
        return {"ok": False, "message": "Item is not under a child of 'SaaS Plans'"}

    _ensure_price_lists_exist()
    _create_pricing_rule_if_missing(item_code, "Monthly", "Monthly")
    _create_pricing_rule_if_missing(item_code, "Yearly", "Yearly")
    return {"ok": True, "message": "Pricing rules ensured", "item": item_code}