from odoo import fields, models


class StockPickingType(models.Model):
    _inherit = "stock.picking.type"

    is_internal_use = fields.Boolean(
        string="Internal Consumption",
        help="Operation type the warehouse keeper uses to take goods out of the "
             "stock for internal consumption.",
    )
