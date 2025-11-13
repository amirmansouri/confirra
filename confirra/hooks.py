app_name = "confirra"
app_title = "Confirra"
app_publisher = "amir mansouri"
app_description = "Core CRM for Confirra"
app_email = "amirmansouri.dev@gmail.com"
app_license = "mit"

# Apps
# ------------------
after_install = ["confirra.confirra.install.after_install_or_migrate", "confirra.confirra.install.add_item_groups_if_not_exists", "confirra.confirra.install.add_item_subscriptions_if_not_exists"]
after_migrate = ["confirra.confirra.install.after_install_or_migrate", "confirra.confirra.install.add_item_groups_if_not_exists", "confirra.confirra.install.add_item_subscriptions_if_not_exists"]


doc_events = {
    "Confirra Users": {
        "after_insert": "confirra.confirra.doctype.confirra_users.confirra_users.create_or_update_user_for_client",
        "on_update": "confirra.confirra.doctype.confirra_users.confirra_users.create_or_update_user_for_client",
    }
}

# Automatically scaffold pricing rules when new Items under 'SaaS Plans' are created
doc_events["Item"] = {
    "after_insert": "confirra.confirra.events.item.after_insert",
    "on_update": "confirra.confirra.events.item.after_insert",  # reuse same logic when item_group changes
}

patches = [
    "confirra.confirra.patches.add_pricing_rules_qty_tiers",
    "confirra.confirra.patches.add_pricing_rule_price_list",
]

# required_apps = []

# Each item in the list will be shown as an app in the apps page
# add_to_apps_screen = [
# 	{
# 		"name": "confirra",
# 		"logo": "/assets/confirra/logo.png",
# 		"title": "Confirra",
# 		"route": "/confirra",
# 		"has_permission": "confirra.api.permission.has_app_permission"
# 	}
# ]

# Includes in <head>
# ------------------

# include js, css files in header of desk.html
# app_include_css = "/assets/confirra/css/confirra.css"
# Ensure our Pricing Rule client script is always loaded on Desk
# This avoids conflicts where ERPNext's own doctype_js mapping overrides ours.
app_include_js = [
    "/assets/confirra/js/pricing_rule.js",
]

# include js, css files in header of web template
# web_include_css = "/assets/confirra/css/confirra.css"
# web_include_js = "/assets/confirra/js/confirra.js"

# include custom scss in every website theme (without file extension ".scss")
# website_theme_scss = "confirra/public/scss/website"

# include js, css files in header of web form
# webform_include_js = {"doctype": "public/js/doctype.js"}
# webform_include_css = {"doctype": "public/css/doctype.css"}

# include js in page
# page_js = {"page" : "public/js/file.js"}

# include js in doctype views
# Map client scripts for specific doctypes
doctype_js = {
    "Pricing Rule": "public/js/pricing_rule.js",
    # Ensure VIP client script loads even if auto-discovery misses it
    "Confirra VIP": "confirra/doctype/confirra_vip/confirra_vip.js",
}
# doctype_list_js = {"doctype" : "public/js/doctype_list.js"}
# doctype_tree_js = {"doctype" : "public/js/doctype_tree.js"}
# doctype_calendar_js = {"doctype" : "public/js/doctype_calendar.js"}

# Svg Icons
# ------------------
# include app icons in desk
# app_include_icons = "confirra/public/icons.svg"

# Home Pages
# ----------

# application home page (will override Website Settings)
# home_page = "login"

# website user home page (by Role)
# role_home_page = {
# 	"Role": "home_page"
# }

# Generators
# ----------

# automatically create page for each record of this doctype
# website_generators = ["Web Page"]

# Jinja
# ----------

# add methods and filters to jinja environment
# jinja = {
# 	"methods": "confirra.utils.jinja_methods",
# 	"filters": "confirra.utils.jinja_filters"
# }

# Installation
# ------------

# before_install = "confirra.install.before_install"
# after_install = "confirra.install.after_install"

# Uninstallation
# ------------

# before_uninstall = "confirra.uninstall.before_uninstall"
# after_uninstall = "confirra.uninstall.after_uninstall"

# Integration Setup
# ------------------
# To set up dependencies/integrations with other apps
# Name of the app being installed is passed as an argument

# before_app_install = "confirra.utils.before_app_install"
# after_app_install = "confirra.utils.after_app_install"

# Integration Cleanup
# -------------------
# To clean up dependencies/integrations with other apps
# Name of the app being uninstalled is passed as an argument

# before_app_uninstall = "confirra.utils.before_app_uninstall"
# after_app_uninstall = "confirra.utils.after_app_uninstall"

# Desk Notifications
# ------------------
# See frappe.core.notifications.get_notification_config

# notification_config = "confirra.notifications.get_notification_config"

# Permissions
# -----------
# Permissions evaluated in scripted ways

# permission_query_conditions = {
# 	"Event": "frappe.desk.doctype.event.event.get_permission_query_conditions",
# }
#
# has_permission = {
# 	"Event": "frappe.desk.doctype.event.event.has_permission",
# }

# DocType Class
# ---------------
# Override standard doctype classes

# override_doctype_class = {
# 	"ToDo": "custom_app.overrides.CustomToDo"
# }

# Make sure our Python controller methods (e.g., after_insert) run for Confirra VIP
override_doctype_class = {
    "Confirra VIP": "confirra.confirra.doctype.confirra_vip.confirra_vip.ConfirraVIP",
}

# As a fallback, also wire after_insert via doc_events to guarantee Stripe link generation
doc_events["Confirra VIP"] = {
    "after_insert": "confirra.confirra.doctype.confirra_vip.confirra_vip.vip_after_insert",
}

# Document Events
# ---------------
# Hook on document methods and events

# doc_events = {
# 	"*": {
# 		"on_update": "method",
# 		"on_cancel": "method",
# 		"on_trash": "method"
# 	}
# }

# Scheduled Tasks
# ---------------

# scheduler_events = {
# 	"all": [
# 		"confirra.tasks.all"
# 	],
# 	"daily": [
# 		"confirra.tasks.daily"
# 	],
# 	"hourly": [
# 		"confirra.tasks.hourly"
# 	],
# 	"weekly": [
# 		"confirra.tasks.weekly"
# 	],
# 	"monthly": [
# 		"confirra.tasks.monthly"
# 	],
# }

# Testing
# -------

# before_tests = "confirra.install.before_tests"

# Overriding Methods
# ------------------------------
#
# override_whitelisted_methods = {
# 	"frappe.desk.doctype.event.event.get_events": "confirra.event.get_events"
# }
#
# each overriding function accepts a `data` argument;
# generated from the base implementation of the doctype dashboard,
# along with any modifications made in other Frappe apps
# override_doctype_dashboards = {
# 	"Task": "confirra.task.get_dashboard_data"
# }

# exempt linked doctypes from being automatically cancelled
#
# auto_cancel_exempted_doctypes = ["Auto Repeat"]

# Ignore links to specified DocTypes when deleting documents
# -----------------------------------------------------------

# ignore_links_on_delete = ["Communication", "ToDo"]

# Request Events
# ----------------
# before_request = ["confirra.utils.before_request"]
# after_request = ["confirra.utils.after_request"]

# Job Events
# ----------
# before_job = ["confirra.utils.before_job"]
# after_job = ["confirra.utils.after_job"]

# User Data Protection
# --------------------

# user_data_fields = [
# 	{
# 		"doctype": "{doctype_1}",
# 		"filter_by": "{filter_by}",
# 		"redact_fields": ["{field_1}", "{field_2}"],
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_2}",
# 		"filter_by": "{filter_by}",
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_3}",
# 		"strict": False,
# 	},
# 	{
# 		"doctype": "{doctype_4}"
# 	}
# ]

# Authentication and authorization
# --------------------------------

# auth_hooks = [
# 	"confirra.auth.validate"
# ]

# Automatically update python controller files with type annotations for this app.
# export_python_type_annotations = True

# default_log_clearing_doctypes = {
# 	"Logging DocType Name": 30  # days to retain logs
# }

