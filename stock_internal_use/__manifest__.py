{
    "name": "Internal Consumption",
    "version": "1.0",
    "category": "Inventory/Inventory",
    "summary": "Record what the warehouse keeper consumes internally and follow it",
    "description": """
Internal Consumption
============

Gives the warehouse keeper a dedicated operation type to take goods out of the
stock for internal consumption, and a report to follow what was consumed.

* An *Internal Consumption* operation type per warehouse, moving the goods to a virtual
  *Internal Consumption* location.
* The expense account set on that location makes Odoo re-qualify the goods as a
  charge when the move is valued: no accounting entry to encode by hand.
* Each transfer names the day of use, the warehouse keeper, the recipient, the
  warehouse used and the reason for the consumption.
* A *Return to Stock* button puts back what was finally not consumed and
  reverses the entry.
* An *Internal Consumption* report (list, pivot, graph) showing the quantities
  and the value consumed per product, per category and per period.

No new business object: the warehouse keeper works in the standard transfer
screen of Inventory.
""",
    "author": "Usage Interne",
    "license": "LGPL-3",
    "depends": [
        "stock",
        "stock_account",
    ],
    "data": [
        "security/ir.model.access.csv",
        "views/stock_picking_views.xml",
        "views/stock_internal_use_report_views.xml",
        "views/res_config_settings_views.xml",
    ],
    "post_init_hook": "post_init_hook",
    "installable": True,
    "application": False,
    "auto_install": False,
}
