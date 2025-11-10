import frappe
from frappe.model.document import Document

class ConversationMessage(Document):
    def validate(self):
        if not self.client:
            frappe.throw("Conversation Message must be linked to a Confirra Client.")
        if not self.direction:
            self.direction = "Inbound"
