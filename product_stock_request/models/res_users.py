# -*- coding: utf-8 -*-
from odoo import fields, models


class ResUsers(models.Model):
    _inherit = 'res.users'

    stock_destination_id = fields.Many2one(
        'res.partner', string="Destination de stock par défaut",
        domain="[('is_delivery_destination', '=', True)]",
        help="Destination pré-remplie (et verrouillée) sur les demandes de "
             "stock créées par cet utilisateur.")
