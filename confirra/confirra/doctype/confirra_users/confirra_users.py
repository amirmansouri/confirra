import frappe
from frappe.model.document import Document
from frappe.utils import cint, validate_email_address
from frappe.utils.password import update_password
from frappe import _


def create_or_update_user_for_client(doc, method=None):
    if not doc.email:
        frappe.throw(_("L'adresse email est obligatoire."))

    frappe.logger().info(f"👤 Synchronisation de l'utilisateur pour {doc.email}")

    user = frappe.get_doc("User", {"email": doc.email}) if frappe.db.exists("User", {"email": doc.email}) else frappe.new_doc("User")

    user.email = doc.email
    user.first_name = doc.username or doc.email
    user.full_name = doc.username or doc.email
    user.user_type = "System User"
    user.enabled = 1
    user.send_welcome_email = 0
    user.phone = getattr(doc, "telephone", None)

    if frappe.db.exists("Role Profile", doc.type):
        user.role_profile_name = doc.type
    else:
        frappe.throw(_("Profil de rôle introuvable : {0}").format(doc.type))

    # Do not set password here; will be updated after all creations succeed
    user.flags.ignore_permissions = True
    user.save(ignore_permissions=True)

    # Optional: link back if a field exists
    if frappe.db.has_column("Confirra Users", "user_id"):
        frappe.db.set_value("Confirra Users", doc.name, "user_id", user.name)

    # Remove noisy server messages; use logs instead
    frappe.logger().info(_("Utilisateur synchronisé avec succès : {0}").format(user.name))

    create_default_stores_for_client(doc)


def validate(self):
    # Ensure email integrity at DocType level
    try:
        validate_email_address(self.email, throw=True)
    except Exception:
        frappe.throw(_("Format d'email invalide."))


def after_insert(doc, method=None):
    # defer store creation based on flag
    if getattr(doc, "defer_store_creation", False):
        return
    create_default_stores_for_client(doc)


def create_default_stores_for_client(doc):
    created = 0
    # For store_owner, auto-create default store
    if doc.type == "store_owner":
        store_name = (getattr(doc, "store_agency_name", "") or "").strip()
        if store_name and not frappe.db.exists("Confirra Stores", {"client": doc.name, "name_store": store_name}):
            store = frappe.get_doc({
                "doctype": "Confirra Stores",
                "client": doc.name,
                "name_store": store_name,
                "language": "en",
            })
            store.insert(ignore_permissions=True)
            created += 1

    # For agency_owner, create multiple stores from child table up to number_store
    if doc.type == "agency_owner":
        limit = cint(getattr(doc, "number_store", 0) or 0)
        rows = (doc.get("stores") or [])
        count = 0
        for s in rows:
            if limit and count >= limit:
                break
            name = (getattr(s, "store_name", None) or s.get("store_name") if isinstance(s, dict) else None) or ""
            name = name.strip()
            if not name:
                continue
            language = (getattr(s, "language", None) or s.get("language") if isinstance(s, dict) else None) or "en"
            language = language.strip() or "en"
            # Avoid duplicates for this client + store name
            if frappe.db.exists("Confirra Stores", {"client": doc.name, "name_store": name}):
                continue
            store = frappe.get_doc({
                "doctype": "Confirra Stores",
                "client": doc.name,
                "name_store": name,
                "language": language,
            })
            store.insert(ignore_permissions=True)
            created += 1
            count += 1

    # Avoid msgprint to keep API responses clean
    return created


class ConfirraUsers(Document):
    def validate(self):
        # Email must be valid
        if getattr(self, "email", None):
            validate_email_address(self.email, throw=True)

        limit = cint(self.number_store or 0)
        stores = self.get("stores") or []
        if limit and len(stores) > limit:
            frappe.throw(_("Stores rows exceed limit {0}. Please remove extra rows.").format(limit))

        if not self.is_new():
            old = frappe.db.get_value(self.doctype, self.name, "number_store")
            if old is not None and cint(old) != limit:
                is_agency_admin = (getattr(self, "type", None) == "agency_owner") or frappe.has_role("agency_owner")
                if not is_agency_admin:
                    frappe.throw(_("Only agency_owner can change Number of Stores."))

    def after_insert(self):
        # Defer store creation when signup API requests it
        if getattr(self, "defer_store_creation", False):
            return
        # Keep after_insert lightweight; creation now handled in hook above
        create_default_stores_for_client(self)
