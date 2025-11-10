import frappe

def execute():
    """Ensure a `for_price_list` Link field exists on Pricing Rule.

    - Fieldtype: Link → Price List
    - Visible unconditionally (no depends_on)
    - Insert after: apply_on
    """
    try:
        existing_name = frappe.db.get_value(
            "Custom Field", {"dt": "Pricing Rule", "fieldname": "for_price_list"}, "name"
        )
        if existing_name:
            cf = frappe.get_doc("Custom Field", existing_name)
            cf.fieldtype = "Link"
            cf.options = "Price List"
            cf.depends_on = ""
            cf.insert_after = "apply_on"
            cf.read_only = 0
            cf.save(ignore_permissions=True)
        else:
            cf = frappe.new_doc("Custom Field")
            cf.dt = "Pricing Rule"
            cf.fieldname = "for_price_list"
            cf.label = "For Price List"
            cf.fieldtype = "Link"
            cf.options = "Price List"
            cf.insert_after = "apply_on"
            cf.depends_on = ""
            cf.read_only = 0
            cf.insert(ignore_permissions=True)
        frappe.db.commit()
    except Exception:
        frappe.clear_messages()
        frappe.db.rollback()
        raise