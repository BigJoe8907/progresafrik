from odoo import fields, models


class PosPayment(models.Model):
    _inherit = "pos.payment"

    payment_reference = fields.Char(string="Payment Reference", readonly=True)
    other_details = fields.Char(string="Other details", readonly=True)


class PosConfig(models.Model):
    _inherit = "pos.config"

    payment_reference_restrict = fields.Boolean("Allow Payment Reference")
    pay_ref_payment_method_ids = fields.Many2many(
        "pos.payment.method",
        readonly=False,
        relation="pos_config_pay_ref_payment_method_rel",
    )
