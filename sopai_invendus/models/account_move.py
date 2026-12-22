# -*- coding: utf-8 -*-
from odoo import fields, models


class AccountMove(models.Model):
    _inherit = 'account.move'

    sopai_atelier_id = fields.Many2one(
        'stock.warehouse', string="Atelier (invendus)", index=True, copy=False,
        help="Atelier concerné par cette écriture d'invendus (retour traité, "
             "consommation en production). Sert à restreindre la visibilité "
             "des écritures par atelier.")
