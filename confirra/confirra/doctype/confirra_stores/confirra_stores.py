import frappe
from frappe.model.document import Document
from frappe.utils import now_datetime
from frappe import _

class ConfirraStores(Document):
    def validate(self):
        if not self.client:
            frappe.throw(_("A store must be linked to a Confirra Client."))

        if not self.slug and self.name_store:
            base_slug = frappe.scrub(self.name_store)
            counter = 1
            unique_slug = base_slug

            # Ensure slug uniqueness within Confirra Stores
            while frappe.db.exists(self.doctype, {"slug": unique_slug}):
                unique_slug = f"{base_slug}-{counter}"
                counter += 1

            self.slug = unique_slug

        if not self.created_at:
            self.created_at = now_datetime()
