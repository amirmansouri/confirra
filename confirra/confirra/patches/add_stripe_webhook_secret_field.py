import frappe


def execute():
    """Ensure Stripe Settings has a Password field 'webhook_secret'.
    Some distributions of Payments app may not include it by default.
    """
    try:
        if not frappe.db.exists("DocType", "Stripe Settings"):
            return

        meta = frappe.get_meta("Stripe Settings")
        if meta.get_field("webhook_secret"):
            return

        # Create custom field
        from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

        create_custom_fields(
            {
                "Stripe Settings": [
                    {
                        "fieldname": "webhook_secret",
                        "label": "Webhook Secret",
                        "fieldtype": "Password",
                        "insert_after": "secret_key",
                        "description": "Stripe signing secret used to verify webhook signatures.",
                    }
                ]
            }
        )
        frappe.clear_cache(doctype="Stripe Settings")
    except Exception as e:
        frappe.logger().warning(f"Failed to add Stripe webhook_secret field: {e}")