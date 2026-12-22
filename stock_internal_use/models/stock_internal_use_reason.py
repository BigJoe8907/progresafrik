from odoo import fields, models


class StockInternalUseReason(models.Model):
    _name = "stock.internal.use.reason"
    _description = "Reason for Internal Consumption"
    _order = "sequence, name"

    name = fields.Char(
        string="Reason",
        required=True,
        translate=True,
    )
    sequence = fields.Integer(
        string="Sequence",
        default=10,
        help="Order the reasons are offered in.",
    )
    active = fields.Boolean(
        string="Active",
        default=True,
        help="Archive a reason to stop offering it without losing the history "
             "of the transfers that used it.",
    )
