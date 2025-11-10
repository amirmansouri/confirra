import frappe
from frappe.model.document import Document

class ConfirraAccount(Document):
    def validate(self):
        if not self.owner_user:
            frappe.throw("Account must be linked to an store_owner.")


def permission_query_conditions(user):
    """Restrict store_owner to their own account"""
    if not user or user == "Administrator":
        return ""
    roles = frappe.get_roles(user)
    if "System Manager" in roles:
        return ""
    return f"`tabAccount`.owner_user = '{user}'"


def has_permission(doc, user):
    """Allow read/write only for users linked to this account"""
    if not user or user == "Administrator":
        return True
    roles = frappe.get_roles(user)
    if "System Manager" in roles:
        return True
    return doc.owner_user == user