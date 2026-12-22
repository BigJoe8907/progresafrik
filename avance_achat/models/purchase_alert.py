# -*- coding: utf-8 -*-
from odoo import fields, models


class PurchaseAlert(models.Model):
    _inherit = 'purchase.alert'

    alert_type = fields.Selection(
        selection_add=[
            ('avance_price_abnormal',
             "Prix unitaire anormal sur demande directe"),
        ],
        ondelete={'avance_price_abnormal': 'set default'})
    avance_id = fields.Many2one('avance.achat', string="Demande d'achat direct",
                                ondelete='set null')
