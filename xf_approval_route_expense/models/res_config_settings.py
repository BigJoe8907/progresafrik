from odoo import fields, models


class Company(models.Model):
    _inherit = "res.company"

    use_approval_route_expense = fields.Selection(
        string="Use Approval Route for Expenses",
        selection=[("no", "No"), ("optional", "Optional"), ("required", "Required")],
        default="no",
    )


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    use_approval_route_expense = fields.Selection(
        string="Use Approval Route for Expenses",
        related="company_id.use_approval_route_expense",
        readonly=False,
    )
