# -*- coding: utf-8 -*-
from odoo import fields, models


class ResUsers(models.Model):
    _inherit = 'res.users'

    atelier_warehouse_ids = fields.Many2many(
        'stock.warehouse', 'res_users_atelier_wh_rel', 'user_id', 'warehouse_id',
        string="Ateliers de l'utilisateur",
        help="Restreint l'utilisateur aux opérations et produits de ces "
             "ateliers (fiches de production, livraisons, retours, invendus et "
             "écritures liées). Vide = aucune restriction (voit tout).")
