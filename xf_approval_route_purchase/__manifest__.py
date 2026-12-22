{
    "name": "Purchase Approval | Dynamic Approval Workflows for Purchases",
    "version": "19.0.1.1.2",
    "summary": """
    Dynamic and flexible approval module for purchase orders.
    Streamlining and optimizing your approval workflows.
    | dynamic purchase order approval
    | purchase approval | PO approval process
    | requisition approval | RFQ approval
    | purchase order workflow
    | purchase order approval workflow
    | customizable approval routes
    | efficient purchase order approvals
    | automated approval process
    | dynamic purchase approval stages
    | PO approval route customization
    | purchase order approval automation and optimization
    | dynamic PO approval workflow
    | purchase order routing enhancement
    | purchase order approval optimization,
    | automated purchase approvals
    | PO approval process | approve PO
    """,
    "category": "Purchases",
    "author": "XFanis",
    "support": "xfanis.dev@gmail.com",
    "website": "https://xfanis.dev/odoo.html",
    "license": "OPL-1",
    "price": 5,
    "currency": "EUR",
    "description": """
                   Dynamic Approval Route for Purchases
                   ====================================
This module helps to create multiple custom, flexible and dynamic approval route
                   for purchase orders based on approval workflow settings.
                       """,
    "data": [
        "security/ir.model.access.csv",
        "views/res_config_settings_views.xml",
        "views/purchase_approval_route.xml",
        'views/report_purchaseorder_signature.xml',
        'views/purchase_order_views.xml',
    ],
    "demo": [
        "data/demo/users.xml",
        "data/demo/approval_route.xml",
    ],
    "depends": [
        "xf_approval_route_base",
        "purchase",
        "employee_signature",
        "hr"
    ],
    "images": ["static/description/dynamic_approval_workflows_purchase.png"],
    "auto_install": True,
    "application": False,
}
