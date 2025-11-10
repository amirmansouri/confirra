import frappe
from frappe import _
from frappe.utils import cint, validate_email_address
from frappe.utils.password import update_password
import json


@frappe.whitelist(allow_guest=True)
def public_client_signup(
    username,
    store_agency_name,
    email,
    password,
    type="store_owner",
    number_store=None,
    stores=None,
    status="Active"
):
    """
    Public API to register a Confirra User (no auth required).
    - Creates Confirra Users
    - Creates ERPNext User
    - Sets password (immediately usable for login)
    """

    # --- 1️⃣ Basic validation ---
    if not email or not password:
        return {"error": True, "message": _("Email and password are required.")}
    if frappe.db.exists("Confirra Users", {"email": email}):
        return {"error": True, "message": _("A client with this email already exists.")}

    try:
        validate_email_address(email, throw=True)
    except Exception:
        return {"error": True, "message": _("Invalid email address format.")}

    type = (type or "store_owner").strip()
    number_store = cint(number_store or 0)

    parsed_stores = []
    if stores:
        try:
            parsed_stores = json.loads(stores) if isinstance(stores, str) else stores
        except Exception:
            return {"error": True, "message": _("Invalid stores JSON format.")}

    # --- 2️⃣ Create Confirra Users ---
    try:
        client = frappe.get_doc({
            "doctype": "Confirra Users",
            "type": type,
            "username": username,
            "store_agency_name": store_agency_name,
            "email": email,
            "password": password,
            "status": status
        })

        # Ensure number_store is saved on the document
        if type == "agency_owner":
            client.number_store = number_store

        if type == "agency_owner" and parsed_stores:
            for s in parsed_stores[:number_store or len(parsed_stores)]:
                client.append("stores", {
                    "store_name": s.get("store_name"),
                    "language": s.get("language", "en")
                })

        client.insert(ignore_permissions=True)

        # Also create Confirra Stores directly to avoid hook timing issues
        if type == "agency_owner" and parsed_stores:
            limit = number_store or len(parsed_stores)
            created = 0
            for s in parsed_stores:
                if limit and created >= limit:
                    break
                name = (s.get("store_name") or "").strip()
                if not name:
                    continue
                language = (s.get("language") or "en").strip() or "en"
                if frappe.db.exists("Confirra Stores", {"client": client.name, "name_store": name}):
                    continue
                store = frappe.get_doc({
                    "doctype": "Confirra Stores",
                    "client": client.name,
                    "name_store": name,
                    "language": language,
                })
                store.insert(ignore_permissions=True)
                created += 1

        # --- 3️⃣ Create linked ERPNext User ---
        user = create_user_for_confirra_client(client)

        # --- 4️⃣ Set password ---
        update_password(user.name, password)
        frappe.db.commit()

        # --- 5️⃣ Done ---
        created_store_count = frappe.db.count("Confirra Stores", {"client": client.name})
        return {
            "success": True,
            "message": "Client and user created successfully. Password updated successfully.",
            "client_id": client.name,
            "user_id": user.name,
            "created_store_count": created_store_count,
            "password_updated": True,
        }

    except Exception as e:
        frappe.db.rollback()
        frappe.log_error(str(e), "Public Client Signup Error")
        return {"success": False, "message": str(e)}


def create_user_for_confirra_client(doc):
    """Create or update the linked ERPNext User"""
    if not doc.email:
        frappe.throw(_("Email is required to create a user."))

    existing_user = frappe.db.get_value("User", {"email": doc.email}, "name")
    if existing_user:
        user = frappe.get_doc("User", existing_user)
        user.enabled = 1
        if frappe.db.exists("Role Profile", doc.type):
            user.role_profile_name = doc.type
        user.save(ignore_permissions=True)
        return user

    # Create new User
    user = frappe.new_doc("User")
    user.email = doc.email
    user.first_name = doc.username or doc.email
    user.full_name = doc.username or doc.email
    user.user_type = "System User"
    user.enabled = 1
    user.send_welcome_email = 0
    if frappe.db.exists("Role Profile", doc.type):
        user.role_profile_name = doc.type
    user.insert(ignore_permissions=True)
    return user
