import frappe
from frappe import _


def after_install_or_migrate():
    default_roles = ["agency_owner", "store_owner"]
    
    #   1. Create missing Roles
    for role_name in default_roles:
        if not frappe.db.exists("Role", role_name):
            role = frappe.new_doc("Role")
            role.role_name = role_name
            role.desk_access = 1
            role.save(ignore_permissions=True)
            frappe.logger().info(f"  Created Role: {role_name}")

    #   2. Create Role Profiles (each one contains its role)
    for profile_name in default_roles:
        if not frappe.db.exists("Role Profile", profile_name):
            profile = frappe.new_doc("Role Profile")
            profile.role_profile = profile_name
            # Add the matching role
            profile.append("roles", {"role": profile_name})
            profile.save(ignore_permissions=True)
            frappe.logger().info(f"  Created Role Profile: {profile_name}")
        else:
            # update if exists
            profile = frappe.get_doc("Role Profile", profile_name)
            existing_roles = [r.role for r in profile.roles]
            if profile_name not in existing_roles:
                profile.append("roles", {"role": profile_name})
                profile.save(ignore_permissions=True)
                frappe.logger().info(f"🔁 Updated Role Profile: {profile_name}")
                
    
def add_item_groups_if_not_exists():
    item_group_parent = "SaaS Plans"
    item_group_child = ["Normal Plans", "Agency Plans", "Add-ons"]

    #    Create Item Group parent 
    if not frappe.db.exists("Item Group", item_group_parent):
        item_group = frappe.new_doc("Item Group")
        item_group.item_group_name = item_group_parent
        item_group.item_group = item_group_parent
        item_group.save(ignore_permissions=True)
        item_group.is_group = 1
        frappe.logger().info(f"  Created Item Group: {item_group_parent}")

    #    Create Item Group children
    for child in item_group_child:
        if not frappe.db.exists("Item Group", child):
            item_group = frappe.new_doc("Item Group")
            item_group.item_group = child
            item_group.item_group_name = child
            item_group.parent_item_group = item_group_parent
            item_group.save(ignore_permissions=True)
            frappe.logger().info(f"  Created Item Group: {child}")


def ensure_price_lists_exist():
    """Ensure Monthly and Yearly price lists exist before creating Item Prices."""
    for pl in ["Monthly", "Yearly"]:
        if not frappe.db.exists("Price List", pl):
            price_list = frappe.new_doc("Price List")
            price_list.price_list_name = pl
            price_list.currency = "USD"
            price_list.selling = 1
            price_list.enabled = 1
            price_list.save(ignore_permissions=True)
            frappe.logger().info(f"🧾 Created Price List: {pl}")

def add_item_subscriptions_if_not_exists():
    """Create Subscription Items, Plans, and Pricing Rules automatically."""
    # Ensure Item Groups exist before creating Items
    add_item_groups_if_not_exists()
    subscriptions = [
        {"item_code": "Confirra Starter", "item_group": "Normal Plans"},
        {"item_code": "Confirra Pro", "item_group": "Agency Plans"},
        {"item_code": "Confirra Business", "item_group": "Add-ons"},
        {"item_code": "Confirra Agency", "item_group": "Agency Plans"},
        {"item_code": "Confirra Extra Store", "item_group": "Add-ons"},
    ]

    # ✅ Ensure price lists exist before we start
    ensure_price_lists_exist()

    for sub in subscriptions:
        item_code = str(sub.get("item_code")).strip()

        # If not exists, create new Item
        if not frappe.db.exists("Item", item_code):
            item = frappe.new_doc("Item")
            item.item_code = item_code
            item.item_name = item_code
            item.item_group = sub.get("item_group")
            item.is_sales_item = 1
            item.is_purchase_item = 0
            item.include_item_in_manufacturing = 0
            item.stock_uom = "Nos"
            item.save(ignore_permissions=True)
            frappe.logger().info(f"🟢 Created Item: {item_code}")
        else:
            item = frappe.get_doc("Item", item_code)
            frappe.logger().info(f"Item already exists: {item_code}")

        # ✅ Immediately create Plan for this item
        create_plan_for_item(item)

        # ✅ Immediately create Item Prices & Pricing Rules for this item
        create_pricing_rules_for_confirra_item(item_code)



def create_plan_for_item(item_doc):
    """Create a Plan for a given Item if it doesn't exist."""
    plan_name = item_doc.item_name

    if not frappe.db.exists("Plan", {"plan_name": plan_name}):
        # Get monthly rate from pricing configuration or Item Price
        monthly_rate = get_monthly_rate_for_item(item_doc.item_code)
        
        plan = frappe.new_doc("Plan")
        plan.plan_name = plan_name
        plan.item_code = item_doc.item_code
        plan.description = f"Auto-created plan for item {plan_name}"
        plan.price_per_month = monthly_rate
        plan.save(ignore_permissions=True)
        frappe.logger().info(f"🟢 Created Plan for Item: {plan_name} with monthly rate: {monthly_rate}")
    else:
        frappe.logger().info(f"Plan already exists for Item: {plan_name}")


def get_monthly_rate_for_item(item_code):
    """Get the monthly rate for an item from pricing configuration or Item Price."""
    # First try to get from our pricing configuration
    pricing_config = {
        "Confirra Starter": {"monthly": 290, "yearly": 2900},
        "Confirra Pro": {"monthly": 590, "yearly": 5900},
        "Confirra Business": {"monthly": 990, "yearly": 9900},
        "Confirra Agency": {"monthly": 199, "yearly": 1990},
        "Confirra Extra Store": {"monthly": 99, "yearly": 990},
    }
    
    cfg = pricing_config.get(item_code)
    if cfg:
        return cfg["monthly"]
    
    # If not in config, try to get from Item Price for Monthly price list
    item_price = frappe.db.get_value("Item Price", 
        {"item_code": item_code, "price_list": "Monthly"}, 
        "price_list_rate")
    
    if item_price:
        return item_price
    
    # Default to 0 if no pricing found
    return 0



 
import frappe
from frappe.utils import today

def create_pricing_rules_for_confirra_item(item_code):
    """Create or update Pricing Rule and Item Prices for a Confirra item."""

    pricing_config = {
        "Confirra Starter": {"monthly": 290, "yearly": 2900},
        "Confirra Pro": {"monthly": 590, "yearly": 5900},
        "Confirra Business": {"monthly": 990, "yearly": 9900},
        "Confirra Agency": {"monthly": 199, "yearly": 1990},
        "Confirra Extra Store": {"monthly": 99, "yearly": 990},
    }

    cfg = pricing_config.get(item_code)
    if not cfg:
        frappe.logger().info(f"No pricing defined for {item_code}")
        return

    # ✅ Ensure Monthly/Yearly price lists exist
    for pl in ["Monthly", "Yearly"]:
        if not frappe.db.exists("Price List", pl):
            pl_doc = frappe.new_doc("Price List")
            pl_doc.price_list_name = pl
            pl_doc.currency = "USD"
            pl_doc.selling = 1
            pl_doc.enabled = 1
            pl_doc.save(ignore_permissions=True)
            frappe.logger().info(f"🧾 Created Price List: {pl}")

    # ✅ Create item prices
    for pl, rate in [("Monthly", cfg["monthly"]), ("Yearly", cfg["yearly"])]:
        if not frappe.db.exists("Item Price", {"item_code": item_code, "price_list": pl}):
            ip = frappe.new_doc("Item Price")
            ip.item_code = item_code
            ip.price_list = pl
            ip.selling = 1
            ip.currency = "USD"
            ip.price_list_rate = rate
            ip.save(ignore_permissions=True)
            frappe.logger().info(f"💰 Created Item Price: {item_code} → {pl} {rate}")
        else:
            frappe.logger().info(f"Item Price exists: {item_code} → {pl}")

    # ✅ Create Pricing Rule
    rule_name = f"{item_code} Pricing Rule"
    if not frappe.db.exists("Pricing Rule", {"title": rule_name}):
        pr = frappe.new_doc("Pricing Rule")
        pr.title = rule_name
        pr.selling = 1
        pr.disable = 0
        pr.apply_on = "Item Code"
        pr.price_or_product_discount = "Price"
        pr.rate_or_discount = "Rate"
        pr.currency = "USD"
        pr.for_price_list = "Monthly"
        pr.rate = cfg["monthly"]
        pr.priority = 1
        pr.valid_from = today()  # ✅ prevents “No Label” error
        pr.company = frappe.defaults.get_global_default("company")

        # Append correctly under `items`
        pr.append("items", {"item_code": item_code})

        pr.save(ignore_permissions=True)
        frappe.logger().info(f"📈 Created Pricing Rule: {rule_name}")
    else:
        frappe.logger().info(f"Pricing Rule already exists: {rule_name}")

    # ✅ Add quantity-based tiers for Agency plan if not already present
    if item_code == "Confirra Agency":
        agency_tiers = {
            "Monthly": [
                {"min": 5, "max": 9, "rate": 180},
                {"min": 10, "max": 24, "rate": 160},
                {"min": 25, "max": None, "rate": 140},
            ],
            "Yearly": [
                {"min": 5, "max": 9, "rate": 1800},
                {"min": 10, "max": 24, "rate": 1600},
                {"min": 25, "max": None, "rate": 1400},
            ],
        }
        for pl, tiers in agency_tiers.items():
            for tier in tiers:
                min_qty = tier["min"]
                max_qty = tier["max"]
                rate = tier["rate"]
                tier_rule_name = f"Agency {pl} Tier {min_qty}-{max_qty or '+'}"
                if not frappe.db.exists("Pricing Rule", {"title": tier_rule_name}):
                    pr = frappe.new_doc("Pricing Rule")
                    pr.title = tier_rule_name
                    pr.selling = 1
                    pr.apply_on = "Item Code"
                    pr.append("items", {"item_code": item_code})
                    pr.price_or_product_discount = "Price"
                    pr.rate_or_discount = "Rate"
                    pr.currency = "USD"
                    pr.for_price_list = pl
                    pr.min_qty = min_qty
                    pr.max_qty = max_qty
                    pr.rate = rate
                    pr.priority = 2  # Higher priority for tiers
                    pr.valid_from = today()
                    pr.company = frappe.defaults.get_global_default("company")
                    pr.save(ignore_permissions=True)
                    frappe.logger().info(f"📈 Created Tiered Pricing Rule: {tier_rule_name}")
