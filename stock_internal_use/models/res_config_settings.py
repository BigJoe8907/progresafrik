from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    internal_use_account_id = fields.Many2one(
        related="company_id.internal_use_account_id",
        string="Internal Consumption Expense Account",
        readonly=False,
    )
    internal_use_warehouse_id = fields.Many2one(
        related="company_id.internal_use_warehouse_id",
        string="Default Warehouse",
        readonly=False,
    )
