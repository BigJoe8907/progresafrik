# -*- coding: utf-8 -*-
from odoo import fields, models


class ResUsers(models.Model):
    _inherit = 'res.users'

    conversion_warehouse_id = fields.Many2one(
        'stock.warehouse', string="Entrepôt de conversion par défaut",
        help="Entrepôt pré-rempli sur les conversions de produits créées par "
             "cet utilisateur. Si vide, on prend l'entrepôt principal de la "
             "société.")
